"""GitHub Actions workflow-dispatch provider.

Only dispatches trusted workflows in repositories explicitly configured by the admin.
It never executes arbitrary user-supplied code.
"""
from urllib.parse import quote

import httpx

GITHUB_API = "https://api.github.com"
API_VERSION = "2022-11-28"


class GitHubProviderError(RuntimeError):
    pass


async def dispatch_workflow(
    repo_full_name: str,
    workflow_file: str,
    ref: str,
    inputs: dict,
    token: str,
) -> None:
    if repo_full_name.count("/") != 1 or any(part in repo_full_name for part in ("..", " ", "\\")):
        raise ValueError("Invalid GitHub repository name")
    if workflow_file.startswith("/") or ".." in workflow_file or "\\" in workflow_file:
        raise ValueError("Invalid workflow file path")

    encoded_workflow = quote(workflow_file, safe="")
    url = f"{GITHUB_API}/repos/{repo_full_name}/actions/workflows/{encoded_workflow}/dispatches"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": API_VERSION,
        "Content-Type": "application/json",
    }
    payload = {"ref": ref, "inputs": inputs}

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(url, headers=headers, json=payload)
    except httpx.TimeoutException as exc:
        raise GitHubProviderError("GitHub workflow dispatch timed out") from exc
    except httpx.HTTPError as exc:
        raise GitHubProviderError("Could not connect to GitHub API") from exc

    if response.status_code != 204:
        # Do not include response body: it may contain sensitive provider details.
        raise GitHubProviderError(f"GitHub workflow dispatch failed (HTTP {response.status_code})")


async def fetch_workflow_run(repo_full_name: str, run_id: int, token: str) -> dict:
    """Fetch one Actions run and return only fields needed for status synchronization."""
    if repo_full_name.count("/") != 1 or any(part in repo_full_name for part in ("..", " ", "\\")):
        raise ValueError("Invalid GitHub repository name")
    if run_id <= 0:
        raise ValueError("Invalid GitHub workflow run ID")

    url = f"{GITHUB_API}/repos/{repo_full_name}/actions/runs/{run_id}"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": API_VERSION,
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(url, headers=headers)
    except httpx.TimeoutException as exc:
        raise GitHubProviderError("GitHub workflow status request timed out") from exc
    except httpx.HTTPError as exc:
        raise GitHubProviderError("Could not connect to GitHub API") from exc

    if response.status_code != 200:
        raise GitHubProviderError(f"GitHub workflow status request failed (HTTP {response.status_code})")
    try:
        data = response.json()
        return {
            "id": int(data["id"]),
            "status": str(data["status"]),
            "conclusion": data.get("conclusion"),
            "path": str(data["path"]),
            "head_branch": str(data["head_branch"]),
            "html_url": str(data["html_url"]),
            "display_title": str(data.get("display_title", "")),
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise GitHubProviderError("GitHub returned an invalid workflow run record") from exc



async def find_workflow_runs(
    repo_full_name: str,
    workflow_file: str,
    branch: str,
    job_id: int,
    token: str,
) -> list[dict]:
    """Find runs explicitly tagged with the unique Universal Cloud Runner job ID."""
    if repo_full_name.count("/") != 1 or any(part in repo_full_name for part in ("..", " ", "\\")):
        raise ValueError("Invalid GitHub repository name")
    if workflow_file.startswith("/") or ".." in workflow_file or "\\" in workflow_file:
        raise ValueError("Invalid workflow file path")
    if job_id <= 0:
        raise ValueError("Invalid Universal Cloud Runner job ID")

    encoded_workflow = quote(workflow_file, safe="")
    url = f"{GITHUB_API}/repos/{repo_full_name}/actions/workflows/{encoded_workflow}/runs"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": API_VERSION,
    }
    params = {"branch": branch, "event": "workflow_dispatch", "per_page": 100}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(url, headers=headers, params=params)
    except httpx.TimeoutException as exc:
        raise GitHubProviderError("GitHub workflow discovery timed out") from exc
    except httpx.HTTPError as exc:
        raise GitHubProviderError("Could not connect to GitHub API") from exc

    if response.status_code != 200:
        raise GitHubProviderError(f"GitHub workflow discovery failed (HTTP {response.status_code})")
    try:
        records = response.json()["workflow_runs"]
        matches = []
        expected_title = f"UCR Job #{job_id}"
        for data in records:
            if data.get("display_title") == expected_title:
                matches.append({
                    "id": int(data["id"]),
                    "status": str(data["status"]),
                    "conclusion": data.get("conclusion"),
                    "path": str(data["path"]),
                    "head_branch": str(data["head_branch"]),
                    "html_url": str(data["html_url"]),
                })
        return matches
    except (KeyError, TypeError, ValueError) as exc:
        raise GitHubProviderError("GitHub returned an invalid workflow run list") from exc


