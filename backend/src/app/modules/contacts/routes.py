"""Contact endpoints (spec 14; roadmap Phase 5).

Reading needs ``contacts.read`` (admins, managers and agents). Changing contacts, the tag and
field catalogues, merging, importing and exporting need ``contacts.manage`` (admins and
managers): imports and exports move many customers' details at once.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool

from app.core.pagination import MAX_PAGE_SIZE, Page, PageParams
from app.infrastructure.storage import ObjectStorage, get_object_storage
from app.infrastructure.web.dependencies import AppSettings, DbSession
from app.modules.contacts import exports, imports
from app.modules.contacts.exceptions import ImportFileTooLargeError
from app.modules.contacts.merge import find_duplicates, merge_contacts
from app.modules.contacts.models import ContactStatus
from app.modules.contacts.records import ContactService
from app.modules.contacts.schemas import (
    ContactCreate,
    ContactFilter,
    ContactRead,
    ContactSummary,
    ContactTagsSet,
    ContactUpdate,
    CustomFieldCreate,
    CustomFieldRead,
    CustomFieldUpdate,
    CustomFieldValuesSet,
    DownloadLink,
    DuplicateGroup,
    ExportCreate,
    ExportRead,
    ImportMapping,
    ImportPreview,
    ImportRead,
    ImportRowErrorRead,
    ImportUploaded,
    MergeRequest,
    MergeResult,
    PhoneCreate,
    PhoneUpdate,
    TagCreate,
    TagRead,
    TagUpdate,
)
from app.modules.identity import OrgAccess, Permission, require_org_access

router = APIRouter(prefix="/organizations/{organization_id}", tags=["contacts"])

Reader = Annotated[OrgAccess, Depends(require_org_access(Permission.CONTACTS_READ))]
Manager = Annotated[OrgAccess, Depends(require_org_access(Permission.CONTACTS_MANAGE))]


def get_storage() -> ObjectStorage:
    return get_object_storage()


Storage = Annotated[ObjectStorage, Depends(get_storage)]


def _page(
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 50, after: UUID | None = None
) -> PageParams:
    return PageParams(limit=limit, after=after)


Paging = Annotated[PageParams, Depends(_page)]


def _service(session: DbSession, access: OrgAccess) -> ContactService:
    return ContactService(session, access.organization_id)


# --- contacts ------------------------------------------------------------------------------------


@router.get("/contacts", summary="List and search contacts")
def list_contacts(
    access: Reader,
    session: DbSession,
    paging: Paging,
    q: Annotated[
        str | None, Query(max_length=100, description="Part of a name, email or phone number.")
    ] = None,
    tag_id: UUID | None = None,
    contact_status: Annotated[ContactStatus | None, Query(alias="status")] = None,
) -> Page[ContactSummary]:
    filters = ContactFilter(q=q, tag_id=tag_id, status=contact_status)
    return _service(session, access).list_contacts(filters, paging)


@router.post("/contacts", status_code=status.HTTP_201_CREATED, summary="Create a contact")
def create_contact(body: ContactCreate, access: Manager, session: DbSession) -> ContactRead:
    return _service(session, access).create_contact(body, actor=access.audit_actor)


@router.get(
    "/contact-duplicates",
    summary="List likely duplicate contacts",
    description="Groups of contacts that share a phone number (one holds it as a number, the "
    "other as a WhatsApp identity) or an email address. Up to 100 groups.",
)
def list_duplicates(access: Reader, session: DbSession) -> list[DuplicateGroup]:
    return find_duplicates(session, access.organization_id)


@router.get("/contacts/{contact_id}", summary="Get a contact")
def get_contact(contact_id: UUID, access: Reader, session: DbSession) -> ContactRead:
    return _service(session, access).get_contact(contact_id)


@router.patch("/contacts/{contact_id}", summary="Change a contact's name, email or status")
def update_contact(
    contact_id: UUID, body: ContactUpdate, access: Manager, session: DbSession
) -> ContactRead:
    return _service(session, access).update_contact(contact_id, body, actor=access.audit_actor)


@router.post(
    "/contacts/{contact_id}/merge",
    summary="Merge another contact into this one",
    description="Moves the other contact's numbers, WhatsApp identities, tags and missing "
    "details here; its conversations follow shortly after. The other contact stays, marked "
    "`merged`, pointing here. This cannot be undone from the API.",
)
def merge_contact(
    contact_id: UUID, body: MergeRequest, access: Manager, session: DbSession
) -> MergeResult:
    outcome = merge_contacts(
        session,
        access.organization_id,
        keep_id=contact_id,
        merge_id=body.merge_contact_id,
        actor=access.audit_actor,
    )
    session.commit()
    return MergeResult(
        contact=_service(session, access).read(outcome.kept),
        merged_contact_id=outcome.merged_contact_id,
        moved_phones=outcome.moved_phones,
        moved_identities=outcome.moved_identities,
        added_tags=outcome.added_tags,
        filled_custom_fields=outcome.filled_custom_fields,
    )


@router.post(
    "/contacts/{contact_id}/phones",
    status_code=status.HTTP_201_CREATED,
    summary="Add a phone number",
)
def add_phone(
    contact_id: UUID, body: PhoneCreate, access: Manager, session: DbSession
) -> ContactRead:
    return _service(session, access).add_phone(contact_id, body, actor=access.audit_actor)


@router.patch(
    "/contacts/{contact_id}/phones/{phone_id}",
    summary="Change a number's label, primary flag, opt-in or suppression",
)
def update_phone(
    contact_id: UUID, phone_id: UUID, body: PhoneUpdate, access: Manager, session: DbSession
) -> ContactRead:
    return _service(session, access).update_phone(
        contact_id, phone_id, body, actor=access.audit_actor
    )


@router.delete("/contacts/{contact_id}/phones/{phone_id}", summary="Remove a phone number")
def remove_phone(
    contact_id: UUID, phone_id: UUID, access: Manager, session: DbSession
) -> ContactRead:
    return _service(session, access).remove_phone(contact_id, phone_id, actor=access.audit_actor)


@router.put("/contacts/{contact_id}/tags", summary="Replace a contact's tags")
def set_tags(
    contact_id: UUID, body: ContactTagsSet, access: Manager, session: DbSession
) -> ContactRead:
    return _service(session, access).set_tags(contact_id, body.tag_ids)


@router.put("/contacts/{contact_id}/custom-fields", summary="Set or clear custom field values")
def set_custom_fields(
    contact_id: UUID, body: CustomFieldValuesSet, access: Manager, session: DbSession
) -> ContactRead:
    return _service(session, access).set_custom_values(contact_id, body.values)


# --- tags and custom fields ---------------------------------------------------------------------


@router.get("/contact-tags", summary="List tags")
def list_tags(access: Reader, session: DbSession) -> list[TagRead]:
    return _service(session, access).list_tags()


@router.post("/contact-tags", status_code=status.HTTP_201_CREATED, summary="Create a tag")
def create_tag(body: TagCreate, access: Manager, session: DbSession) -> TagRead:
    return _service(session, access).create_tag(body, actor=access.audit_actor)


@router.patch("/contact-tags/{tag_id}", summary="Rename or recolour a tag")
def update_tag(tag_id: UUID, body: TagUpdate, access: Manager, session: DbSession) -> TagRead:
    return _service(session, access).update_tag(tag_id, body, actor=access.audit_actor)


@router.delete(
    "/contact-tags/{tag_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a tag (it is removed from every contact)",
)
def delete_tag(tag_id: UUID, access: Manager, session: DbSession) -> None:
    _service(session, access).delete_tag(tag_id, actor=access.audit_actor)


@router.get("/contact-fields", summary="List custom fields")
def list_fields(
    access: Reader, session: DbSession, include_archived: bool = False
) -> list[CustomFieldRead]:
    return _service(session, access).list_fields(include_archived=include_archived)


@router.post(
    "/contact-fields", status_code=status.HTTP_201_CREATED, summary="Create a custom field"
)
def create_field(body: CustomFieldCreate, access: Manager, session: DbSession) -> CustomFieldRead:
    return _service(session, access).create_field(body, actor=access.audit_actor)


@router.patch("/contact-fields/{field_id}", summary="Rename or archive a custom field")
def update_field(
    field_id: UUID, body: CustomFieldUpdate, access: Manager, session: DbSession
) -> CustomFieldRead:
    return _service(session, access).update_field(field_id, body, actor=access.audit_actor)


# --- imports ------------------------------------------------------------------------------------

_CSV_BODY = {
    "requestBody": {
        "required": True,
        "description": "The CSV file's bytes as the whole body (UTF-8; comma, semicolon or tab).",
        "content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}},
    }
}


@router.post(
    "/contact-imports",
    status_code=status.HTTP_201_CREATED,
    summary="Upload a CSV file to import",
    description="The first line must name the columns. Limits: 10 MB, 50,000 rows, 50 columns. "
    "Nothing is imported yet: preview, then start. The same file again is refused with "
    "`IMPORT_DUPLICATE_FILE` unless `allow_duplicate=true`.",
    openapi_extra=_CSV_BODY,
)
async def upload_import(
    request: Request,
    access: Manager,
    session: DbSession,
    settings: AppSettings,
    storage: Storage,
    filename: Annotated[str | None, Query(max_length=255)] = None,
    allow_duplicate: bool = False,
) -> ImportUploaded:
    limit = settings.contacts_import_max_bytes

    def too_large() -> ImportFileTooLargeError:
        return ImportFileTooLargeError(details={"max_bytes": limit})

    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > limit:
        raise too_large()
    with imports.spooled_file() as file:
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > limit:
                raise too_large()
            file.write(chunk)
        job = await run_in_threadpool(
            imports.store_upload,
            session,
            settings,
            storage,
            access.organization_id,
            file=file,
            filename=filename,
            allow_duplicate=allow_duplicate,
            actor=access.audit_actor,
        )
    suggestion = imports.suggest_mapping(session, access.organization_id, job.headers)
    return ImportUploaded.model_validate(
        {**ImportRead.model_validate(job).model_dump(), "suggested_mapping": suggestion}
    )


@router.get("/contact-imports", summary="List imports")
def list_imports(access: Manager, session: DbSession, paging: Paging) -> Page[ImportRead]:
    page = imports.list_imports(session, access.organization_id, paging)
    return Page(
        items=[ImportRead.model_validate(job) for job in page.items], next_cursor=page.next_cursor
    )


@router.get("/contact-imports/{import_id}", summary="Get an import and its totals")
def get_import(import_id: UUID, access: Manager, session: DbSession) -> ImportRead:
    return ImportRead.model_validate(imports.get_import(session, access.organization_id, import_id))


@router.post(
    "/contact-imports/{import_id}/preview",
    summary="Show what the first rows would do with this mapping",
    description="Writes nothing. Each row is `created`, `updated`, `skipped` or `failed`, with "
    "the reason. Rows later in the file can still fail.",
)
def preview_import(
    import_id: UUID,
    body: ImportMapping,
    access: Manager,
    session: DbSession,
    settings: AppSettings,
    storage: Storage,
) -> ImportPreview:
    rows = imports.preview(session, settings, storage, access.organization_id, import_id, body)
    return ImportPreview(rows=rows)


@router.post("/contact-imports/{import_id}/start", summary="Start the import with this mapping")
def start_import(
    import_id: UUID, body: ImportMapping, access: Manager, session: DbSession
) -> ImportRead:
    job = imports.start(session, access.organization_id, import_id, body, actor=access.audit_actor)
    return ImportRead.model_validate(job)


@router.post(
    "/contact-imports/{import_id}/cancel",
    summary="Cancel an import",
    description="A running import stops after the rows it is working on; rows already "
    "imported stay imported.",
)
def cancel_import(import_id: UUID, access: Manager, session: DbSession) -> ImportRead:
    job = imports.cancel(session, access.organization_id, import_id, actor=access.audit_actor)
    return ImportRead.model_validate(job)


@router.get(
    "/contact-imports/{import_id}/errors", summary="List the rows that were skipped or failed"
)
def list_import_errors(
    import_id: UUID, access: Manager, session: DbSession, paging: Paging
) -> Page[ImportRowErrorRead]:
    page = imports.list_row_errors(session, access.organization_id, import_id, paging)
    return Page(
        items=[ImportRowErrorRead.model_validate(row) for row in page.items],
        next_cursor=page.next_cursor,
    )


# --- exports ------------------------------------------------------------------------------------


@router.post(
    "/contact-exports",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Export contacts to CSV",
    description="Exports the contacts matching the filters as they are now. The file is "
    "ready shortly after and kept for a day.",
)
def create_export(body: ExportCreate, access: Manager, session: DbSession) -> ExportRead:
    job = exports.request_export(
        session, access.organization_id, body.filters, actor=access.audit_actor
    )
    return ExportRead.model_validate(job)


@router.get("/contact-exports", summary="List exports")
def list_exports(access: Manager, session: DbSession, paging: Paging) -> Page[ExportRead]:
    page = exports.list_exports(session, access.organization_id, paging)
    return Page(
        items=[ExportRead.model_validate(job) for job in page.items], next_cursor=page.next_cursor
    )


@router.get("/contact-exports/{export_id}", summary="Get an export")
def get_export(export_id: UUID, access: Manager, session: DbSession) -> ExportRead:
    return ExportRead.model_validate(exports.get_export(session, access.organization_id, export_id))


@router.get(
    "/contact-exports/{export_id}/download-url",
    summary="Get a short-lived link to download an export",
    description="Only for `completed` exports. Each link is recorded in the audit log.",
)
def get_export_download_url(
    export_id: UUID, access: Manager, session: DbSession, storage: Storage, response: Response
) -> DownloadLink:
    link = exports.download_link(
        session, storage, access.organization_id, export_id, actor=access.audit_actor
    )
    response.headers["Cache-Control"] = "no-store"
    return DownloadLink(url=link.url, expires_at=link.expires_at)
