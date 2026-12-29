from pydantic import BaseModel, Field, field_validator


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    repo_full_name: str = Field(min_length=3, max_length=300, pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
    default_branch: str = Field(default="main", min_length=1, max_length=200)
    workflow_file: str = Field(min_length=1, max_length=500)

    @field_validator("workflow_file")
    @classmethod
    def safe_workflow_path(cls, value: str) -> str:
        if value.startswith("/") or ".." in value or "\\" in value:
            raise ValueError("Invalid workflow file path")
        return value


class ProjectResponse(BaseModel):
    id: int
    name: str
    repo_full_name: str
    default_branch: str
    workflow_file: str

    class Config:
        from_attributes = True


class JobCreate(BaseModel):
    inputs: dict = Field(default_factory=dict)


class JobResponse(BaseModel):
    id: int
    project_id: int
    status: str
    stage: str
    provider_run_id: str | None
    error: str | None

    class Config:
        from_attributes = True


class GitHubTokenRequest(BaseModel):
    token: str = Field(min_length=20, max_length=500)


class JobSyncRequest(BaseModel):
    run_id: int = Field(gt=0)


class WorkflowArtifactResponse(BaseModel):
    id: int
    name: str
    size_in_bytes: int
    expired: bool
    created_at: str | None = None
    expires_at: str | None = None
    archive_download_url: str
