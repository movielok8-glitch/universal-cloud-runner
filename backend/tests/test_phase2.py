import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.security import create_access_token, set_github_token
from app.database import SessionLocal
from app.models import Job, Project
from app.providers.github import GitHubProviderError


class PhaseTwoApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context = TestClient(app)
        cls.client = cls.context.__enter__()
        cls.headers = {"Authorization": f"Bearer {create_access_token()}"}

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)

    def test_projects_require_authentication(self):
        response = self.client.get("/api/projects")
        self.assertEqual(response.status_code, 401)

    def test_project_create_list_and_delete(self):
        repo = "phase2-test/temporary-project"
        created = self.client.post(
            "/api/projects",
            headers=self.headers,
            json={
                "name": "Phase 2 Test Project",
                "repo_full_name": repo,
                "default_branch": "main",
                "workflow_file": ".github/workflows/run.yml",
            },
        )
        self.assertEqual(created.status_code, 201, created.text)
        project_id = created.json()["id"]

        listed = self.client.get("/api/projects", headers=self.headers)
        self.assertTrue(any(item["id"] == project_id for item in listed.json()))

        deleted = self.client.delete(f"/api/projects/{project_id}", headers=self.headers)
        self.assertEqual(deleted.status_code, 204)

    def test_github_token_is_encrypted_and_never_returned(self):
        token = "ghp_" + "x" * 36
        with SessionLocal() as db:
            set_github_token(db, token)
            stored = db.get(__import__("app.models", fromlist=["Setting"]).Setting, "github_pat")
            self.assertNotIn(token, stored.value_encrypted)

        response = self.client.get("/api/settings/github-token", headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"github_token_configured": True})

    def test_job_dispatch_network_error_marks_failed(self):
        with SessionLocal() as db:
            set_github_token(db, "ghp_" + "z" * 36)
            project = Project(
                name="Dispatch Failure Test",
                repo_full_name="phase2-test/dispatch-failure",
                default_branch="main",
                workflow_file=".github/workflows/run.yml",
            )
            db.add(project)
            db.commit()
            db.refresh(project)
            project_id = project.id

        with patch(
            "app.routes.projects.dispatch_workflow",
            new_callable=AsyncMock,
            side_effect=GitHubProviderError("Could not connect to GitHub API"),
        ):
            response = self.client.post(
                f"/api/projects/{project_id}/jobs",
                headers=self.headers,
                json={"inputs": {"task": "network-failure-test"}},
            )

        self.assertEqual(response.status_code, 502)
        with SessionLocal() as db:
            job = db.scalars(select(Job).where(Job.project_id == project_id)).first()
            self.assertIsNotNone(job)
            self.assertEqual(job.status, "Failed")
            self.assertEqual(job.stage, "dispatch_failed")

    def test_job_dispatch_uses_configured_project_and_token(self):
        with SessionLocal() as db:
            set_github_token(db, "ghp_" + "y" * 36)
            project = Project(
                name="Dispatch Test",
                repo_full_name="phase2-test/dispatch-project",
                default_branch="main",
                workflow_file=".github/workflows/run.yml",
            )
            db.add(project)
            db.commit()
            db.refresh(project)
            project_id = project.id

        with patch("app.routes.projects.dispatch_workflow", new_callable=AsyncMock) as dispatch:
            response = self.client.post(
                f"/api/projects/{project_id}/jobs",
                headers=self.headers,
                json={"inputs": {"task": "smoke-test"}},
            )

        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["status"], "Queued")
        dispatch.assert_awaited_once()
