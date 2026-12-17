"""Turn one Meta webhook change (``field`` + ``value``) into typed events. Pure: no I/O.

Meta's payloads are documented, but some shapes are not verified against real traffic yet:
the business-scoped user ID (BSUID) field names and the Coexistence ``history`` /
``smb_message_echoes`` shapes. Everything here is parsed defensively: a missing or oddly typed
value is skipped, never trusted, and never crashes the worker.

Shapes handled (abridged):

    messages                 value.metadata.phone_number_id
                             value.contacts[]   {wa_id, profile.name, user_id?}
                             value.messages[]   {from, from_user_id?, id, timestamp, type,
                                                 <type object>, context.id?}
                             value.statuses[]   {id, status, timestamp, recipient_id,
                                                 biz_opaque_callback_data?, errors[]?}
    smb_message_echoes       value.message_echoes[] {from, to, id, timestamp, type, ...}
    history                  value.history[] {metadata.progress, threads[] {id, messages[]}}
    message_template_status_update   {event, message_template_id}
    phone_number_quality_update      {display_phone_number, event, current_limit}
    smb_app_state_sync, account_update   acknowledged, nothing to change yet
"""

from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import UTC, datetime
from typing import Any

MESSAGES = "messages"
ECHOES = "smb_message_echoes"
HISTORY = "history"
APP_STATE_SYNC = "smb_app_state_sync"
ACCOUNT_UPDATE = "account_update"
TEMPLATE_STATUS = "message_template_status_update"
PHONE_QUALITY = "phone_number_quality_update"

SUPPORTED_FIELDS = frozenset(
    {MESSAGES, ECHOES, HISTORY, APP_STATE_SYNC, ACCOUNT_UPDATE, TEMPLATE_STATUS, PHONE_QUALITY}
)
# Fields whose events belong to one phone number (the rest belong to the WABA).
PHONE_FIELDS = frozenset({MESSAGES, ECHOES, HISTORY, APP_STATE_SYNC})

_PREVIEW_TYPES = ("text", "image", "video", "audio", "document", "sticker", "location")


@dataclass(frozen=True, slots=True)
class InboundMessage:
    """A message the customer sent (or, with ``from_history``, sent before onboarding)."""

    wamid: str
    wa_id: str | None
    bsuid: str | None
    profile_name: str | None
    occurred_at: datetime
    message_type: str
    content: dict[str, Any]
    reply_to_wamid: str | None
    from_history: bool = False


@dataclass(frozen=True, slots=True)
class OutboundEcho:
    """A message the business sent from the WhatsApp Business App (Coexistence), or an
    outbound message from imported history. Stored, never sent by us."""

    wamid: str
    wa_id: str | None
    bsuid: str | None
    occurred_at: datetime
    message_type: str
    content: dict[str, Any]
    from_history: bool = False


@dataclass(frozen=True, slots=True)
class StatusUpdate:
    wamid: str
    status: str
    occurred_at: datetime
    recipient_id: str | None
    callback_data: str | None
    errors: list[dict[str, Any]] | None


@dataclass(frozen=True, slots=True)
class TemplateStatusChange:
    meta_template_id: str
    status: str


@dataclass(frozen=True, slots=True)
class PhoneQualityChange:
    display_phone_number: str
    quality_rating: str | None
    messaging_limit_tier: str | None


@dataclass(slots=True)
class NormalizedChange:
    field: str
    meta_phone_number_id: str | None = None
    inbound: list[InboundMessage] = dataclass_field(default_factory=list)
    echoes: list[OutboundEcho] = dataclass_field(default_factory=list)
    statuses: list[StatusUpdate] = dataclass_field(default_factory=list)
    template_status: TemplateStatusChange | None = None
    phone_quality: PhoneQualityChange | None = None
    history_progress: int | None = None  # 0-100; 100 means the history import finished
    supported: bool = True


# --- small defensive readers --------------------------------------------------------------------


def _str(value: Any) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[dict[str, Any]]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _timestamp(value: Any) -> datetime | None:
    """Meta sends Unix seconds as a string."""
    text = _str(value)
    if text is None or not text.isdigit():
        return None
    return datetime.fromtimestamp(int(text), tz=UTC)


def _content(message: dict[str, Any], message_type: str) -> dict[str, Any]:
    """The type's own object (``text``, ``image``...), kept as Meta sent it."""
    body = message.get(message_type)
    content: dict[str, Any] = dict(body) if isinstance(body, dict) else {}
    return content


def preview_text(message_type: str, content: dict[str, Any]) -> str:
    """A short line for the conversation list."""
    if message_type == "text":
        return str(content.get("body") or "")[:200]
    if message_type == "template":
        return f"[template: {content.get('name', '')}]"[:200]
    caption = content.get("caption")
    if isinstance(caption, str) and caption:
        return f"[{message_type}] {caption}"[:200]
    return f"[{message_type if message_type in _PREVIEW_TYPES else 'message'}]"


# --- per-field parsers ---------------------------------------------------------------------------


