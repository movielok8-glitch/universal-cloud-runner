import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app import job_poller


class FakeDB:
    def __init__(self, jobs, project):
        self.jobs = jobs
        self.project = project
        self.commits = 0
        self.rollbacks = 0

    def scalars(self, _query):
        return SimpleNamespace(all=lambda: self.jobs)

    def get(self, model, _key):
        return self.project

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        pass


class JobPollerTests(unittest.IsolatedAsyncioTestCase):
    async def test_syncs_existing_workflow_run(self):
        job = SimpleNamespace(
            id=7, project_id=3, provider_run_id="123", status="Running",
            stage="workflow_running", error="old error",
            updated_at=datetime.now(timezone.utc),
        )
        project = SimpleNamespace(
            repo_full_name="owner/repo", workflow_file=".github/workflows/ucr.yml",
            default_branch="main",
        )
        db = FakeDB([job], project)
        run = {
            "id": 123, "status": "completed", "conclusion": "success",
            "display_title": "UCR Job #7", "path": project.workflow_file,
            "head_branch": "main",
        }
        with patch.object(job_poller, "SessionLocal", return_value=db), \
             patch.object(job_poller, "get_github_token", return_value="test-token"), \
             patch.object(job_poller, "fetch_workflow_run", new=AsyncMock(return_value=run)):
            updated = await job_poller.sync_active_jobs_once()

        self.assertEqual(updated, 1)
        self.assertEqual(job.status, "Completed")
        self.assertEqual(job.stage, "workflow_completed")
        self.assertIsNone(job.error)
        self.assertEqual(db.commits, 1)
        self.assertEqual(db.rollbacks, 0)

    async def test_does_not_link_unrelated_run(self):
        job = SimpleNamespace(
            id=8, project_id=3, provider_run_id="124", status="Running",
            stage="workflow_running", error=None,
            updated_at=datetime.now(timezone.utc),
        )
        project = SimpleNamespace(
            repo_full_name="owner/repo", workflow_file=".github/workflows/ucr.yml",
            default_branch="main",
        )
        db = FakeDB([job], project)
        run = {
            "id": 124, "status": "completed", "conclusion": "success",
            "display_title": "Someone else's run", "path": project.workflow_file,
            "head_branch": "main",
        }
        with patch.object(job_poller, "SessionLocal", return_value=db), \
             patch.object(job_poller, "get_github_token", return_value="test-token"), \
             patch.object(job_poller, "fetch_workflow_run", new=AsyncMock(return_value=run)):
            updated = await job_poller.sync_active_jobs_once()

        self.assertEqual(updated, 0)
        self.assertEqual(job.status, "Running")
        self.assertEqual(job.provider_run_id, "124")
        self.assertEqual(db.commits, 0)


if __name__ == "__main__":
    unittest.main()
