"""CSV contact import (spec 14; roadmap Phase 5).

The flow, one job per file:

1. **Upload** (``store_upload``): the raw file is checked as a whole (UTF-8, a header, at most
   ``contacts_import_max_rows`` rows, no malformed lines), hashed and put in object storage.
   The same file (same SHA-256) uploaded again is refused unless the caller says it is on
   purpose, so a double click does not import everything twice.
2. **Preview** (``preview``): the first rows are run through the same rules as the real import,
   without writing, so people see what each row would do before anything changes.
3. **Start** (``start``): the mapping is saved, the job is queued, and an outbox event hands it
   to the bulk worker.
4. **Run** (``ImportRunner``): rows are applied in chunks. Each chunk is one transaction that also
   moves ``processed_rows`` on, so a crashed worker resumes after the last finished chunk and
   never applies a row twice. Each row runs in its own savepoint, so one bad row never undoes
   its neighbours. Rows that are skipped or fail are written to ``import_row_errors`` with a
   short, inert excerpt of the offending cell.

Rules for a row (``plan_row``):

* at least one phone number; national numbers need the job's ``default_country``;
* a phone already held by a contact (as a number or a WhatsApp identity) means "that contact":
  updated, or skipped if ``update_existing`` is off; numbers held by two different contacts fail;
* cells that are empty never erase anything; filled cells replace what is stored;
* tags are matched by name, ignoring case, and created when missing;
* imports may record opt-in or opt-out, but never suppress a number (only people do that).
"""

from __future__ import annotations

import hashlib
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from typing import IO
from uuid import UUID

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.ids import new_id
from app.core.pagination import Page, PageParams
from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure import outbox
from app.infrastructure.audit import AuditActor, record_audit
from app.infrastructure.storage import ObjectStorage, StorageUnavailableError, tenant_key
from app.modules.contacts.csv_io import (
    CsvFormatError,
    normalize_email,
    normalize_field_value,
    read_header,
    sanitize_excerpt,
    text_stream,
)
from app.modules.contacts.events import IMPORT_QUEUED
from app.modules.contacts.exceptions import (
    DuplicateImportFileError,
    ImportFileInvalidError,
    ImportFileTooLargeError,
    ImportJobNotFoundError,
    ImportMappingInvalidError,
    ImportStateError,
)
from app.modules.contacts.models import (
    Contact,
    ContactPhoneNumber,
    ContactSource,
    ContactStatus,
    ImportJob,
    ImportRowError,
    ImportState,
    OptInStatus,
    RowOutcome,
    Tag,
)
from app.modules.contacts.phones import PhoneProblem, normalize_phone
from app.modules.contacts.records import (
    FieldDefinitions,
    add_tags,
    owner_of_number,
    set_field_value,
)
from app.modules.contacts.schemas import ImportMapping, ImportOptions, PreviewRow

logger = structlog.get_logger(__name__)

AREA = "contact_imports"
CONTENT_TYPE = "text/csv"
MAX_NAME_CHARS = 255
MAX_TAG_CHARS = 64
MAX_TAGS_PER_ROW = 20
_TAG_SPLIT = re.compile(r"[;|]")
_OPT_IN = {
    "opted_in": OptInStatus.OPTED_IN,
    "opted in": OptInStatus.OPTED_IN,
    "yes": OptInStatus.OPTED_IN,
    "y": OptInStatus.OPTED_IN,
    "true": OptInStatus.OPTED_IN,
    "1": OptInStatus.OPTED_IN,
    "opted_out": OptInStatus.OPTED_OUT,
    "opted out": OptInStatus.OPTED_OUT,
    "no": OptInStatus.OPTED_OUT,
    "n": OptInStatus.OPTED_OUT,
    "false": OptInStatus.OPTED_OUT,
    "0": OptInStatus.OPTED_OUT,
    "unknown": OptInStatus.UNKNOWN,
}
_UNSETTLED = (ImportState.UPLOADED, ImportState.QUEUED, ImportState.RUNNING)
_ALIASES = {
    "display_name": {"name", "fullname", "displayname", "contactname", "contact", "customer"},
    "email": {"email", "emailaddress", "mail"},
    "phone": {
        "phone",
        "phonenumber",
        "mobile",
        "mobilenumber",
        "whatsapp",
        "whatsappnumber",
        "number",
        "cell",
        "cellphone",
        "tel",
        "telephone",
        "msisdn",
        "contactnumber",
    },
    "opt_in_status": {"optin", "optinstatus", "optedin", "consent", "whatsappoptin"},
    "tags": {"tags", "tag", "labels", "label", "groups"},
}


