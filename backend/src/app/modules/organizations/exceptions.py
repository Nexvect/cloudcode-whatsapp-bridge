"""Errors specific to organizations."""

from __future__ import annotations

from app.core.errors import ConflictError, NotFoundError


class OrganizationNotFoundError(NotFoundError):
    code = "ORGANIZATION_NOT_FOUND"
    default_message = "Organization not found."


class OrganizationSlugTakenError(ConflictError):
    code = "ORGANIZATION_SLUG_TAKEN"
    default_message = "An organization with this slug already exists."