def _contacts_by_wa_id(value: dict[str, Any]) -> dict[str, dict[str, Any]]:
    contacts: dict[str, dict[str, Any]] = {}
    for contact in _list(value.get("contacts")):
        key = _str(contact.get("wa_id")) or _str(contact.get("user_id"))
        if key:
            contacts[key] = contact
    return contacts


def _parse_messages(value: dict[str, Any], change: NormalizedChange) -> None:
    contacts = _contacts_by_wa_id(value)
    only_contact = next(iter(contacts.values())) if len(contacts) == 1 else {}
    for message in _list(value.get("messages")):
        wamid = _str(message.get("id"))
        occurred_at = _timestamp(message.get("timestamp"))
        message_type = _str(message.get("type")) or "unknown"
        wa_id = _str(message.get("from"))
        bsuid = _str(message.get("from_user_id"))
        if wamid is None or occurred_at is None or (wa_id is None and bsuid is None):
            continue
        contact = contacts.get(wa_id or "") or contacts.get(bsuid or "") or only_contact
        bsuid = bsuid or _str(contact.get("user_id"))
        profile_name = _str(_dict(contact.get("profile")).get("name"))
        change.inbound.append(
            InboundMessage(
                wamid=wamid,
                wa_id=wa_id,
                bsuid=bsuid,
                profile_name=profile_name,
                occurred_at=occurred_at,
                message_type=message_type[:32],
                content=_content(message, message_type),
                reply_to_wamid=_str(_dict(message.get("context")).get("id")),
            )
        )
    for status in _list(value.get("statuses")):
        wamid = _str(status.get("id"))
        status_name = _str(status.get("status"))
        occurred_at = _timestamp(status.get("timestamp"))
        if wamid is None or status_name is None or occurred_at is None:
            continue
        errors = _list(status.get("errors")) or None
        change.statuses.append(
            StatusUpdate(
                wamid=wamid,
                status=status_name.lower(),
                occurred_at=occurred_at,
                recipient_id=_str(status.get("recipient_id")),
                callback_data=_str(status.get("biz_opaque_callback_data")),
                errors=errors,
            )
        )


def _echo(message: dict[str, Any], *, customer: str | None, history: bool) -> OutboundEcho | None:
    wamid = _str(message.get("id"))
    occurred_at = _timestamp(message.get("timestamp"))
    message_type = _str(message.get("type")) or "unknown"
    bsuid = _str(message.get("to_user_id"))
    if wamid is None or occurred_at is None or (customer is None and bsuid is None):
        return None
    return OutboundEcho(
        wamid=wamid,
        wa_id=customer,
        bsuid=bsuid,
        occurred_at=occurred_at,
        message_type=message_type[:32],
        content=_content(message, message_type),
        from_history=history,
    )


def _parse_echoes(value: dict[str, Any], change: NormalizedChange) -> None:
    for message in _list(value.get("message_echoes")):
        echo = _echo(message, customer=_str(message.get("to")), history=False)
        if echo is not None:
            change.echoes.append(echo)


def _parse_history(value: dict[str, Any], change: NormalizedChange) -> None:
    for chunk in _list(value.get("history")):
        progress = _dict(chunk.get("metadata")).get("progress")
        if isinstance(progress, int | str) and str(progress).isdigit():
            change.history_progress = max(change.history_progress or 0, int(progress))
        for thread in _list(chunk.get("threads")):
            customer = _str(thread.get("id"))
            for message in _list(thread.get("messages")):
                sender = _str(message.get("from"))
                if customer is not None and sender == customer:
                    wamid = _str(message.get("id"))
                    occurred_at = _timestamp(message.get("timestamp"))
                    message_type = _str(message.get("type")) or "unknown"
                    if wamid is None or occurred_at is None:
                        continue
                    change.inbound.append(
                        InboundMessage(
                            wamid=wamid,
                            wa_id=customer,
                            bsuid=None,
                            profile_name=None,
                            occurred_at=occurred_at,
                            message_type=message_type[:32],
                            content=_content(message, message_type),
                            reply_to_wamid=None,
                            from_history=True,
                        )
                    )
                else:
                    echo = _echo(message, customer=customer, history=True)
                    if echo is not None:
                        change.echoes.append(echo)


def normalize(field_name: str, value: Any) -> NormalizedChange:
    value = _dict(value)
    change = NormalizedChange(
        field=field_name,
        meta_phone_number_id=_str(_dict(value.get("metadata")).get("phone_number_id")),
    )
    if field_name == MESSAGES:
        _parse_messages(value, change)
    elif field_name == ECHOES:
        _parse_echoes(value, change)
    elif field_name == HISTORY:
        _parse_history(value, change)
    elif field_name == TEMPLATE_STATUS:
        template_id = _str(value.get("message_template_id"))
        status = _str(value.get("event"))
        if template_id and status:
            change.template_status = TemplateStatusChange(template_id, status)
    elif field_name == PHONE_QUALITY:
        display = _str(value.get("display_phone_number"))
        if display:
            change.phone_quality = PhoneQualityChange(
                display_phone_number=display,
                quality_rating=_str(value.get("quality_rating")),
                messaging_limit_tier=_str(value.get("current_limit")),
            )
    elif field_name not in SUPPORTED_FIELDS:
        change.supported = False
    return change