# --- the rules for one row --------------------------------------------------------------------


class Target(StrEnum):
    IGNORE = "ignore"
    DISPLAY_NAME = "display_name"
    EMAIL = "email"
    PHONE = "phone"
    OPT_IN_STATUS = "opt_in_status"
    TAGS = "tags"


@dataclass(frozen=True, slots=True)
class CompiledMapping:
    """A mapping checked against the file's header and the organization's fields."""

    name_index: int | None
    email_index: int | None
    opt_in_index: int | None
    tags_index: int | None
    phone_indexes: list[int]
    custom: list[tuple[int, UUID, str]]  # (column, definition, key)
    columns: list[str]
    options: ImportOptions


def compile_mapping(
    session: Session, organization_id: UUID, headers: list[str], mapping: ImportMapping
) -> CompiledMapping:
    position = {name: index for index, name in enumerate(headers)}
    unknown = [column for column in mapping.columns if column not in position]
    if unknown:
        raise ImportMappingInvalidError(details={"reason": "unknown_column", "columns": unknown})
    singles: dict[str, int] = {}
    phones: list[int] = []
    custom: list[tuple[int, UUID, str]] = []
    definitions = FieldDefinitions.load(session, organization_id)
    for column, target in mapping.columns.items():
        index = position[column]
        if target == Target.IGNORE:
            continue
        if target == Target.PHONE:
            phones.append(index)
        elif target.startswith("custom:"):
            key = target.removeprefix("custom:")
            definition = definitions.by_key.get(key)
            if definition is None:
                raise ImportMappingInvalidError(details={"reason": "unknown_field", "field": key})
            if any(existing == definition.id for _, existing, _ in custom):
                raise ImportMappingInvalidError(
                    details={"reason": "repeated_target", "target": target}
                )
            custom.append((index, definition.id, key))
        else:
            if target in singles:
                raise ImportMappingInvalidError(
                    details={"reason": "repeated_target", "target": target}
                )
            singles[target] = index
    if not phones:
        raise ImportMappingInvalidError(details={"reason": "no_phone_column"})
    missing_tags = set(mapping.options.tag_ids) - set(
        session.scalars(
            select(Tag.id).where(
                Tag.organization_id == organization_id, Tag.id.in_(mapping.options.tag_ids)
            )
        )
    )
    if missing_tags:
        raise ImportMappingInvalidError(
            details={"reason": "unknown_tag", "tag_ids": sorted(map(str, missing_tags))}
        )
    return CompiledMapping(
        name_index=singles.get(Target.DISPLAY_NAME),
        email_index=singles.get(Target.EMAIL),
        opt_in_index=singles.get(Target.OPT_IN_STATUS),
        tags_index=singles.get(Target.TAGS),
        phone_indexes=sorted(phones),
        custom=sorted(custom),
        columns=headers,
        options=mapping.options,
    )


@dataclass(slots=True)
class RowPlan:
    outcome: RowOutcome
    error_code: str | None = None
    column: str | None = None
    excerpt: str | None = None
    contact_id: UUID | None = None
    phones: list[str] = field(default_factory=list)
    display_name: str | None = None
    email: str | None = None
    opt_in: OptInStatus | None = None
    tag_names: list[str] = field(default_factory=list)
    custom: list[tuple[UUID, str, str]] = field(default_factory=list)  # (definition, key, value)

    def values(self) -> dict[str, str]:
        shown: dict[str, str] = {}
        if self.display_name:
            shown["display_name"] = self.display_name
        if self.email:
            shown["email"] = self.email
        if self.phones:
            shown["phones"] = ", ".join(self.phones)
        if self.opt_in is not None:
            shown["opt_in_status"] = self.opt_in.value
        if self.tag_names:
            shown["tags"] = ", ".join(self.tag_names)
        for _, key, value in self.custom:
            shown[f"custom:{key}"] = value
        return shown


