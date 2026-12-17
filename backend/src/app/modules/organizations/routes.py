"""HTTP endpoints for organizations. Thin: validate, authorize, call the service, respond."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.core.pagination import MAX_PAGE_SIZE, Page, PageParams
from app.infrastructure.web.dependencies import AppSettings, DbSession, IdempotencyKey
from app.modules.identity import (
    OrgAccess,
    Permission,
    PlatformPermission,
    Principal,
    require_org_access,
    require_platform_permission,
)
from app.modules.organizations.schemas import (
    OrganizationCreate,
    OrganizationRead,
    OrganizationUpdate,
)
from app.modules.organizations.service import OrganizationService

router = APIRouter(prefix="/organizations", tags=["organizations"])


def get_service(session: DbSession, settings: AppSettings) -> OrganizationService:
    return OrganizationService(session, settings)


Service = Annotated[OrganizationService, Depends(get_service)]
PlatformManage = Annotated[
    Principal, Depends(require_platform_permission(PlatformPermission.ORGANIZATIONS_MANAGE))
]
PlatformRead = Annotated[
    Principal, Depends(require_platform_permission(PlatformPermission.ORGANIZATIONS_READ))
]
OrgRead = Annotated[
    OrgAccess,
    Depends(
        require_org_access(
            Permission.ORGANIZATION_READ,
            platform_permission=PlatformPermission.ORGANIZATIONS_READ,
        )
    ),
]
OrgUpdate = Annotated[
    OrgAccess,
    Depends(
        require_org_access(
            Permission.ORGANIZATION_UPDATE,
            platform_permission=PlatformPermission.ORGANIZATIONS_MANAGE,
        )
    ),
]


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Create an organization (platform super admins only)",
)
def create_organization(
    body: OrganizationCreate,
    response: Response,
    service: Service,
    principal: PlatformManage,
    idempotency_key: IdempotencyKey,
) -> OrganizationRead:
    result = service.create_organization(
        body, actor=principal.audit_actor(as_platform=True), idempotency_key=idempotency_key
    )
    if result.replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return result.organization


@router.get("", summary="List all organizations (platform staff only)")
def list_organizations(
    service: Service,
    _principal: PlatformRead,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50,
    after: UUID | None = None,
) -> Page[OrganizationRead]:
    return service.list_organizations(PageParams(limit=limit, after=after))


@router.get("/{organization_id}", summary="Get one organization")
def get_organization(access: OrgRead, service: Service) -> OrganizationRead:
    return service.get_organization(access.organization_id)


@router.patch("/{organization_id}", summary="Update organization settings")
def update_organization(
    body: OrganizationUpdate, access: OrgUpdate, service: Service
) -> OrganizationRead:
    return service.update_organization(access.organization_id, body, actor=access.audit_actor)
