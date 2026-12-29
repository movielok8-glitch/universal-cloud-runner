from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Artifact, Job, Project
from app.providers.github import GitHubProviderError, cancel_workflow_run, dispatch_workflow, fetch_workflow_run, find_workflow_runs, get_workflow_artifact_download_url, list_workflow_artifacts
from app.schemas import JobResponse, JobSyncRequest, WorkflowArtifactResponse
from app.security import get_current_user, get_github_token
from app.services.storage import StorageNotConfigured, delete_object, generate_presigned_url, object_metadata, upload_bytes

router = APIRouter(prefix="/api/jobs", tags=["jobs"], dependencies=[Depends(get_current_user)])


def _apply_workflow_status(job: Job, run: dict) -> None:
    """Apply a normalized GitHub Actions status to a UCR job."""
    status_value = run["status"]
    if status_value == "queued":
        if job.stage == "cancel_requested":
            job.status, job.stage = "Cancelling", "cancel_requested"
        else:
            job.status, job.stage = "Queued", "workflow_queued"
    elif status_value in ("in_progress", "waiting", "pending", "requested"):
        if job.stage == "cancel_requested":
            job.status, job.stage = "Cancelling", "cancel_requested"
        else:
            job.status, job.stage = "Running", "workflow_running"
    elif status_value == "completed":
        if run.get("conclusion") == "success":
            job.status, job.stage = "Completed", "workflow_completed"
            job.error = None
        elif run.get("conclusion") == "cancelled":
            job.status, job.stage = "Cancelled", "workflow_cancelled"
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