def _fail(code: str, mapping: CompiledMapping, index: int | None, raw: str | None) -> RowPlan:
    column = mapping.columns[index] if index is not None else None
    return RowPlan(RowOutcome.FAILED, error_code=code, column=column, excerpt=sanitize_excerpt(raw))


def plan_row(  # noqa: PLR0911, PLR0912, PLR0915  # one rule per branch reads best here
    session: Session, organization_id: UUID, mapping: CompiledMapping, row: list[str]
) -> RowPlan:
    """What a row would do. Reads only; ``apply_row`` does the writing."""
    if not row:
        return RowPlan(RowOutcome.SKIPPED, error_code="ROW_EMPTY")
    plan = RowPlan(RowOutcome.CREATED)

    for index in mapping.phone_indexes:
        raw = row[index]
        if not raw.strip():
            continue
        normalized = normalize_phone(raw, mapping.options.default_country)
        if isinstance(normalized, PhoneProblem):
            return _fail(normalized.code, mapping, index, raw)
        if normalized not in plan.phones:
            plan.phones.append(normalized)
    if not plan.phones:
        return _fail("PHONE_MISSING", mapping, mapping.phone_indexes[0], None)

    if mapping.name_index is not None and (raw := row[mapping.name_index].strip()):
        if len(raw) > MAX_NAME_CHARS:
            return _fail("NAME_TOO_LONG", mapping, mapping.name_index, raw)
        plan.display_name = raw
    if mapping.email_index is not None and (raw := row[mapping.email_index].strip()):
        email = normalize_email(raw)
        if email is None:
            return _fail("EMAIL_INVALID", mapping, mapping.email_index, raw)
        plan.email = email
    if mapping.opt_in_index is not None and (raw := row[mapping.opt_in_index].strip()):
        opt_in = _OPT_IN.get(raw.casefold().replace("-", " ").strip())
        if opt_in is None:
            return _fail("OPT_IN_INVALID", mapping, mapping.opt_in_index, raw)
        plan.opt_in = opt_in
    if mapping.tags_index is not None and (raw := row[mapping.tags_index].strip()):
        names: dict[str, str] = {}
        for part in _TAG_SPLIT.split(raw):
            name = part.strip()
            if not name:
                continue
            if len(name) > MAX_TAG_CHARS:
                return _fail("TAG_TOO_LONG", mapping, mapping.tags_index, name)
            names.setdefault(name.casefold(), name)
        if len(names) > MAX_TAGS_PER_ROW:
            return _fail("TOO_MANY_TAGS", mapping, mapping.tags_index, raw)
        plan.tag_names = list(names.values())
    if mapping.custom:
        definitions = {
            d.id: d for d in FieldDefinitions.load(session, organization_id).by_key.values()
        }
        for index, definition_id, key in mapping.custom:
            raw = row[index]
            if not raw.strip():
                continue
            definition = definitions.get(definition_id)
            if definition is None:  # archived since the import started
                continue
            value = normalize_field_value(definition.field_type, raw)
            if value is None:
                return _fail("CUSTOM_FIELD_INVALID", mapping, index, raw)
            plan.custom.append((definition_id, key, value))

    owners = {owner_of_number(session, organization_id, phone) for phone in plan.phones} - {None}
    if len(owners) > 1:
        return _fail(
            "PHONES_ON_DIFFERENT_CONTACTS",
            mapping,
            mapping.phone_indexes[0],
            ", ".join(plan.phones),
        )
    if owners:
        (owner,) = owners
        plan.contact_id = owner
        status = session.scalar(
            select(Contact.status).where(
                Contact.organization_id == organization_id, Contact.id == owner
            )
        )
        if status is ContactStatus.MERGED:  # cannot happen after a clean merge; be safe anyway
            return _fail("CONTACT_MERGED", mapping, mapping.phone_indexes[0], None)
        plan.outcome = RowOutcome.UPDATED if mapping.options.update_existing else RowOutcome.SKIPPED
        if plan.outcome is RowOutcome.SKIPPED:
            plan.error_code = "CONTACT_EXISTS"
    return plan


