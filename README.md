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



## Netlify deployment (dashboard)

The React + Vite dashboard is configured for Netlify in the repository-root `netlify.toml`:
- Base directory: `frontend`
- Build command: `npm install && npm run build`
- Publish directory: `dist`
- SPA route fallback: all app routes serve `index.html`

To deploy the dashboard:
1. Open Netlify and choose **Add new project → Import an existing project**.
2. Connect GitHub and select `movielok8-glitch/universal-cloud-runner`.
3. Confirm the build settings are read from `netlify.toml`, then deploy.
4. After the API has a public HTTPS URL, add `VITE_API_URL` in the Netlify site's environment variables using that API origin, then trigger a new deploy.

**Important architecture note:** Netlify's static-site deployment publishes the frontend only. This repository's API is a Python FastAPI application with a long-running job-status poller; it is not deployed by the static Netlify build. The API still needs a compatible persistent backend host, and its `ALLOWED_ORIGINS` must include the exact Netlify site origin. Do not set `VITE_API_URL` to a guessed URL. The API host and URL must be verified before the dashboard's login and workflow controls can work.

Neon remains the PostgreSQL database. Keep `DATABASE_URL`, `JWT_SECRET`, `ADMIN_PASSWORD_HASH`, `FERNET_KEY`, and the GitHub PAT on the backend only; never add them to Netlify's frontend environment variables. Only `VITE_API_URL` is appropriate as a frontend build variable.

Netlify's Vite guidance uses a build command and `dist` publish directory, and single-page apps need a fallback rewrite for deep links. See the [Netlify Vite guide](https://docs.netlify.com/build/frameworks/framework-setup-guides/vite/) and [SPA configuration](https://docs.netlify.com/build/configure-builds/javascript-spas/).


## Cloudflare R2 artifact storage (Phase 5)

The backend supports private Cloudflare R2 storage through its S3-compatible API. Configure these backend-only environment variables:

- `R2_ACCOUNT_ID`
- `R2_ACCESS_KEY_ID`
- `R2_SECRET_ACCESS_KEY`
- `R2_BUCKET_NAME`

The R2 endpoint is `https://{account_id}.r2.cloudflarestorage.com`. Do not put these credentials in Netlify or any browser-visible variable.

Authenticated artifact endpoints:

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/jobs/{job_id}/artifacts/upload` | Upload a completed output to R2 (250 MiB request limit) and save its Artifact record |
| GET | `/api/jobs/{job_id}/download` | Generate a private 24-hour signed download URL for the latest R2 artifact |
| DELETE | `/api/jobs/{job_id}/artifacts/{artifact_id}` | Delete the R2 object and its database record |
| GET | `/api/jobs/{job_id}/artifacts` | List GitHub Actions artifacts when the workflow artifact fallback is needed |
| GET | `/api/jobs/{job_id}/artifacts/{artifact_id}/download` | Resolve a short-lived GitHub download URL after verifying the artifact belongs to the linked run |

R2 object keys use `videos/{owner}/{repository}/{run_id_or_job_id}/{filename}`. Upload, signed URL generation, and deletion reject unsafe object keys. When R2 is not configured, R2 endpoints return HTTP 503; GitHub Actions artifact listing remains available as a fallback. R2 is optional and no bucket or credentials are created automatically.


## Video quality gate and workflow publishing

The starter workflow expects the final video at output/final.mp4. Copy both templates/ucr-workflow-template.yml and scripts/validate_video.py into the target repository, preserving the validator path as scripts/validate_video.py. Replace the marked placeholder with trusted generation steps that write the final MP4 to that output path.

Before publishing, the workflow runs FFprobe validation and fails closed unless the file is readable, exactly 1080x1920 at 30 FPS, encoded as H.264 or HEVC, contains an audio stream, and has a positive duration. A seven-day GitHub Actions artifact copy is retained as a fallback. If all four R2 secrets (R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY, R2_BUCKET_NAME) are configured in the target repository, the validated MP4 is also uploaded directly to videos/{repository}/{workflow_run_id}/final.mp4.

The dashboard authenticated download API can resolve this deterministic R2 key after the job poller links the completed workflow run. R2 credentials must be stored as GitHub Actions secrets and backend environment variables; never commit them. The template still contains a generation placeholder: a real project-specific generation step must be added before it can produce a video.


## Job cancellation and retry

The authenticated job API supports:

- POST /api/jobs/{job_id}/cancel: requests cancellation of the exact linked GitHub Actions run. The job remains in Cancelling while the poller waits for GitHub's terminal result, then becomes Cancelled when GitHub confirms the cancellation.
- POST /api/jobs/{job_id}/retry: allowed only for Failed or Cancelled jobs. It creates a new job record and dispatches a new workflow using the original trusted inputs and a new unique UCR job ID. The original job history is preserved.

The dashboard exposes Cancel for linked queued/running jobs and Retry for failed/cancelled jobs. A queued job that has not yet been discovered/linked cannot be cancelled from the dashboard; use Find run first so the API can verify the exact provider run.
