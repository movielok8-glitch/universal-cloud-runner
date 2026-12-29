"""Cloudflare R2 storage helpers (S3-compatible API)."""
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.config import settings


class StorageNotConfigured(RuntimeError):
    pass


def _client():
    values = (
        settings.r2_account_id,
        settings.r2_access_key_id,
        settings.r2_secret_access_key,
        settings.r2_bucket_name,
    )
    if not all(values):
        raise StorageNotConfigured("Cloudflare R2 is not configured")
    return boto3.client(
        "s3",
        endpoint_url=f"https://{settings.r2_account_id}.r2.cloudflarestorage.com",
        aws_access_key_id=settings.r2_access_key_id,
        aws_secret_access_key=settings.r2_secret_access_key,
        region_name="auto",
        config=Config(signature_version="s3v4"),
    )


def upload_bytes(key: str, body: bytes, content_type: str = "application/octet-stream") -> None:
    if not key or key.startswith("/") or ".." in key or len(key) > 1024:
        raise ValueError("Invalid R2 object key")
    _client().put_object(
        Bucket=settings.r2_bucket_name,
        Key=key,
        Body=body,
        ContentType=content_type,
    )


def generate_presigned_url(key: str, expires_in: int = 86400) -> str:
    if not key or key.startswith("/") or ".." in key:
        raise ValueError("Invalid R2 object key")
    if expires_in != 86400:
        raise ValueError("Download links must expire after 24 hours")
    return _client().generate_presigned_url(
        "get_object",
        Params={"Bucket": settings.r2_bucket_name, "Key": key},
        ExpiresIn=86400,
    )


def delete_object(key: str) -> None:
    if not key or key.startswith("/") or ".." in key:
        raise ValueError("Invalid R2 object key")
    _client().delete_object(Bucket=settings.r2_bucket_name, Key=key)


def object_metadata(key: str) -> dict | None:
    """Return metadata for an existing object, or None when it does not exist."""
    if not key or key.startswith("/") or ".." in key:
        raise ValueError("Invalid R2 object key")
    try:
        result = _client().head_object(Bucket=settings.r2_bucket_name, Key=key)
        return {"size_bytes": int(result.get("ContentLength", 0)), "content_type": result.get("ContentType")}
    except ClientError as exc:
        code = str(exc.response.get("Error", {}).get("Code", ""))
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        if code in {"404", "NoSuchKey", "NotFound"} or status == 404:
            return None
        raise
