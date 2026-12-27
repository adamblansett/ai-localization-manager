from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.catalogs import router as catalogs_router
from app.api.v1.git_sync import router as git_sync_router
from app.api.v1.health import router as health_router
from app.api.v1.jobs import router as jobs_router
from app.api.v1.metrics import router as metrics_router
from app.api.v1.projects import router as projects_router
from app.api.v1.qa import router as qa_router
from app.api.v1.review import router as review_router
from app.api.v1.tm_glossary import router as tm_glossary_router
from app.api.v1.workers import router as workers_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(auth_router)
api_v1_router.include_router(metrics_router)
api_v1_router.include_router(projects_router)
api_v1_router.include_router(catalogs_router)
api_v1_router.include_router(tm_glossary_router)
api_v1_router.include_router(qa_router)
api_v1_router.include_router(review_router)
api_v1_router.include_router(jobs_router)
api_v1_router.include_router(git_sync_router)
api_v1_router.include_router(workers_router)
