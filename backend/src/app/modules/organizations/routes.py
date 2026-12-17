"""HTTP endpoints for organizations. Thin: validate, authorize, call the service, respond."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.pagination import MAX_PAGE_SIZE, Page, PageParams
from app.infrastructure.web.dependencies import AppSettings, DbSession, IdempotencyKey
from app.infrastructure.web.security import PlatformAdmin
from app.modules.organizations.schemas import OrganizationCreate, OrganizationRead
from app.modules.organizations.service import OrganizationService

router = APIRouter(prefix="/organizations", tags=["organizations"])


def get_service(session: DbSession, settings: AppSettings) -> OrganizationService:
    return OrganizationService(session, settings)


Service = Annotated[OrganizationService, Depends(get_service)]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Create an organization (platform admins only)",
)
def create_organization(
    body: OrganizationCreate,
    response: Response,
    service: Service,
    _admin: PlatformAdmin,
    idempotency_key: IdempotencyKey,
) -> OrganizationRead:
    result = service.create_organization(body, idempotency_key=idempotency_key)
    if result.replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result.organization


@router.get("", summary="List organizations (platform admins only)")
def list_organizations(
    service: Service,
    _admin: PlatformAdmin,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    after: UUID | None = None,
) -> Page[OrganizationRead]:
    return service.list_organizations(PageParams(limit=limit, after=after))


@router.get("/{organization_id}", summary="Get one organization (platform admins only)")
def get_organization(
    organization_id: UUID, service: Service, _admin: PlatformAdmin
) -> OrganizationRead:
    return service.get_organization(organization_id)
