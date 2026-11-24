from fastapi import APIRouter

from app.api.v1.catalogs import router as catalogs_router
from app.api.v1.health import router as health_router
from app.api.v1.projects import router as projects_router
from app.api.v1.qa import router as qa_router
from app.api.v1.review import router as review_router
from app.api.v1.tm_glossary import router as tm_glossary_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(projects_router)
api_v1_router.include_router(catalogs_router)
api_v1_router.include_router(tm_glossary_router)
api_v1_router.include_router(qa_router)
api_v1_router.include_router(review_router)