async def list_workflow_artifacts(repo_full_name: str, run_id: int, token: str) -> list[dict]:
    """List downloadable GitHub Actions artifacts for a verified workflow run."""
    if repo_full_name.count("/") != 1 or any(part in repo_full_name for part in ("..", " ", "\\\\")):
        raise ValueError("Invalid GitHub repository name")
    if run_id <= 0:
        raise ValueError("Invalid GitHub workflow run ID")
    url = f"{GITHUB_API}/repos/{repo_full_name}/actions/runs/{run_id}/artifacts"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": API_VERSION,
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(url, headers=headers, params={"per_page": 100})
    except httpx.TimeoutException as exc:
        raise GitHubProviderError("GitHub artifact request timed out") from exc
    except httpx.HTTPError as exc:
        raise GitHubProviderError("Could not connect to GitHub API") from exc
    if response.status_code != 200:
        raise GitHubProviderError(f"GitHub artifact request failed (HTTP {response.status_code})")
    try:
        items = response.json()["artifacts"]
        return [{
            "id": int(item["id"]),
            "name": str(item["name"]),
            "size_in_bytes": int(item["size_in_bytes"]),
            "expired": bool(item["expired"]),
            "created_at": item.get("created_at"),
            "expires_at": item.get("expires_at"),
            "archive_download_url": str(item["archive_download_url"]),
        } for item in items]
    except (KeyError, TypeError, ValueError) as exc:
        raise GitHubProviderError("GitHub returned an invalid artifact list") from exc


async def get_workflow_artifact_download_url(
    repo_full_name: str, artifact_id: int, token: str
) -> str:
    """Resolve a GitHub artifact download through an authenticated API request."""
    if repo_full_name.count("/") != 1 or any(part in repo_full_name for part in ("..", " ", "\\\\")):
        raise ValueError("Invalid GitHub repository name")
    if artifact_id <= 0:
        raise ValueError("Invalid GitHub artifact ID")
    url = f"{GITHUB_API}/repos/{repo_full_name}/actions/artifacts/{artifact_id}/zip"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": API_VERSION,
    }
    try:
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
            response = await client.get(url, headers=headers)
    except httpx.TimeoutException as exc:
        raise GitHubProviderError("GitHub artifact download request timed out") from exc
    except httpx.HTTPError as exc:
        raise GitHubProviderError("Could not connect to GitHub API") from exc
    if response.status_code not in {302, 307}:
        raise GitHubProviderError(
            f"GitHub artifact download request failed (HTTP {response.status_code})"
        )
    location = response.headers.get("location", "")
    if not location.startswith("https://"):
        raise GitHubProviderError("GitHub returned an invalid artifact download URL")
    return location


async def cancel_workflow_run(repo_full_name: str, run_id: int, token: str) -> None:
    """Request cancellation of a known workflow run."""
    if repo_full_name.count("/") != 1 or any(part in repo_full_name for part in ("..", " ", "\\")):
        raise ValueError("Invalid GitHub repository name")
    if run_id <= 0:
        raise ValueError("Invalid GitHub workflow run ID")
    url = f"{GITHUB_API}/repos/{repo_full_name}/actions/runs/{run_id}/cancel"
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": API_VERSION,
    }
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(url, headers=headers)
    except httpx.TimeoutException as exc:
        raise GitHubProviderError("GitHub workflow cancellation timed out") from exc
    except httpx.HTTPError as exc:
        raise GitHubProviderError("Could not connect to GitHub API") from exc
    if response.status_code != 202:
        raise GitHubProviderError(f"GitHub workflow cancellation failed (HTTP {response.status_code})")
