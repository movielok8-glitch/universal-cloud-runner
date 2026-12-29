from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Job
from app.schemas import JobResponse
from app.security import get_current_user

router = APIRouter(prefix="/api/jobs", tags=["jobs"], dependencies=[Depends(get_current_user)])


@router.get("", response_model=list[JobResponse])
def list_jobs(limit: int = 50, offset: int = 0, db: Session = Depends(get_db)):
    if limit < 1 or limit > 100 or offset < 0:
        raise HTTPException(status_code=422, detail="limit must be 1-100 and offset must be non-negative")
    query = select(Job).order_by(Job.id.desc()).offset(offset).limit(limit)
    return list(db.scalars(query).all())


@router.get("/{job_id}", response_model=JobResponse)
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


from app.models import Project
from app.security import get_github_token
from app.providers.github import GitHubProviderError, fetch_workflow_run
from app.schemas import JobSyncRequest


@router.post("/{job_id}/sync", response_model=JobResponse)
async def sync_job_status(job_id: int, payload: JobSyncRequest, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    project = db.get(Project, job.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    token = get_github_token(db)
    if not token:
        raise HTTPException(status_code=409, detail="GitHub token is not configured")

    try:
        run = await fetch_workflow_run(project.repo_full_name, payload.run_id, token)
    except (GitHubProviderError, ValueError):
        raise HTTPException(status_code=502, detail="Could not verify GitHub workflow run")

    # Never attach a run from another workflow or branch to this job.
    if run["path"] != project.workflow_file or run["head_branch"] != project.default_branch:
        raise HTTPException(status_code=409, detail="Workflow run does not match this project")

    status_value = run["status"]
    if status_value == "queued":
        job.status, job.stage = "Queued", "workflow_queued"
    elif status_value in ("in_progress", "waiting", "pending", "requested"):
        job.status, job.stage = "Running", "workflow_running"
    elif status_value == "completed":
        if run["conclusion"] == "success":
            job.status, job.stage = "Completed", "workflow_completed"
            job.error = None
        else:
            job.status, job.stage = "Failed", "workflow_failed"
            job.error = "GitHub workflow concluded: " + str(run["conclusion"] or "unknown")
    else:
        raise HTTPException(status_code=502, detail="GitHub returned an unsupported workflow status")

    job.provider_run_id = str(run["id"])
    db.commit()
    db.refresh(job)
    return job
