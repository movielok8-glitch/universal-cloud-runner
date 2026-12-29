import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import Job, Project
from app.providers.github import GitHubProviderError
from app.security import create_access_token, set_github_token


class DiscoveryEdgeCaseTests(unittest.TestCase):
    counter = 0

    @classmethod
    def setUpClass(cls):
        cls.context = TestClient(app)
        cls.client = cls.context.__enter__()
        cls.headers = {"Authorization": f"Bearer {create_access_token()}"}

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)

    def make_job(self, provider_run_id=None):
        type(self).counter += 1
        with SessionLocal() as db:
            set_github_token(db, "ghp_" + "e" * 36)
            project = Project(
                name="Phase 6 Discovery Edge Test",
                repo_full_name=f"phase6-test/project-{type(self).counter}",
                default_branch="main",
                workflow_file=".github/workflows/ucr.yml",
            )
            db.add(project)
            db.flush()
            job = Job(
                project_id=project.id,
                status="Queued",
                stage="workflow_dispatched",
                provider_run_id=provider_run_id,
            )
            db.add(job)
            db.commit()
            db.refresh(job)
            return job.id

    def run(self, run_id=990001, status="queued", conclusion=None, path=".github/workflows/ucr.yml", branch="main"):
        return {
            "id": run_id,
            "status": status,
            "conclusion": conclusion,
            "path": path,
            "head_branch": branch,
            "html_url": f"https://github.com/example/repo/actions/runs/{run_id}",
        }

    def test_discovery_returns_retryable_conflict_when_run_not_visible(self):
        job_id = self.make_job()
        with patch("app.routes.jobs.find_workflow_runs", new_callable=AsyncMock, return_value=[]):
            response = self.client.post(f"/api/jobs/{job_id}/discover", headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertIn("not visible yet", response.json()["detail"])

    def test_discovery_rejects_wrong_workflow_or_branch(self):
        job_id = self.make_job()
        wrong = self.run(path=".github/workflows/other.yml")
        with patch("app.routes.jobs.find_workflow_runs", new_callable=AsyncMock, return_value=[wrong]):
            response = self.client.post(f"/api/jobs/{job_id}/discover", headers=self.headers)
        self.assertEqual(response.status_code, 409)

    def test_discovery_refuses_relinking_to_different_run(self):
        job_id = self.make_job(provider_run_id="990000")
        with patch("app.routes.jobs.find_workflow_runs", new_callable=AsyncMock, return_value=[self.run()]):
            response = self.client.post(f"/api/jobs/{job_id}/discover", headers=self.headers)
        self.assertEqual(response.status_code, 409)
        self.assertIn("different workflow run", response.json()["detail"])

    def test_discovery_maps_failed_workflow_conclusion(self):
        job_id = self.make_job()
        failed = self.run(status="completed", conclusion="failure")
        with patch("app.routes.jobs.find_workflow_runs", new_callable=AsyncMock, return_value=[failed]):
            response = self.client.post(f"/api/jobs/{job_id}/discover", headers=self.headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "Failed")
        self.assertEqual(response.json()["stage"], "workflow_failed")

    def test_discovery_handles_provider_error_without_leaking_details(self):
        job_id = self.make_job()
        with patch("app.routes.jobs.find_workflow_runs", new_callable=AsyncMock, side_effect=GitHubProviderError("private provider response")):
            response = self.client.post(f"/api/jobs/{job_id}/discover", headers=self.headers)
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("private provider response", response.text)
