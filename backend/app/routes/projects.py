from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Job, Project
from app.schemas import JobCreate, JobResponse, ProjectCreate, ProjectResponse
from app.security import get_current_user, get_github_token
from app.providers.github import GitHubProviderError, dispatch_workflow

router = APIRouter(prefix="/api/projects", tags=["projects"], dependencies=[Depends(get_current_user)])


@router.post("", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    project = Project(**payload.model_dump())
    db.add(project)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Repository is already registered")
    db.refresh(project)
    return project


@router.get("", response_model=list[ProjectResponse])
def list_projects(db: Session = Depends(get_db)):
    return list(db.scalars(select(Project).order_by(Project.id.desc())).all())


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(project_id: int, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(project_id: int, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    db.delete(project)
    db.commit()


@router.post("/{project_id}/jobs", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
async def dispatch_project_job(project_id: int, payload: JobCreate, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")

    token = get_github_token(db)
    if not token:
        raise HTTPException(status_code=409, detail="GitHub token is not configured")

    job = Job(
        project_id=project.id,
        status="Dispatching",
        stage="request_validated",
        inputs_json=payload.inputs,
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    try:
        await dispatch_workflow(
            repo_full_name=project.repo_full_name,
            workflow_file=project.workflow_file,
            ref=project.default_branch,
            inputs={**payload.inputs, "ucr_job_id": str(job.id)},
            token=token,
        )
        job.status = "Queued"
        job.stage = "workflow_dispatched"
        db.commit()
        db.refresh(job)
        return job
    except (GitHubProviderError, ValueError) as exc:
        job.status = "Failed"
        job.stage = "dispatch_failed"
        job.error = str(exc)
        db.commit()
        raise HTTPException(status_code=502, detail="GitHub workflow dispatch failed")