def _tag_ids(session: Session, organization_id: UUID, names: list[str]) -> list[UUID]:
    if not names:
        return []
    wanted = {name.casefold(): name for name in names}
    found = {
        tag.name.casefold(): tag.id
        for tag in session.scalars(
            select(Tag).where(
                Tag.organization_id == organization_id, func.lower(Tag.name).in_(list(wanted))
            )
        )
    }
    for folded, name in wanted.items():
        if folded not in found:
            tag = Tag(organization_id=organization_id, name=name)
            session.add(tag)
            session.flush()
            found[folded] = tag.id
    return list(found.values())


def apply_row(
    session: Session, organization_id: UUID, mapping: CompiledMapping, plan: RowPlan
) -> RowPlan:
    """Write a CREATED or UPDATED plan. The caller wraps it in a savepoint. An update that
    changes nothing is reported as skipped (``NO_CHANGES``) so the totals stay honest."""
    now = utcnow()
    changed = False
    if plan.outcome is RowOutcome.CREATED:
        contact = Contact(
            organization_id=organization_id,
            display_name=plan.display_name,
            email=plan.email,
            source=ContactSource.CSV_IMPORT,
        )
        session.add(contact)
        session.flush()
        changed = True
    else:
        contact = session.scalars(
            select(Contact)
            .where(Contact.organization_id == organization_id, Contact.id == plan.contact_id)
            .with_for_update()
        ).one()
        if plan.display_name and contact.display_name != plan.display_name:
            contact.display_name, changed = plan.display_name, True
        if plan.email and contact.email != plan.email:
            contact.email, changed = plan.email, True
    plan.contact_id = contact.id

    existing = {
        phone.e164: phone
        for phone in session.scalars(
            select(ContactPhoneNumber).where(
                ContactPhoneNumber.organization_id == organization_id,
                ContactPhoneNumber.contact_id == contact.id,
            )
        )
    }
    has_primary = any(phone.is_primary for phone in existing.values())
    for e164 in plan.phones:
        phone = existing.get(e164)
        if phone is None:
            phone = ContactPhoneNumber(
                organization_id=organization_id,
                contact_id=contact.id,
                e164=e164,
                is_primary=not has_primary,
                opt_in_status=plan.opt_in or OptInStatus.UNKNOWN,
                opt_in_changed_at=now if plan.opt_in not in (None, OptInStatus.UNKNOWN) else None,
            )
            session.add(phone)
            has_primary, changed = True, True
        elif plan.opt_in is not None and phone.opt_in_status is not plan.opt_in:
            phone.opt_in_status, phone.opt_in_changed_at, changed = plan.opt_in, now, True
    session.flush()

    tag_ids = _tag_ids(session, organization_id, plan.tag_names) + list(mapping.options.tag_ids)
    if add_tags(session, organization_id, contact.id, tag_ids):
        changed = True
    for definition_id, _, value in plan.custom:
        if set_field_value(session, organization_id, contact.id, definition_id, value):
            changed = True
    if changed and plan.outcome is RowOutcome.UPDATED:
        contact.updated_at = now
    session.flush()
    if not changed:
        plan.outcome, plan.error_code = RowOutcome.SKIPPED, "NO_CHANGES"
    return plan


# --- upload, preview, start, cancel -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ScannedFile:
    sha256: str
    size: int
    delimiter: str
    columns: list[str]
    total_rows: int


