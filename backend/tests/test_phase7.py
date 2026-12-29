import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from app.routes.jobs import _apply_workflow_status


class WorkflowStatusMappingTests(unittest.TestCase):
    def make_job(self, error=None):
        return SimpleNamespace(status="Pending", stage="queued", error=error)

    def test_queued_status(self):
        job = self.make_job()
        _apply_workflow_status(job, {"status": "queued"})
        self.assertEqual((job.status, job.stage), ("Queued", "workflow_queued"))

    def test_active_statuses_map_to_running(self):
        for value in ("in_progress", "waiting", "pending", "requested"):
            with self.subTest(status=value):
                job = self.make_job()
                _apply_workflow_status(job, {"status": value})
                self.assertEqual((job.status, job.stage), ("Running", "workflow_running"))

    def test_success_clears_previous_error(self):
        job = self.make_job(error="old failure")
        _apply_workflow_status(job, {"status": "completed", "conclusion": "success"})
        self.assertEqual((job.status, job.stage), ("Completed", "workflow_completed"))
        self.assertIsNone(job.error)

    def test_failure_preserves_safe_conclusion_summary(self):
        job = self.make_job()
        _apply_workflow_status(job, {"status": "completed", "conclusion": "failure"})
        self.assertEqual((job.status, job.stage), ("Failed", "workflow_failed"))
        self.assertEqual(job.error, "GitHub workflow concluded: failure")

    def test_missing_conclusion_is_recorded_as_unknown(self):
        job = self.make_job()
        _apply_workflow_status(job, {"status": "completed", "conclusion": None})
        self.assertEqual(job.status, "Failed")
        self.assertEqual(job.error, "GitHub workflow concluded: unknown")

    def test_unsupported_status_returns_gateway_error(self):
        job = self.make_job()
        with self.assertRaises(HTTPException) as caught:
            _apply_workflow_status(job, {"status": "mystery"})
        self.assertEqual(caught.exception.status_code, 502)


if __name__ == "__main__":
    unittest.main()
