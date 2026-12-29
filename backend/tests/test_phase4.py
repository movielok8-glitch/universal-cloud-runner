import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from app.database import SessionLocal
from app.main import app
from app.models import Job, Project
from app.security import create_access_token, set_github_token


class JobStatusSyncTests(unittest.TestCase):
    project_counter = 0

    @classmethod
    def setUpClass(cls):
        cls.context = TestClient(app)
        cls.client = cls.context.__enter__()
        cls.headers = {"Authorization": f"Bearer {create_access_token()}"}

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)

    def make_job(self):
        type(self).project_counter += 1
        repo_name = f"phase4-test/sync-project-{type(self).project_counter}"
        with SessionLocal() as db:
            set_github_token(db, "ghp_" + "q" * 36)
            project = Project(
                name="Phase 4 Sync Test",
                repo_full_name=repo_name,
                default_branch="main",
                workflow_file=".github/workflows/run.yml",
            )
            db.add(project)
            db.flush()
            job = Job(project_id=project.id, status="Queued", stage="workflow_dispatched")
            db.add(job)
            db.commit()
            db.refresh(job)
            return job.id

    def test_sync_updates_completed_status_after_verification(self):
        job_id = self.make_job()
        run = {
            "id": 123456,
            "display_title": f"UCR Job #{job_id}",
            "status": "completed",
            "conclusion": "success",
            "path": ".github/workflows/run.yml",
            "head_branch": "main",
            "html_url": "https://github.com/phase4-test/sync-project/actions/runs/123456",
        }
        with patch("app.routes.jobs.fetch_workflow_run", new_callable=AsyncMock, return_value=run):
            response = self.client.post(
                f"/api/jobs/{job_id}/sync",
                headers=self.headers,
                json={"run_id": 123456},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "Completed")
        self.assertEqual(response.json()["provider_run_id"], "123456")

    def test_sync_rejects_run_from_another_workflow(self):
        job_id = self.make_job()
        run = {
            "id": 123457,
            "display_title": f"UCR Job #{job_id}",
            "status": "in_progress",
            "conclusion": None,
            "path": ".github/workflows/unrelated.yml",
            "head_branch": "main",
            "html_url": "https://github.com/phase4-test/sync-project/actions/runs/123457",
        }
        with patch("app.routes.jobs.fetch_workflow_run", new_callable=AsyncMock, return_value=run):
            response = self.client.post(
                f"/api/jobs/{job_id}/sync",
                headers=self.headers,
                json={"run_id": 123457},
            )
        self.assertEqual(response.status_code, 409)

    def test_sync_requires_authentication(self):
        response = self.client.post("/api/jobs/1/sync", json={"run_id": 123456})
        self.assertEqual(response.status_code, 401)