def scan_file(file: IO[bytes], *, max_rows: int) -> ScannedFile:
    """Hash the file and check every line once, so a bad file is refused before any import."""
    file.seek(0)
    digest = hashlib.sha256()
    size = 0
    while chunk := file.read(1024 * 1024):
        digest.update(chunk)
        size += len(chunk)
    file.seek(0)
    stream = text_stream(file)
    try:
        header, rows = read_header(stream)
        total = 0
        for _ in rows:
            total += 1
            if total > max_rows:
                raise ImportFileTooLargeError(details={"max_rows": max_rows})
    except CsvFormatError as exc:
        raise ImportFileInvalidError(details={"reason": exc.code, "line": exc.detail}) from exc
    finally:
        stream.detach()
    if total == 0:
        raise ImportFileInvalidError(details={"reason": "CSV_NO_ROWS", "line": None})
    file.seek(0)
    return ScannedFile(
        sha256=digest.hexdigest(),
        size=size,
        delimiter=header.delimiter,
        columns=header.columns,
        total_rows=total,
    )


def _folded(name: str) -> str:
    return "".join(ch for ch in name.casefold() if ch.isalnum())


def suggest_mapping(session: Session, organization_id: UUID, columns: list[str]) -> dict[str, str]:
    """A first guess from header names; people check it in the preview step."""
    fields = FieldDefinitions.load(session, organization_id).by_key.values()
    by_name = {_folded(definition.key): definition.key for definition in fields}
    by_name.update({_folded(definition.label): definition.key for definition in fields})
    taken: set[str] = set()
    suggestion: dict[str, str] = {}
    for column in columns:
        folded = _folded(column)
        target = Target.IGNORE.value
        for candidate, aliases in _ALIASES.items():
            if folded in aliases and (candidate == Target.PHONE or candidate not in taken):
                target = candidate
                break
        else:
            if folded in by_name and f"custom:{by_name[folded]}" not in taken:
                target = f"custom:{by_name[folded]}"
        taken.add(target)
        suggestion[column] = target
    return suggestion


def store_upload(  # mirrors the route's inputs
    session: Session,
    settings: Settings,
    storage: ObjectStorage,
    organization_id: UUID,
    *,
    file: IO[bytes],
    filename: str | None,
    allow_duplicate: bool,
    actor: AuditActor,
) -> ImportJob:
    scanned = scan_file(file, max_rows=settings.contacts_import_max_rows)
    if not allow_duplicate:
        earlier = session.scalar(
            select(ImportJob.id)
            .where(
                ImportJob.organization_id == organization_id,
                ImportJob.sha256 == scanned.sha256,
                ImportJob.state.not_in([ImportState.FAILED, ImportState.CANCELLED]),
            )
            .order_by(ImportJob.id.desc())
            .limit(1)
        )
        if earlier is not None:
            raise DuplicateImportFileError(details={"import_id": str(earlier)})
    job_id = new_id()
    key = tenant_key(organization_id, AREA, job_id)
    job = ImportJob(
        id=job_id,
        organization_id=organization_id,
        state=ImportState.UPLOADED,
        filename=(filename or "contacts.csv")[:255],
        storage_key=key,
        size_bytes=scanned.size,
        sha256=scanned.sha256,
        delimiter=scanned.delimiter,
        headers=scanned.columns,
        total_rows=scanned.total_rows,
        created_by_user_id=actor.user_id,
    )
    session.add(job)
    session.flush()
    storage.put(key, file, size=scanned.size, content_type=CONTENT_TYPE)
    record_audit(
        session,
        actor=actor,
        action="contacts.import_uploaded",
        organization_id=organization_id,
        entity_type="contact_import",
        entity_id=job_id,
        summary={"rows": scanned.total_rows, "bytes": scanned.size},
    )
    session.commit()
    return job


def get_import(
    session: Session, organization_id: UUID, job_id: UUID, *, for_update: bool = False
) -> ImportJob:
    query = select(ImportJob).where(
        ImportJob.organization_id == organization_id, ImportJob.id == job_id
    )
    if for_update:
        query = query.with_for_update()
    job = session.scalars(query).one_or_none()
    if job is None:
        raise ImportJobNotFoundError
    return job


