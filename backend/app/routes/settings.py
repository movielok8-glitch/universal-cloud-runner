from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import GitHubTokenRequest
from app.security import get_current_user, get_github_token, set_github_token

router = APIRouter(prefix="/api/settings", tags=["settings"], dependencies=[Depends(get_current_user)])


class GitHubTokenStatus(BaseModel):
    github_token_configured: bool


@router.put("/github-token", response_model=GitHubTokenStatus)
def update_github_token(payload: GitHubTokenRequest, db: Session = Depends(get_db)):
    set_github_token(db, payload.token)
    return GitHubTokenStatus(github_token_configured=True)


@router.get("/github-token", response_model=GitHubTokenStatus)
def github_token_status(db: Session = Depends(get_db)):
    return GitHubTokenStatus(github_token_configured=bool(get_github_token(db)))
