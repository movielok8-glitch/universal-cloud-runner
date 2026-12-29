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


class FakeJobDB:
    def __init__(self, job, project):
        self.job = job
        self.project = project
        self.commits = 0
        self.added = []

    def get(self, model, _key):
        from app.models import Job
        return self.job if model is Job and self.job is not None else self.project

    def add(self, value):
        self.added.append(value)
        if getattr(value, "id", None) is None:
            value.id = 202

    def commit(self):
        self.commits += 1

    def refresh(self, _value):
        pass


class JobActionRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_route_marks_job_cancelling_after_provider_accepts(self):
        from app.models import Job, Project
        from app.routes import jobs as job_routes

        job = SimpleNamespace(id=7, project_id=3, status="Running", provider_run_id="123",
                              stage="workflow_running", error=None)
        project = SimpleNamespace(id=3, repo_full_name="owner/repo")
        db = FakeJobDB(job, project)
        with patch.object(job_routes, "get_github_token", return_value="test-token"), \
             patch.object(job_routes, "cancel_workflow_run", new=AsyncMock()) as cancel:
            result = await job_routes.cancel_job(7, db)
        cancel.assert_awaited_once_with("owner/repo", 123, "test-token")
        self.assertEqual(result.status, "Cancelling")
        self.assertEqual(result.stage, "cancel_requested")
        self.assertEqual(db.commits, 1)

    async def test_retry_route_creates_new_job_id_and_dispatches_original_inputs(self):
        from app.routes import jobs as job_routes

        original = SimpleNamespace(id=7, project_id=3, status="Failed",
                                   inputs_json={"task": "render", "quality": "high"})
        project = SimpleNamespace(id=3, repo_full_name="owner/repo",
                                  workflow_file=".github/workflows/ucr.yml",
                                  default_branch="main")
        db = FakeJobDB(original, project)
        with patch.object(job_routes, "get_github_token", return_value="test-token"), \
             patch.object(job_routes, "dispatch_workflow", new=AsyncMock()) as dispatch:
            result = await job_routes.retry_job(7, db)
        self.assertEqual(result.id, 202)
        self.assertEqual(result.status, "Queued")
        self.assertEqual(result.inputs_json, original.inputs_json)
        dispatch.assert_awaited_once()
        self.assertEqual(dispatch.await_args.kwargs["inputs"]["ucr_job_id"], "202")
        self.assertEqual(dispatch.await_args.kwargs["inputs"]["task"], "render")

    async def test_retry_rejects_running_job(self):
        from fastapi import HTTPException
        from app.routes import jobs as job_routes

        original = SimpleNamespace(id=7, project_id=3, status="Running", inputs_json={})
        db = FakeJobDB(original, SimpleNamespace(id=3))
        with self.assertRaises(HTTPException) as caught:
            await job_routes.retry_job(7, db)
        self.assertEqual(caught.exception.status_code, 409)



if __name__ == "__main__":
    unittest.main()


class GitHubArtifactDownloadRouteTests(unittest.IsolatedAsyncioTestCase):
    async def test_download_route_verifies_artifact_before_resolving_url(self):
        from app.routes import jobs as job_routes

        job = SimpleNamespace(id=9, project_id=3, provider_run_id="456")
        project = SimpleNamespace(id=3, repo_full_name="owner/repo")
        db = FakeJobDB(job, project)
        items = [{"id": 77, "name": "final-video.zip", "expired": False}]
        with patch.object(job_routes, "get_github_token", return_value="test-token"), \
             patch.object(job_routes, "list_workflow_artifacts", new=AsyncMock(return_value=items)), \
             patch.object(job_routes, "get_workflow_artifact_download_url", new=AsyncMock(return_value="https://signed.example/file.zip")) as resolver:
            result = await job_routes.download_github_artifact(9, 77, db)
        self.assertEqual(result, {"download_url": "https://signed.example/file.zip", "filename": "final-video.zip"})
        resolver.assert_awaited_once_with("owner/repo", 77, "test-token")

    async def test_download_route_rejects_artifact_not_in_linked_run(self):
        from fastapi import HTTPException
        from app.routes import jobs as job_routes

        job = SimpleNamespace(id=9, project_id=3, provider_run_id="456")
        project = SimpleNamespace(id=3, repo_full_name="owner/repo")
        db = FakeJobDB(job, project)
        with patch.object(job_routes, "get_github_token", return_value="test-token"), \
             patch.object(job_routes, "list_workflow_artifacts", new=AsyncMock(return_value=[])), \
             patch.object(job_routes, "get_workflow_artifact_download_url", new=AsyncMock()) as resolver:
            with self.assertRaises(HTTPException) as caught:
                await job_routes.download_github_artifact(9, 88, db)
        self.assertEqual(caught.exception.status_code, 404)
        resolver.assert_not_awaited()
