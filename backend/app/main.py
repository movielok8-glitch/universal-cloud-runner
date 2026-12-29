import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import Base, engine
from app.routes.auth import router as auth_router
from app.routes.projects import router as projects_router
from app.routes.settings import router as settings_router
from app.routes.jobs import router as jobs_router
from app.job_poller import job_status_poller


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Production schema is managed explicitly with Alembic migrations.
    if settings.app_env.lower() != "production":
        Base.metadata.create_all(bind=engine)

    poller_task = None
    if settings.app_env == "production":
        poller_task = asyncio.create_task(job_status_poller())

    try:
        yield
    finally:
        if poller_task is not None:
            poller_task.cancel()
            try:
                await poller_task
            except asyncio.CancelledError:
                pass


app = FastAPI(title="Universal Cloud Runner API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(auth_router)
app.include_router(projects_router)
app.include_router(settings_router)
app.include_router(jobs_router)


@app.get("/health")
def health():
    return {"status": "ok", "service": "universal-cloud-runner", "phase": 9}