def list_imports(session: Session, organization_id: UUID, page: PageParams) -> Page[ImportJob]:
    query = select(ImportJob).where(ImportJob.organization_id == organization_id)
    if page.after is not None:
        query = query.where(ImportJob.id < page.after)
    rows = list(session.scalars(query.order_by(ImportJob.id.desc()).limit(page.limit + 1)))
    has_more = len(rows) > page.limit
    rows = rows[: page.limit]
    return Page(items=rows, next_cursor=rows[-1].id if has_more and rows else None)


def list_row_errors(
    session: Session, organization_id: UUID, job_id: UUID, page: PageParams
) -> Page[ImportRowError]:
    get_import(session, organization_id, job_id)
    query = select(ImportRowError).where(
        ImportRowError.organization_id == organization_id, ImportRowError.job_id == job_id
    )
    if page.after is not None:
        query = query.where(ImportRowError.id > page.after)
    rows = list(session.scalars(query.order_by(ImportRowError.id).limit(page.limit + 1)))
    has_more = len(rows) > page.limit
    rows = rows[: page.limit]
    return Page(items=rows, next_cursor=rows[-1].id if has_more and rows else None)


def _open_rows(storage: ObjectStorage, key: str) -> Iterator[list[str]]:
    with storage.open(key) as binary:
        stream = text_stream(binary)
        try:
            _, rows = read_header(stream)
            yield from rows
        finally:
            stream.detach()


def preview(
    session: Session,
    settings: Settings,
    storage: ObjectStorage,
    organization_id: UUID,
    job_id: UUID,
    mapping: ImportMapping,
) -> list[PreviewRow]:
    job = get_import(session, organization_id, job_id)
    if job.state is not ImportState.UPLOADED:
        raise ImportStateError(details={"state": job.state.value})
    compiled = compile_mapping(session, organization_id, job.headers, mapping)
    previewed: list[PreviewRow] = []
    try:
        for number, row in enumerate(_open_rows(storage, job.storage_key), start=1):
            if number > settings.contacts_import_preview_rows:
                break
            plan = plan_row(session, organization_id, compiled, row)
            previewed.append(
                PreviewRow(
                    row_number=number,
                    outcome=plan.outcome,
                    error_code=plan.error_code,
                    column=plan.column,
                    contact_id=plan.contact_id,
                    values=plan.values() if plan.outcome is not RowOutcome.FAILED else {},
                )
            )
    except CsvFormatError as exc:  # checked at upload, so only a changed object gets here
        raise ImportFileInvalidError(details={"reason": exc.code, "line": exc.detail}) from exc
    return previewed


def start(
    session: Session,
    organization_id: UUID,
    job_id: UUID,
    mapping: ImportMapping,
    *,
    actor: AuditActor,
) -> ImportJob:
    job = get_import(session, organization_id, job_id, for_update=True)
    if job.state is not ImportState.UPLOADED:
        raise ImportStateError(details={"state": job.state.value})
    compile_mapping(session, organization_id, job.headers, mapping)
    dumped = mapping.model_dump(mode="json")
    job.mapping = dumped["columns"]
    job.options = dumped["options"]
    job.state = ImportState.QUEUED
    job.queued_at = utcnow()
    outbox.add_event(
        session,
        event_type=IMPORT_QUEUED,
        aggregate_type="contact_import",
        aggregate_id=job.id,
        organization_id=organization_id,
        payload={"import_id": str(job.id)},
    )
    record_audit(
        session,
        actor=actor,
        action="contacts.import_started",
        organization_id=organization_id,
        entity_type="contact_import",
        entity_id=job.id,
        summary={"rows": job.total_rows, "update_existing": mapping.options.update_existing},
    )
    session.commit()
    return job