@router.post("/{job_id}/cancel", response_model=JobResponse)
async def cancel_job(job_id: int, db: Session = Depends(get_db)):
    """Request cancellation of the exact GitHub Actions run linked to this job."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status not in {"Queued", "Running", "Cancelling"}:
        raise HTTPException(status_code=409, detail="Only queued or running jobs can be cancelled")
    if not job.provider_run_id:
        raise HTTPException(status_code=409, detail="Job is not linked to a GitHub workflow run yet")
    project = db.get(Project, job.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    token = get_github_token(db)
    if not token:
        raise HTTPException(status_code=409, detail="GitHub token is not configured")
    try:
        await cancel_workflow_run(project.repo_full_name, int(job.provider_run_id), token)
    except (GitHubProviderError, ValueError):
        raise HTTPException(status_code=502, detail="Could not cancel GitHub workflow run")
    job.status = "Cancelling"
    job.stage = "cancel_requested"
    db.commit()
    db.refresh(job)
    return job


@router.post("/{job_id}/retry", response_model=JobResponse, status_code=202)
async def retry_job(job_id: int, db: Session = Depends(get_db)):
    """Create a fresh job record and dispatch a new run using trusted prior inputs."""
    original = db.get(Job, job_id)
    if original is None:
        raise HTTPException(status_code=404, detail="Job not found")
    if original.status not in {"Failed", "Cancelled"}:
        raise HTTPException(status_code=409, detail="Only failed or cancelled jobs can be retried")
    project = db.get(Project, original.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    token = get_github_token(db)
    if not token:
        raise HTTPException(status_code=409, detail="GitHub token is not configured")
    job = Job(project_id=project.id, status="Dispatching", stage="retry_requested",
              inputs_json=dict(original.inputs_json or {}))
    db.add(job)
    db.commit()
    db.refresh(job)
    try:
        await dispatch_workflow(
            repo_full_name=project.repo_full_name,
            workflow_file=project.workflow_file,
            ref=project.default_branch,
            inputs={**(job.inputs_json or {}), "ucr_job_id": str(job.id)},
            token=token,
        )
    except (GitHubProviderError, ValueError):
        job.status = "Failed"
        job.stage = "retry_dispatch_failed"
        job.error = "GitHub workflow retry dispatch failed"
        db.commit()
        raise HTTPException(status_code=502, detail="GitHub workflow retry dispatch failed")
    job.status = "Queued"
    job.stage = "workflow_dispatched"
    job.error = None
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


@router.get("/{job_id}/artifacts/{artifact_id}/download")
async def download_github_artifact(job_id: int, artifact_id: int, db: Session = Depends(get_db)):
    """Resolve a short-lived download URL after verifying artifact ownership."""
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
        artifacts = await list_workflow_artifacts(project.repo_full_name, int(job.provider_run_id), token)
        match = next((item for item in artifacts if item["id"] == artifact_id), None)
        if match is None or match["expired"]:
            raise HTTPException(status_code=404, detail="Artifact not found or expired")
        url = await get_workflow_artifact_download_url(project.repo_full_name, artifact_id, token)
    except HTTPException:
        raise
    except (GitHubProviderError, ValueError):
        raise HTTPException(status_code=502, detail="Could not resolve GitHub artifact download")
    return {"download_url": url, "filename": match["name"]}



@router.post("/{job_id}/artifacts/upload")
async def upload_job_artifact(job_id: int, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Upload a completed output to R2 and register its metadata."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    project = db.get(Project, job.project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    filename = (file.filename or "output.bin").replace("\\", "/").split("/")[-1]
    if not filename or filename in {".", ".."}:
        raise HTTPException(status_code=422, detail="Invalid artifact filename")
    body = await file.read(250 * 1024 * 1024 + 1)
    if len(body) > 250 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Artifact exceeds the 250 MiB upload limit")
    if not body:
        raise HTTPException(status_code=422, detail="Artifact is empty")
    run_part = job.provider_run_id or f"job-{job.id}"
    safe_repo = project.repo_full_name
    key = f"videos/{safe_repo}/{run_part}/{filename}"
    try:
        upload_bytes(key, body, file.content_type or "application/octet-stream")
    except StorageNotConfigured:
        raise HTTPException(status_code=503, detail="Cloudflare R2 is not configured")
    except Exception:
        raise HTTPException(status_code=502, detail="Could not upload artifact to storage")
    artifact = Artifact(
        job_id=job.id,
        r2_key=key,
        filename=filename,
        size_bytes=len(body),
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
    )
    db.add(artifact)
    db.commit()
    db.refresh(artifact)
    return {"id": artifact.id, "filename": artifact.filename, "size_bytes": artifact.size_bytes, "r2_key": artifact.r2_key}


@router.get("/{job_id}/download")
def download_job_artifact(job_id: int, db: Session = Depends(get_db)):
    """Return a short-lived (24-hour) R2 download URL for the latest artifact."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    artifact = db.scalar(
        select(Artifact).where(Artifact.job_id == job.id, Artifact.r2_key.is_not(None))
        .order_by(Artifact.id.desc()).limit(1)
    )
    if artifact is not None:
        key, filename, size_bytes = artifact.r2_key, artifact.filename, artifact.size_bytes
    else:
        # The starter workflow uploads final.mp4 to a deterministic R2 key.
        project = db.get(Project, job.project_id)
        if project is None or not job.provider_run_id:
            raise HTTPException(status_code=404, detail="No R2 artifact is available for this job")
        key = f"videos/{project.repo_full_name}/{job.provider_run_id}/final.mp4"
        filename = "final.mp4"
        try:
            metadata = object_metadata(key)
        except StorageNotConfigured:
            raise HTTPException(status_code=503, detail="Cloudflare R2 is not configured")
        except Exception:
            raise HTTPException(status_code=502, detail="Could not inspect artifact in storage")
        if metadata is None:
            raise HTTPException(status_code=404, detail="No R2 artifact is available for this job")
        size_bytes = metadata["size_bytes"]
    try:
        url = generate_presigned_url(key, expires_in=86400)
    except StorageNotConfigured:
        raise HTTPException(status_code=503, detail="Cloudflare R2 is not configured")
    except Exception:
        raise HTTPException(status_code=502, detail="Could not create artifact download link")
    return {"filename": filename, "size_bytes": size_bytes, "download_url": url, "expires_in_seconds": 86400}


@router.delete("/{job_id}/artifacts/{artifact_id}")
def delete_job_artifact(job_id: int, artifact_id: int, db: Session = Depends(get_db)):
    """Delete an artifact from R2 and remove its database record."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    artifact = db.get(Artifact, artifact_id)
    if artifact is None or artifact.job_id != job.id:
        raise HTTPException(status_code=404, detail="Artifact not found")
    if artifact.r2_key:
        try:
            delete_object(artifact.r2_key)
        except StorageNotConfigured:
            raise HTTPException(status_code=503, detail="Cloudflare R2 is not configured")
        except Exception:
            raise HTTPException(status_code=502, detail="Could not delete artifact from storage")
    db.delete(artifact)
    db.commit()
    return {"deleted": True, "artifact_id": artifact_id}
