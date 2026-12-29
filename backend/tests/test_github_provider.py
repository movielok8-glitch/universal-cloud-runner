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
