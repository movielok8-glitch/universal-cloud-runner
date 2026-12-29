# Universal Cloud Runner

Universal Cloud Runner (UCR) is a phased project for securely dispatching and tracking trusted GitHub Actions workflows.

## Current backend capabilities

- Admin login with JWT authentication.
- Encrypted storage for a GitHub personal access token (PAT).
- Project registration and management.
- Dispatch trusted GitHub Actions workflows.
- Job list and detail APIs.
- Verified workflow status synchronization.
- Automatic workflow-run discovery using a unique UCR job ID.
- CI tests for each implemented phase.

## GitHub workflow setup

For automatic job discovery, the target repository's workflow must accept the `ucr_job_id` input and set its run name to the matching UCR tag. A starter template is provided at [templates/ucr-workflow-template.yml](templates/ucr-workflow-template.yml).

1. Copy the template into the target repository under `.github/workflows/`.
2. Keep `workflow_dispatch.inputs.ucr_job_id` required.
3. Keep `run-name: UCR Job #${{ inputs.ucr_job_id }}` unchanged; discovery uses this exact title.
4. In UCR, register the exact workflow path and branch.
5. Configure a GitHub PAT with permission to dispatch workflows and read Actions workflow runs.

The template contains a harmless placeholder step. Replace it only with workflow steps you trust. UCR does not execute arbitrary source code on its own backend.

**Compatibility:** UCR adds `ucr_job_id` to every dispatch request. A target workflow must declare that input; existing workflows that do not declare it need to be adapted before dispatch.

## Backend API

All project and job endpoints require a bearer JWT obtained from `POST /api/auth/login`.

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/auth/login` | Admin login |
| GET | `/health` | Health check |
| POST | `/api/settings/github-token` | Store encrypted GitHub PAT |
| GET | `/api/settings/github-token` | Check whether PAT is configured |
| POST | `/api/projects` | Register a project |
| GET | `/api/projects` | List projects |
| GET | `/api/projects/{project_id}` | Read project |
| DELETE | `/api/projects/{project_id}` | Delete project |
| POST | `/api/projects/{project_id}/jobs` | Dispatch a workflow |
| GET | `/api/jobs` | List jobs |
| GET | `/api/jobs/{job_id}` | Read one job |
| POST | `/api/jobs/{job_id}/sync` | Verify and sync a known run ID |
| POST | `/api/jobs/{job_id}/discover` | Discover the uniquely tagged run |

Discovery may return HTTP 409 if the run has not appeared yet or if the result is ambiguous. Retry after a short delay; never guess which run belongs to a job.

## CI tests

The GitHub Actions workflow is located at `.github/workflows/phase1-backend.yml`. It runs the complete backend test suite (including Phase 1–8 coverage) using Python 3.11 and temporary SQLite databases, followed by focused GitHub-provider tests and API curl checks. CI credentials are test-only and must never be used in production.

Run tests locally:

```bash
cd backend
python -m unittest discover -s tests -v
```

## Architecture note

GitHub Actions provides ephemeral job runners; it does not host a continuously running FastAPI service. A zero-cost hosted dashboard/API architecture still needs to be designed and validated separately. No paid hosting is assumed or provisioned by this repository.

## Database migrations

The backend now includes Alembic migrations. Development mode keeps the convenient SQLAlchemy table creation on startup. In production, set `APP_ENV=production`; the API will not create or alter tables automatically. Apply the versioned schema before starting the API:

```bash
cd backend
alembic upgrade head
```

To inspect the current migration revision:

```bash
alembic current
```

Run migrations as a controlled deployment step, using the same `DATABASE_URL` and secret environment as the API. Do not run schema migrations concurrently from multiple application replicas.

## Production configuration checks

At startup, configuration is validated before the API serves requests. All environments require a valid Fernet key and a JWT secret of at least 32 characters. Production additionally requires:

- `APP_ENV=production`.
- A PostgreSQL `DATABASE_URL`; SQLite is development/test only.
- A bcrypt-formatted `ADMIN_PASSWORD_HASH`.
- An explicit comma-separated `ALLOWED_ORIGINS` list; wildcard CORS is rejected.
- A non-placeholder `JWT_SECRET`.

Use a unique secret for each deployment and keep all secrets outside Git. These checks validate configuration shape; they do not replace secure secret generation, database access controls, or HTTPS at the hosting layer.

## Container packaging

A non-root Docker image is provided for the FastAPI backend. Build it from the repository root:

```bash
docker build -f backend/Dockerfile -t universal-cloud-runner-api .
```

Run it with the required secrets supplied through environment variables (never bake secrets into the image):

```bash
docker run --rm -p 8000:8000 \\
  -e DATABASE_URL='[your PostgreSQL connection URL]' \\
  -e JWT_SECRET='[at least 32 random characters]' \\
  -e ADMIN_PASSWORD_HASH='[bcrypt hash]' \\
  -e FERNET_KEY='[generated Fernet key]' \\
  universal-cloud-runner-api
