import unittest

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import Job, Project
from app.security import create_access_token


class JobReadApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context = TestClient(app)
        cls.client = cls.context.__enter__()
        cls.headers = {"Authorization": f"Bearer {create_access_token()}"}

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)

    def test_jobs_require_authentication(self):
        response = self.client.get("/api/jobs")
        self.assertEqual(response.status_code, 401)

    def test_job_detail_returns_404_for_unknown_id(self):
        response = self.client.get("/api/jobs/99999999", headers=self.headers)
        self.assertEqual(response.status_code, 404)

    def test_job_list_pagination_validation(self):
        response = self.client.get("/api/jobs?limit=101", headers=self.headers)
        self.assertEqual(response.status_code, 422)

    def test_job_list_and_detail(self):
        with SessionLocal() as db:
            project = Project(
                name="Phase 3 Read API Test",
                repo_full_name="phase3-test/job-read-api",
                default_branch="main",
                workflow_file=".github/workflows/run.yml",
            )
            db.add(project)
            db.flush()
            job = Job(
                project_id=project.id,
                status="Queued",
                stage="workflow_dispatched",
                inputs_json={"test": True},
            )
            db.add(job)
            db.commit()
            db.refresh(job)
            job_id = job.id

        listed = self.client.get("/api/jobs?limit=10&offset=0", headers=self.headers)
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertTrue(any(item["id"] == job_id for item in listed.json()))

        detail = self.client.get(f"/api/jobs/{job_id}", headers=self.headers)
        self.assertEqual(detail.status_code, 200, detail.text)
        self.assertEqual(detail.json()["status"], "Queued")
        self.assertEqual(detail.json()["stage"], "workflow_dispatched")
