from datetime import datetime, timedelta, timezone
from typing import Any
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy.orm import Session
from app.config import settings
from app.database import get_db
from app.models import Setting

ALGORITHM = "HS256"
TOKEN_EXPIRE_HOURS = 12
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer_scheme = HTTPBearer(auto_error=False)


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return pwd_context.verify(plain_password, password_hash)
    except (ValueError, TypeError):
        return False


def create_access_token(subject: str = "admin") -> str:
    expires = datetime.now(timezone.utc) + timedelta(hours=TOKEN_EXPIRE_HOURS)
    return jwt.encode({"sub": subject, "exp": expires}, settings.jwt_secret, algorithm=ALGORITHM)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str:
    if credentials is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    try:
        payload: dict[str, Any] = jwt.decode(credentials.credentials, settings.jwt_secret, algorithms=[ALGORITHM])
        subject = payload.get("sub")
        if not subject:
            raise JWTError("Missing subject")
        return str(subject)
    except JWTError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")


def _fernet() -> Fernet:
    try:
        return Fernet(settings.fernet_key.encode() if isinstance(settings.fernet_key, str) else settings.fernet_key)
    except Exception as exc:
        raise RuntimeError("FERNET_KEY is invalid; generate one with Fernet.generate_key()") from exc


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Stored secret cannot be decrypted; verify FERNET_KEY") from exc


def set_github_token(db: Session, token: str) -> None:
    row = db.get(Setting, "github_pat")
    encrypted = encrypt_secret(token)
    if row is None:
        db.add(Setting(key="github_pat", value_encrypted=encrypted))
    else:
        row.value_encrypted = encrypted
    db.commit()


def get_github_token(db: Session) -> str | None:
    row = db.get(Setting, "github_pat")
    return decrypt_secret(row.value_encrypted) if row else None