```

The image includes a `/health` container health check and runs as an unprivileged user. Do not use the default SQLite database for a hosted deployment: container filesystems may be temporary. Configure a persistent PostgreSQL database and restrict network access. Building this image does not provide hosting; a continuously reachable API still needs an always-on host. No host or paid service is provisioned by this repository.


## Neon database setup

The repository includes a manual GitHub Actions workflow at `.github/workflows/neon-database-setup.yml` for connecting to Neon and applying the initial Alembic schema.

1. Add the Neon connection URL as a GitHub Actions repository secret named `DATABASE_URL` under **Settings → Secrets and variables → Actions**.
2. Open the repository's **Actions** tab and select **Neon Database Setup**.
3. Select **Run workflow** on the `main` branch.
4. Confirm the run succeeds and the migration output reports the current Alembic revision.

The workflow is manual-only; ordinary pushes do not run migrations against the live database. It does not print the connection URL. Prefer Neon's direct (non-pooled) connection URL for schema migrations when available. Keep the secret private and rotate it immediately if it is exposed.


## Dashboard frontend (Phase 9)

A responsive React + Vite dashboard is available in `frontend/`. It includes:

- Admin sign-in using the backend JWT endpoint.
- Project registration and repository overview.
- Encrypted GitHub PAT setup through the backend settings API.
- Trusted workflow dispatch with JSON inputs.
- Recent job status table with automatic 15-second refresh and run discovery.
- Responsive desktop and mobile layouts.

Run it locally:

```bash
cd frontend
npm install
VITE_API_URL=http://localhost:8000 npm run dev
```

For a production frontend hosted separately, set `VITE_API_URL` to the public HTTPS API origin at build time and set backend `ALLOWED_ORIGINS` to the exact frontend origin. Never put database URLs, JWT signing secrets, Fernet keys, or GitHub PATs in frontend environment variables. The frontend only receives the short-lived admin JWT and sends the GitHub PAT directly to the encrypted backend endpoint.

The frontend build is checked by `.github/workflows/frontend-build.yml`. The API still needs a persistent host; the dashboard source code alone does not deploy either service.


## Free deployment preview (Render)

The repository includes a Render Blueprint at `render.yaml` for a free-tier prototype:
- FastAPI API as a Docker web service.
- React/Vite dashboard as a static site.
- Neon remains the external PostgreSQL database; Render's expiring free Postgres is not used.

Before deploying, review the Blueprint service names and the matching API/CORS URLs in `render.yaml`. Render's free web service sleeps after 15 minutes without inbound traffic and can take about a minute to wake. The in-process status poller therefore pauses while the API is asleep; automatic status updates resume when the API wakes. This is suitable for testing, not reliable always-on production operation.

To deploy, open the Render dashboard, choose **New → Blueprint**, connect this repository, and review the two services. During initial setup, provide these values only in Render's secret prompts:
- `DATABASE_URL`: Neon PostgreSQL connection URL (use the direct connection URL).
- `ADMIN_PASSWORD_HASH`: bcrypt hash of a strong admin password.

The Blueprint generates `JWT_SECRET`. You must provide a valid `FERNET_KEY` in Render's secret prompt; it is intentionally not generated as arbitrary text because Fernet requires a specific key format. Generate one in a trusted Python environment with `cryptography` installed:
```bash
python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
```
Paste that output directly into Render's `FERNET_KEY` secret field. Do not put secret values in GitHub files, commit messages, screenshots, or chat. Keep the Neon URL private. The backend listens on Render's `PORT` environment variable and exposes `/health`.

For a local bcrypt hash, run this in a trusted Python environment with backend requirements installed:
```bash
python -c 'from passlib.context import CryptContext; print(CryptContext(schemes=["bcrypt"]).hash(input("Admin password: ")))'
```
Enter the generated hash directly in Render's `ADMIN_PASSWORD_HASH` secret field. Do not share the password or hash in chat.

Render free web services sleep after idle time and may restart; local container files are ephemeral. Persistent application data belongs in Neon, not the container filesystem.
