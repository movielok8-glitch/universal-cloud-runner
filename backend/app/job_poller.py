"""Background synchronization for active GitHub Actions jobs.

This worker only reads trusted workflow metadata. It never executes job inputs.
"""
import asyncio
import logging

from sqlalchemy import select

from app.config import settings
from app.database import SessionLocal
from app.models import Job, Project
from app.providers.github import GitHubProviderError, fetch_workflow_run, find_workflow_runs
from app.routes.jobs import _apply_workflow_status
from app.security import get_github_token

logger = logging.getLogger(__name__)
ACTIVE_STATUSES = ("Dispatching", "Queued", "Running", "Cancelling")
MAX_JOBS_PER_CYCLE = 25


async def sync_active_jobs_once() -> int:
    """Synchronize a bounded batch of active jobs; return number updated."""
    db = SessionLocal()
    updated = 0
    try:
        token = get_github_token(db)
        if not token:
            return 0

        jobs = list(db.scalars(
            select(Job)
            .where(Job.status.in_(ACTIVE_STATUSES))
            .order_by(Job.updated_at.asc(), Job.id.asc())
            .limit(MAX_JOBS_PER_CYCLE)
        ).all())

        for job in jobs:
            try:
                project = db.get(Project, job.project_id)
                if project is None:
                    continue

                if job.provider_run_id:
                    run = await fetch_workflow_run(project.repo_full_name, int(job.provider_run_id), token)
                    if run.get("display_title") != f"UCR Job #{job.id}":
                        continue
                else:
                    matches = await find_workflow_runs(
                        project.repo_full_name,
                        project.workflow_file,
                        project.default_branch,
                        job.id,
                        token,
                    )
                    if len(matches) != 1:
                        continue
                    run = matches[0]

                if run.get("path") != project.workflow_file or run.get("head_branch") != project.default_branch:
                    continue

                _apply_workflow_status(job, run)
                job.provider_run_id = str(run["id"])
                db.commit()
                updated += 1
            except (GitHubProviderError, ValueError, TypeError):
                db.rollback()
                logger.warning("Could not sync UCR job #%s during polling", job.id)
            except Exception:
                db.rollback()
                logger.exception("Unexpected error while syncing UCR job #%s", job.id)
        return updated
    finally:
        db.close()


async def job_status_poller() -> None:
    """Run until application shutdown; polling is enabled only in production."""
    while True:
        try:
            await sync_active_jobs_once()
        except Exception:
            logger.exception("UCR background job poller cycle failed")
        await asyncio.sleep(settings.poll_interval_seconds)
