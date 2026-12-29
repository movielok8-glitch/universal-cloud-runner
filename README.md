# Universal Cloud Runner

Universal Cloud Runner is being built in strict phases. Phase 1 focuses on the backend foundation, authentication, encrypted settings, and automated smoke tests.

## Backend test workflow

The GitHub Actions workflow is located at `.github/workflows/phase1-backend.yml`.

It runs the Phase 1 smoke tests with Python 3.11:

```bash
cd backend
python -m unittest discover -s tests -v
```

The workflow uses temporary test-only credentials and a local SQLite database. Do not use these test values in a real deployment.
