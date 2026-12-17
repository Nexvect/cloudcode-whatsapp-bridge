"""Version 1 API: mounts every module's router under ``/api/v1``."""

from __future__ import annotations

from fastapi import APIRouter

from app.modules.organizations.routes import router as organizations_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(organizations_router)
