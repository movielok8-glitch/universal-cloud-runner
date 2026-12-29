import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.providers.github import GitHubProviderError, cancel_workflow_run
from app.routes.jobs import _apply_workflow_status
from app.job_poller import ACTIVE_STATUSES


class WorkflowCancellationTests(unittest.IsolatedAsyncioTestCase):
    def make_context(self, status_code):
        response = MagicMock()
        response.status_code = status_code
        client = MagicMock()
        client.post = AsyncMock(return_value=response)
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=client)
        context.__aexit__ = AsyncMock(return_value=None)
        return context, client

    async def test_accepts_github_202(self):
        context, client = self.make_context(202)
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            await cancel_workflow_run("owner/repo", 123, "test-token")
        client.post.assert_awaited_once()
        self.assertTrue(client.post.await_args.args[0].endswith("/actions/runs/123/cancel"))

    async def test_rejects_non_202_without_leaking_response(self):
        context, _ = self.make_context(409)
        with patch("app.providers.github.httpx.AsyncClient", return_value=context):
            with self.assertRaisesRegex(GitHubProviderError, "HTTP 409"):
                await cancel_workflow_run("owner/repo", 123, "test-token")

    async def test_rejects_invalid_run_id(self):
        with self.assertRaises(ValueError):
            await cancel_workflow_run("owner/repo", 0, "test-token")


class JobStatusControlTests(unittest.TestCase):
    def test_cancel_requested_stays_cancelling_while_run_is_active(self):
        job = SimpleNamespace(status="Running", stage="cancel_requested", error=None)
        _apply_workflow_status(job, {"status": "in_progress"})
        self.assertEqual(job.status, "Cancelling")
        self.assertEqual(job.stage, "cancel_requested")

    def test_cancelled_workflow_has_distinct_terminal_state(self):
        job = SimpleNamespace(status="Cancelling", stage="cancel_requested", error="old")
        _apply_workflow_status(job, {"status": "completed", "conclusion": "cancelled"})
        self.assertEqual(job.status, "Cancelled")
        self.assertEqual(job.stage, "workflow_cancelled")
        self.assertIsNone(job.error)

    def test_cancelling_jobs_are_in_poller_batch(self):
        self.assertIn("Cancelling", ACTIVE_STATUSES)


if __name__ == "__main__":
    unittest.main()
