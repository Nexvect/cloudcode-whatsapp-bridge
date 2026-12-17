"""Organizations module: client companies (tenants).

This file is the module's PUBLIC interface. Other modules may import only what is listed here,
never ``app.modules.organizations.repository`` or other internals (checked by
``tests/architecture/test_module_boundaries.py``).
"""

from app.modules.organizations.exceptions import (
    OrganizationNotFoundError,
    OrganizationSlugTakenError,
)
from app.modules.organizations.models import OrganizationStatus
from app.modules.organizations.schemas import (
    OrganizationCreate,
    OrganizationRead,
    OrganizationUpdate,
)
from app.modules.organizations.service import ORGANIZATION_CREATED, OrganizationService

__all__ = [
    "ORGANIZATION_CREATED",
    "OrganizationCreate",
    "OrganizationNotFoundError",
    "OrganizationRead",
    "OrganizationService",
    "OrganizationSlugTakenError",
    "OrganizationStatus",
    "OrganizationUpdate",
]
