from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Job, Project
from app.providers.github import GitHubProviderError, fetch_workflow_run, find_workflow_runs, list_workflow_artifacts
from app.schemas import JobResponse, JobSyncRequest, WorkflowArtifactResponse
from app.security import get_current_user, get_github_token

router = APIRouter(prefix="/api/jobs", tags=["jobs"], dependencies=[Depends(get_current_user)])


def _apply_workflow_status(job: Job, run: dict) -> None:
    """Apply a normalized GitHub Actions status to a UCR job."""
    status_value = run["status"]
    if status_value == "queued":
        job.status, job.stage = "Queued", "workflow_queued"
    elif status_value in ("in_progress", "waiting", "pending", "requested"):
        job.status, job.stage = "Running", "workflow_running"
    elif status_value == "completed":
        if run.get("conclusion") == "success":
            job.status, job.stage = "Completed", "workflow_completed"
            job.error = None
        else:
            job.status, job.stage = "Failed", "workflow_failed"
            job.error = "GitHub workflow concluded: " + str(run.get("conclusion") or "unknown")
    else:
        raise HTTPException(status_code=502, detail="GitHub returned an unsupported workflow status")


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

    # Verify workflow, branch, and unique UCR job tag before linking the run.
    if run.get("display_title") != f"UCR Job #{job.id}":
        raise HTTPException(status_code=409, detail="Workflow run is not tagged for this job")
    if run["path"] != project.workflow_file or run["head_branch"] != project.default_branch:
        raise HTTPException(status_code=409, detail="Workflow run does not match this project")

    _apply_workflow_status(job, run)

    job.provider_run_id = str(run["id"])
    db.commit()
    db.refresh(job)
    return job


@router.post("/{job_id}/discover", response_model=JobResponse)
async def discover_job_run(job_id: int, db: Session = Depends(get_db)):
    """Discover a workflow run using the unique run-name tag emitted by the template."""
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
        matches = await find_workflow_runs(
            project.repo_full_name,
            project.workflow_file,
            project.default_branch,
            job.id,
            token,
        )
    except (GitHubProviderError, ValueError):
        raise HTTPException(status_code=502, detail="Could not discover GitHub workflow run")

    if not matches:
        raise HTTPException(status_code=409, detail="Matching workflow run is not visible yet; retry shortly")
    if len(matches) != 1:
        raise HTTPException(status_code=409, detail="Multiple matching workflow runs found; refusing ambiguous sync")

    run = matches[0]
    if run["path"] != project.workflow_file or run["head_branch"] != project.default_branch:
        raise HTTPException(status_code=409, detail="Workflow run does not match this project")
    if job.provider_run_id and job.provider_run_id != str(run["id"]):
        raise HTTPException(status_code=409, detail="Job is already linked to a different workflow run")

    _apply_workflow_status(job, run)

    job.provider_run_id = str(run["id"])
    db.commit()
    db.refresh(job)
    return job


@router.get("/{job_id}/artifacts", response_model=list[WorkflowArtifactResponse])
async def list_job_artifacts(job_id: int, db: Session = Depends(get_db)):
    """Return GitHub Actions artifacts for the workflow run linked to this job."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.provider_run_id:
        raise HTTPException(status_code=409, detail="Job is not linked to a GitHub workflow run yet")
    project = db.get(Project, job.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    token = get_github_token(db)
    if not token:
        raise HTTPException(status_code=409, detail="GitHub token is not configured")
    try:
        items = await list_workflow_artifacts(project.repo_full_name, int(job.provider_run_id), token)
    except (GitHubProviderError, ValueError):
        raise HTTPException(status_code=502, detail="Could not retrieve workflow artifacts")
    return items