def cancel(
    session: Session, organization_id: UUID, job_id: UUID, *, actor: AuditActor
) -> ImportJob:
    """Stop a job. A running job stops after its current chunk; rows already done stay done."""
    job = get_import(session, organization_id, job_id, for_update=True)
    if job.state not in _UNSETTLED:
        raise ImportStateError(details={"state": job.state.value})
    job.state = ImportState.CANCELLED
    job.finished_at = utcnow()
    job.error_code = "cancelled"
    record_audit(
        session,
        actor=actor,
        action="contacts.import_cancelled",
        organization_id=organization_id,
        entity_type="contact_import",
        entity_id=job.id,
        summary={"processed_rows": job.processed_rows},
    )
    session.commit()
    return job


# --- the worker --------------------------------------------------------------------------------


class RunOutcome(StrEnum):
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"  # not ours to run (already finished, or never started)


@dataclass(frozen=True, slots=True)
class RunResult:
    outcome: RunOutcome
    delete_key: str | None = None  # the uploaded file, to delete once the job is settled


class ImportRunner:
    def __init__(self, session: Session, settings: Settings, storage: ObjectStorage) -> None:
        self.session = session
        self.settings = settings
        self.storage = storage

    def run(self, organization_id: UUID, job_id: UUID) -> RunResult:
        bind_tenant(self.session, organization_id)
        job = self.session.scalars(
            select(ImportJob)
            .where(ImportJob.organization_id == organization_id, ImportJob.id == job_id)
            .with_for_update()
        ).one_or_none()
        if job is None or job.state not in (ImportState.QUEUED, ImportState.RUNNING):
            return RunResult(RunOutcome.SKIPPED)
        if job.state is ImportState.QUEUED:
            job.state = ImportState.RUNNING
            job.started_at = utcnow()
        job.updated_at = utcnow()
        self.session.commit()

        mapping = ImportMapping.model_validate({"columns": job.mapping, "options": job.options})
        try:
            compiled = compile_mapping(self.session, organization_id, job.headers, mapping)
        except ImportMappingInvalidError:  # a field or tag was removed after the start
            return self._finish(
                organization_id, job_id, ImportState.FAILED, "mapping_no_longer_valid"
            )
        try:
            return self._run_rows(organization_id, job_id, compiled)
        except CsvFormatError:
            self.session.rollback()
            return self._finish(organization_id, job_id, ImportState.FAILED, "file_unreadable")
        except StorageUnavailableError:
            self.session.rollback()
            raise  # transient: the task retries and resumes from processed_rows

    def _run_rows(
        self, organization_id: UUID, job_id: UUID, compiled: CompiledMapping
    ) -> RunResult:
        chunk = self.settings.contacts_import_chunk_rows
        job = self.session.get_one(ImportJob, job_id)
        done = job.processed_rows
        storage_key = job.storage_key
        counts = dict.fromkeys(RowOutcome, 0)
        errors: list[ImportRowError] = []
        for number, row in enumerate(_open_rows(self.storage, storage_key), start=1):
            if number <= done:
                continue  # finished by an earlier attempt
            plan = self._apply(organization_id, compiled, row)
            counts[plan.outcome] += 1
            if plan.outcome in (RowOutcome.SKIPPED, RowOutcome.FAILED):
                errors.append(
                    ImportRowError(
                        organization_id=organization_id,
                        job_id=job_id,
                        row_number=number,
                        outcome=plan.outcome,
                        error_code=plan.error_code or "UNKNOWN",
                        column=plan.column,
                        value_excerpt=plan.excerpt,
                    )
                )
            if number % chunk == 0:
                if not self._checkpoint(organization_id, job_id, number, counts, errors):
                    return RunResult(RunOutcome.CANCELLED, delete_key=storage_key)
                counts = dict.fromkeys(RowOutcome, 0)
                errors = []
                done = number
        last = done + sum(counts.values())
        if not self._checkpoint(organization_id, job_id, last, counts, errors):
            return RunResult(RunOutcome.CANCELLED, delete_key=storage_key)
        return self._finish(organization_id, job_id, ImportState.COMPLETED, None)

    def _apply(self, organization_id: UUID, compiled: CompiledMapping, row: list[str]) -> RowPlan:
        try:
            with self.session.begin_nested():
                plan = plan_row(self.session, organization_id, compiled, row)
                if plan.outcome in (RowOutcome.CREATED, RowOutcome.UPDATED):
                    apply_row(self.session, organization_id, compiled, plan)
                return plan
        except IntegrityError:  # someone else added the same number at the same moment
            return RowPlan(RowOutcome.FAILED, error_code="ROW_CONFLICT")

    def _checkpoint(
        self,
        organization_id: UUID,
        job_id: UUID,
        processed: int,
        counts: dict[RowOutcome, int],
        errors: list[ImportRowError],
    ) -> bool:
        """Save a chunk's results with the job's progress, in one commit. False if the job was
        cancelled meanwhile (then the chunk is still kept: those rows were really applied)."""
        self.session.add_all(errors)
        job = self.session.scalars(
            select(ImportJob)
            .where(ImportJob.organization_id == organization_id, ImportJob.id == job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one()
        job.processed_rows = processed
        job.created_count += counts[RowOutcome.CREATED]
        job.updated_count += counts[RowOutcome.UPDATED]
        job.skipped_count += counts[RowOutcome.SKIPPED]
        job.failed_count += counts[RowOutcome.FAILED]
        job.updated_at = utcnow()
        still_running = job.state is ImportState.RUNNING
        self.session.commit()
        return still_running

    def _finish(
        self, organization_id: UUID, job_id: UUID, state: ImportState, error: str | None
    ) -> RunResult:
        job = self.session.scalars(
            select(ImportJob)
            .where(ImportJob.organization_id == organization_id, ImportJob.id == job_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).one()
        if job.state is not ImportState.RUNNING:  # cancelled at the last moment
            self.session.commit()
            return RunResult(RunOutcome.CANCELLED, delete_key=job.storage_key)
        job.state = state
        job.error_code = error
        job.finished_at = utcnow()
        record_audit(
            self.session,
            actor=AuditActor.system(),
            action="contacts.import_finished",
            organization_id=organization_id,
            entity_type="contact_import",
            entity_id=job_id,
            summary={
                "state": state.value,
                "created": job.created_count,
                "updated": job.updated_count,
                "skipped": job.skipped_count,
                "failed": job.failed_count,
            },
        )
        key = job.storage_key
        self.session.commit()
        logger.info("contacts.import_finished", import_id=str(job_id), state=state.value)
        outcome = RunOutcome.COMPLETED if state is ImportState.COMPLETED else RunOutcome.FAILED
        return RunResult(outcome, delete_key=key)


# --- the sweeper -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ImportSweepResult:
    redispatch: list[tuple[UUID, UUID]]
    to_delete: list[str]


def sweep_imports(session: Session, settings: Settings, *, limit: int = 200) -> ImportSweepResult:
    """Platform job: restart jobs a lost worker left behind, and drop uploads never started."""
    now = utcnow()
    stale = now - timedelta(seconds=settings.contacts_job_stale_after_seconds)
    abandoned = now - timedelta(days=1)
    with platform_scope(session):
        to_delete = list(
            session.scalars(
                update(ImportJob)
                .where(ImportJob.state == ImportState.UPLOADED, ImportJob.created_at < abandoned)
                .values(state=ImportState.CANCELLED, error_code="never_started", finished_at=now)
                .returning(ImportJob.storage_key)
            )
        )
        redispatch = session.execute(
            select(ImportJob.organization_id, ImportJob.id)
            .where(
                ImportJob.state.in_([ImportState.QUEUED, ImportState.RUNNING]),
                ImportJob.updated_at < stale,
            )
            .order_by(ImportJob.updated_at)
            .limit(limit)
        ).all()
    session.commit()
    return ImportSweepResult(
        redispatch=[(row[0], row[1]) for row in redispatch], to_delete=to_delete
    )


@contextmanager
def spooled_file() -> Iterator[IO[bytes]]:
    """Somewhere to hold an upload: memory first, disk above 1 MB."""
    with tempfile.SpooledTemporaryFile(max_size=1024 * 1024) as file:
        yield file
