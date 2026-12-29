import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.providers.github import GitHubProviderError, find_workflow_runs


class WorkflowDiscoveryProviderTests(unittest.IsolatedAsyncioTestCase):
    def make_response(self, status_code, payload):
        response = MagicMock()
        response.status_code = status_code
        response.json.return_value = payload
        return response

    async def call_with_response(self, response):
        client = MagicMock()
        client.get = AsyncMock(return_value=response)
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=client)
        context.__aexit__ = AsyncMock(return_value=None)
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            return await find_workflow_runs(
                "owner/repo",
                ".github/workflows/ucr.yml",
                "main",
                42,
                "test-token",
            )

    async def test_returns_only_exact_job_tag_matches(self):
        matching = {
            "id": 101,
            "display_title": "UCR Job #42",
            "status": "in_progress",
            "conclusion": None,
            "path": ".github/workflows/ucr.yml",
            "head_branch": "main",
            "html_url": "https://github.com/owner/repo/actions/runs/101",
        }
        unrelated = {**matching, "id": 102, "display_title": "UCR Job #420"}
        result = await self.call_with_response(
            self.make_response(200, {"workflow_runs": [unrelated, matching]})
        )
        self.assertEqual([item["id"] for item in result], [101])

    async def test_returns_empty_when_no_job_tag_matches(self):
        run = {
            "id": 103,
            "display_title": "Manual workflow run",
            "status": "completed",
            "conclusion": "success",
            "path": ".github/workflows/ucr.yml",
            "head_branch": "main",
            "html_url": "https://github.com/owner/repo/actions/runs/103",
        }
        result = await self.call_with_response(
            self.make_response(200, {"workflow_runs": [run]})
        )
        self.assertEqual(result, [])

    async def test_rejects_github_api_error_without_leaking_body(self):
        with self.assertRaisesRegex(GitHubProviderError, "HTTP 403"):
            await self.call_with_response(
                self.make_response(403, {"message": "private diagnostic"})
            )

    async def test_rejects_malformed_workflow_run_list(self):
        with self.assertRaisesRegex(GitHubProviderError, "invalid workflow run list"):
            await self.call_with_response(
                self.make_response(200, {"workflow_runs": [{"display_title": "UCR Job #42"}]})
            )


if __name__ == "__main__":
    unittest.main()


class GitHubDispatchAndStatusProviderTests(unittest.IsolatedAsyncioTestCase):
    def make_response(self, status_code, payload=None):
        response = MagicMock()
        response.status_code = status_code
        response.json.return_value = payload or {}
        return response

    def make_client_context(self, method, response):
        client = MagicMock()
        setattr(client, method, AsyncMock(return_value=response))
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=client)
        context.__aexit__ = AsyncMock(return_value=None)
        return context, client

    async def test_dispatch_accepts_github_204(self):
        from app.providers.github import dispatch_workflow

        context, client = self.make_client_context("post", self.make_response(204))
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            result = await dispatch_workflow(
                "owner/repo", ".github/workflows/ucr.yml", "main",
                {"ucr_job_id": "42"}, "test-token",
            )
        self.assertIsNone(result)
        client.post.assert_awaited_once()
        self.assertEqual(client.post.await_args.kwargs["json"]["inputs"]["ucr_job_id"], "42")

    async def test_dispatch_rejects_non_204_response(self):
        from app.providers.github import dispatch_workflow

        context, _ = self.make_client_context(
            "post", self.make_response(403, {"message": "private diagnostic"})
        )
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            with self.assertRaisesRegex(GitHubProviderError, "HTTP 403"):
                await dispatch_workflow(
                    "owner/repo", ".github/workflows/ucr.yml", "main", {}, "test-token"
                )

    async def test_status_fetch_returns_verified_fields(self):
        from app.providers.github import fetch_workflow_run

        payload = {
            "id": 9001,
            "status": "completed",
            "conclusion": "success",
            "path": ".github/workflows/ucr.yml",
            "head_branch": "main",
            "html_url": "https://github.com/owner/repo/actions/runs/9001",
            "display_title": "UCR Job #42",
            "unneeded_private_field": "must not be returned",
        }
        context, _ = self.make_client_context("get", self.make_response(200, payload))
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            from app.providers.github import fetch_workflow_run
            result = await fetch_workflow_run("owner/repo", 9001, "test-token")
        self.assertEqual(result["id"], 9001)
        self.assertEqual(result["display_title"], "UCR Job #42")
        self.assertNotIn("unneeded_private_field", result)

    async def test_status_fetch_rejects_invalid_run_record(self):
        from app.providers.github import fetch_workflow_run

        context, _ = self.make_client_context(
            "get", self.make_response(200, {"id": 9002, "status": "completed"})
        )
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            with self.assertRaisesRegex(GitHubProviderError, "invalid workflow run record"):
                await fetch_workflow_run("owner/repo", 9002, "test-token")


class WorkflowArtifactProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_artifact_metadata(self):
        from app.providers.github import list_workflow_artifacts
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"artifacts": [{
            "id": 7, "name": "rendered-video.zip", "size_in_bytes": 2048,
            "expired": False, "created_at": "2026-12-29T10:00:00Z",
            "expires_at": "2027-01-29T10:00:00Z",
            "archive_download_url": "https://api.github.com/repos/owner/repo/actions/artifacts/7/zip",
        }]}
        client = MagicMock()
        client.get = AsyncMock(return_value=response)
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=client)
        context.__aexit__ = AsyncMock(return_value=None)
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            result = await list_workflow_artifacts("owner/repo", 9001, "test-token")
        self.assertEqual(result[0]["name"], "rendered-video.zip")
        self.assertFalse(result[0]["expired"])
        client.get.assert_awaited_once()

    async def test_rejects_artifact_api_error(self):
        from app.providers.github import list_workflow_artifacts
        response = MagicMock()
        response.status_code = 403
        client = MagicMock()
        client.get = AsyncMock(return_value=response)
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=client)
        context.__aexit__ = AsyncMock(return_value=None)
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            with self.assertRaisesRegex(GitHubProviderError, "HTTP 403"):
                await list_workflow_artifacts("owner/repo", 9001, "test-token")


class WorkflowArtifactDownloadProviderTests(unittest.IsolatedAsyncioTestCase):
    def make_context(self, response):
        client = MagicMock()
        client.get = AsyncMock(return_value=response)
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=client)
        context.__aexit__ = AsyncMock(return_value=None)
        return context, client

    async def test_resolves_authenticated_redirect(self):
        from app.providers.github import get_workflow_artifact_download_url
        response = MagicMock()
        response.status_code = 302
        response.headers = {"location": "https://signed.example/download.zip"}
        context, client = self.make_context(response)
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            result = await get_workflow_artifact_download_url("owner/repo", 7, "test-token")
        self.assertEqual(result, "https://signed.example/download.zip")
        client.get.assert_awaited_once()

    async def test_rejects_non_https_redirect(self):
        from app.providers.github import get_workflow_artifact_download_url
        response = MagicMock()
        response.status_code = 302
        response.headers = {"location": "http://unsafe.example/file.zip"}
        context, _ = self.make_context(response)
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            with self.assertRaisesRegex(GitHubProviderError, "invalid artifact download URL"):
                await get_workflow_artifact_download_url("owner/repo", 7, "test-token")

    async def test_rejects_invalid_artifact_id(self):
        from app.providers.github import get_workflow_artifact_download_url
        with self.assertRaises(ValueError):
            await get_workflow_artifact_download_url("owner/repo", 0, "test-token")
