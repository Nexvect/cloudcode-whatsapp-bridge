"""The team inbox (Phase 6): who sees which conversation, and handling it.

Visibility is enforced in the queries themselves, never by filtering results afterwards::

    admins (inbox.supervise) ── every conversation of the organization
    team managers            ── every conversation of the teams they manage
    team members (agents)    ── unassigned conversations of their teams, and those assigned to
                                them in those teams

A conversation without a team (the organization has no default team) is visible to admins only.
Leaving a team removes its conversations from view at once, because every request reads the
person's current teams. A conversation someone cannot see answers 404, like one that does not
exist, so IDs reveal nothing.

Every change locks the conversation row, records a ``conversation_events`` row, queues a
real-time hint for after the commit, and commits.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, and_, false, func, or_, select, true, tuple_
from sqlalchemy.orm import Session

from app.core.pagination import Page, PageParams
from app.core.time import utcnow
from app.modules.contacts import get_identities
from app.modules.identity import (
    OrgAccess,
    Permission,
    active_member_role,
    permissions_for,
    user_summaries,
)
from app.modules.messaging.exceptions import (
    AssigneeNotEligibleError,
    ConversationNotFoundError,
    InboxActionNotAllowedError,
    InboxTeamNotFoundError,
    MediaNotFoundError,
)
from app.modules.messaging.history import pause_automation, record_event, resume_automation
from app.modules.messaging.live import (
    CONVERSATION_NOTE,
    CONVERSATION_UPDATED,
    queue_conversation_hint,
)
from app.modules.messaging.models import (
    Conversation,
    ConversationEvent,
    ConversationEventType,
    ConversationNote,
    ConversationStatus,
    Message,
    MessageMedia,
)
from app.modules.messaging.schemas import (
    ConversationEventRead,
    ConversationNoteRead,
    ConversationRead,
)
from app.modules.teams import is_active_team, is_team_member, team_names, teams_of_user


def require_eligible_assignee(
    session: Session, organization_id: UUID, team_id: UUID | None, user_id: UUID
) -> None:
    """Raise unless this person may be assigned a conversation of this team. Shared by the
    inbox and automation rules (Phase 7)."""
    role = active_member_role(session, organization_id, user_id)
    if role is None:
        raise AssigneeNotEligibleError(details={"reason": "not_an_active_member"})
    permissions = permissions_for(role)
    if Permission.INBOX_SUPERVISE in permissions:
        return  # admins see every conversation, team or not
    if Permission.INBOX_HANDLE not in permissions:
        raise AssigneeNotEligibleError(details={"reason": "cannot_handle_inbox"})
    if team_id is None or not is_team_member(session, organization_id, team_id, user_id):
        raise AssigneeNotEligibleError(details={"reason": "not_in_team"})


# --- who sees what -------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class InboxScope:
    organization_id: UUID
    user_id: UUID
    sees_all: bool
    member_team_ids: frozenset[UUID]
    managed_team_ids: frozenset[UUID]

    def visible(self) -> ColumnElement[bool]:
        """SQL condition: conversations this person may see."""
        if self.sees_all:
            return true()
        member = list(self.member_team_ids)
        managed = list(self.managed_team_ids)
        conditions: list[ColumnElement[bool]] = []
        if managed:
            conditions.append(Conversation.team_id.in_(managed))
        if member:
            conditions.append(
                and_(
                    Conversation.team_id.in_(member),
                    or_(
                        Conversation.assignee_user_id.is_(None),
                        Conversation.assignee_user_id == self.user_id,
                    ),
                )
            )
        return or_(*conditions) if conditions else false()

    def can_see(self, conversation: Conversation) -> bool:
        if self.sees_all:
            return True
        team = conversation.team_id
        if team is None:
            return False
        if team in self.managed_team_ids:
            return True
        return team in self.member_team_ids and conversation.assignee_user_id in (
            None,
            self.user_id,
        )

    def manages(self, team_id: UUID | None) -> bool:
        return self.sees_all or (team_id is not None and team_id in self.managed_team_ids)

    def may_see_hint(self, hint: dict[str, Any]) -> bool:
        """Should this person be told about a real-time hint? Generous on purpose: the hint
        only says "refetch"; the refetch itself applies the rules above."""
        if hint.get("personal"):
            return str(self.user_id) in hint.get("user_ids", [])
        if self.sees_all:
            return True
        teams = {_as_uuid(value) for value in hint.get("team_ids", [])}
        if str(self.user_id) in hint.get("user_ids", []) and teams & self.member_team_ids:
            return True
        if teams & self.managed_team_ids:
            return True
        return bool(hint.get("team_wide")) and bool(teams & self.member_team_ids)


def _as_uuid(value: object) -> UUID | None:
    try:
        return UUID(str(value))
    except ValueError:
        return None


def scope_for_access(session: Session, access: OrgAccess) -> InboxScope:
    teams = teams_of_user(session, access.organization_id, access.principal.user_id)
    return InboxScope(
        organization_id=access.organization_id,
        user_id=access.principal.user_id,
        sees_all=access.has(Permission.INBOX_SUPERVISE),
        member_team_ids=teams.member_of,
        managed_team_ids=teams.manages,
    )


def scope_for_member(session: Session, organization_id: UUID, user_id: UUID) -> InboxScope | None:
    """The scope from current membership, or None if the person may no longer use the inbox
    (used by the live stream, which outlives the request that opened it)."""
    role = active_member_role(session, organization_id, user_id)
    if role is None:
        return None
    permissions = permissions_for(role)
    if Permission.INBOX_HANDLE not in permissions and Permission.INBOX_SUPERVISE not in permissions:
        return None
    teams = teams_of_user(session, organization_id, user_id)
    return InboxScope(
        organization_id=organization_id,
        user_id=user_id,
        sees_all=Permission.INBOX_SUPERVISE in permissions,
        member_team_ids=teams.member_of,
        managed_team_ids=teams.manages,
    )


# --- reading -------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ConversationFilters:
    status: ConversationStatus | None = None
    team_id: UUID | None = None
    assignee: str | None = None  # "me", "unassigned", or a user ID
    phone_number_id: UUID | None = None
    unread: bool | None = None


def conversation_reads(
    session: Session, organization_id: UUID, rows: Sequence[Conversation]
) -> list[ConversationRead]:
    from app.modules.messaging.service import conversation_read  # noqa: PLC0415  # cycle

    identities = get_identities(session, organization_id, {row.identity_id for row in rows})
    teams = team_names(session, organization_id, {row.team_id for row in rows if row.team_id})
    people = user_summaries(session, {row.assignee_user_id for row in rows if row.assignee_user_id})
    now = utcnow()
    reads = []
    for row in rows:
        assignee = people.get(row.assignee_user_id) if row.assignee_user_id else None
        reads.append(
            conversation_read(
                row,
                identities.get(row.identity_id),
                now,
                team_name=teams.get(row.team_id) if row.team_id else None,
                assignee_name=assignee.full_name if assignee else None,
            )
        )
    return reads


class Inbox:
    def __init__(self, session: Session, scope: InboxScope) -> None:
        self.session = session
        self.scope = scope
        self.org = scope.organization_id

    # --- reads ---------------------------------------------------------------------------------

    def visible_conversation(self, conversation_id: UUID, *, lock: bool = False) -> Conversation:
        query = select(Conversation).where(
            Conversation.organization_id == self.org,
            Conversation.id == conversation_id,
            self.scope.visible(),
        )
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        conversation = self.session.scalars(query).one_or_none()
        if conversation is None:
            raise ConversationNotFoundError
        return conversation

    def list_conversations(
        self, page: PageParams, filters: ConversationFilters
    ) -> Page[ConversationRead]:
        """Most recent activity first. The cursor is the last conversation's id."""
        activity = func.coalesce(Conversation.last_message_at, Conversation.created_at)
        query = select(Conversation).where(
            Conversation.organization_id == self.org, self.scope.visible()
        )
        if filters.status is not None:
            query = query.where(Conversation.status == filters.status)
        if filters.team_id is not None:
            query = query.where(Conversation.team_id == filters.team_id)
        if filters.phone_number_id is not None:
            query = query.where(Conversation.phone_number_id == filters.phone_number_id)
        if filters.unread is True:
            query = query.where(Conversation.unread_count > 0)
        elif filters.unread is False:
            query = query.where(Conversation.unread_count == 0)
        if filters.assignee == "me":
            query = query.where(Conversation.assignee_user_id == self.scope.user_id)
        elif filters.assignee == "unassigned":
            query = query.where(Conversation.assignee_user_id.is_(None))
        elif filters.assignee is not None:
            assignee = _as_uuid(filters.assignee)
            query = query.where(
                Conversation.assignee_user_id == assignee if assignee is not None else false()
            )
        if page.after is not None:
            anchor = self.session.execute(
                select(activity, Conversation.id).where(
                    Conversation.organization_id == self.org,
                    Conversation.id == page.after,
                    self.scope.visible(),
                )
            ).one_or_none()
            if anchor is not None:
                query = query.where(tuple_(activity, Conversation.id) < tuple_(*anchor))
        rows = list(
            self.session.scalars(
                query.order_by(activity.desc(), Conversation.id.desc()).limit(page.limit + 1)
            )
        )
        has_more = len(rows) > page.limit
        rows = rows[: page.limit]
        return Page(
            items=conversation_reads(self.session, self.org, rows),
            next_cursor=rows[-1].id if has_more and rows else None,
        )

    def get(self, conversation_id: UUID) -> ConversationRead:
        return self._read(self.visible_conversation(conversation_id))

    def _read(self, conversation: Conversation) -> ConversationRead:
        return conversation_reads(self.session, self.org, [conversation])[0]

    def list_notes(self, conversation_id: UUID, page: PageParams) -> Page[ConversationNoteRead]:
        """Newest first."""
        self.visible_conversation(conversation_id)
        rows = self._history_page(ConversationNote, conversation_id, page)
        authors = user_summaries(
            self.session, {row.author_user_id for row in rows.items if row.author_user_id}
        )
        return Page(
            items=[
                ConversationNoteRead.model_validate(row).model_copy(
                    update={"author_name": _name(authors, row.author_user_id)}
                )
                for row in rows.items
            ],
            next_cursor=rows.next_cursor,
        )

    def list_events(self, conversation_id: UUID, page: PageParams) -> Page[ConversationEventRead]:
        """Newest first."""
        self.visible_conversation(conversation_id)
        rows = self._history_page(ConversationEvent, conversation_id, page)
        actors = user_summaries(
            self.session, {row.actor_user_id for row in rows.items if row.actor_user_id}
        )
        return Page(
            items=[
                ConversationEventRead.model_validate(row).model_copy(
                    update={"actor_name": _name(actors, row.actor_user_id)}
                )
                for row in rows.items
            ],
            next_cursor=rows.next_cursor,
        )

    def _history_page[T: (ConversationNote, ConversationEvent)](
        self, model: type[T], conversation_id: UUID, page: PageParams
    ) -> Page[T]:
        query = select(model).where(
            model.organization_id == self.org, model.conversation_id == conversation_id
        )
        if page.after is not None:
            anchor = self.session.execute(
                select(model.created_at, model.id).where(
                    model.organization_id == self.org,
                    model.conversation_id == conversation_id,
                    model.id == page.after,
                )
            ).one_or_none()
            if anchor is not None:
                query = query.where(tuple_(model.created_at, model.id) < tuple_(*anchor))
        rows = list(
            self.session.scalars(
                query.order_by(model.created_at.desc(), model.id.desc()).limit(page.limit + 1)
            )
        )
        has_more = len(rows) > page.limit
        rows = rows[: page.limit]
        return Page(items=rows, next_cursor=rows[-1].id if has_more and rows else None)

    def require_media_visible(self, media: MessageMedia) -> None:
        """A file is visible with its conversation; an unsent upload only to its uploader."""
        if self.scope.sees_all:
            return
        if media.message_id is None:
            if media.created_by_user_id != self.scope.user_id:
                raise MediaNotFoundError
            return
        conversation_id = self.session.scalar(
            select(Message.conversation_id).where(
                Message.organization_id == self.org, Message.id == media.message_id
            )
        )
        if conversation_id is None:  # pragma: no cover  # messages are never deleted
            raise MediaNotFoundError
        try:
            self.visible_conversation(conversation_id)
        except ConversationNotFoundError:
            raise MediaNotFoundError from None

    # --- changes -------------------------------------------------------------------------------

    def set_status(self, conversation_id: UUID, status: ConversationStatus) -> ConversationRead:
        conversation = self.visible_conversation(conversation_id, lock=True)
        previous = conversation.status
        if previous is not status:
            conversation.status = status
            conversation.resolved_at = utcnow() if status is ConversationStatus.RESOLVED else None
            record_event(
                self.session,
                conversation,
                ConversationEventType.STATUS_CHANGED,
                actor_user_id=self.scope.user_id,
                from_value=previous,
                to_value=status,
            )
            queue_conversation_hint(self.session, conversation, CONVERSATION_UPDATED)
        return self._commit(conversation)

    def assign(self, conversation_id: UUID, assignee_user_id: UUID | None) -> ConversationRead:
        conversation = self.visible_conversation(conversation_id, lock=True)
        current = conversation.assignee_user_id
        if assignee_user_id == current:
            return self._read(conversation)
        if not self.scope.manages(conversation.team_id):
            # Agents: take an unassigned conversation for themselves, or give back their own.
            me = self.scope.user_id
            claiming = assignee_user_id == me and current is None
            releasing = assignee_user_id is None and current == me
            if not (claiming or releasing):
                raise InboxActionNotAllowedError(details={"reason": "agents_claim_or_release_only"})
        if assignee_user_id is not None:
            self._require_eligible(conversation.team_id, assignee_user_id)
        self._set_assignee(conversation, assignee_user_id, reason=None)
        return self._commit(conversation)

    def set_team(self, conversation_id: UUID, team_id: UUID) -> ConversationRead:
        conversation = self.visible_conversation(conversation_id, lock=True)
        if not self.scope.manages(conversation.team_id):
            raise InboxActionNotAllowedError(details={"reason": "only_managers_move_teams"})
        if not is_active_team(self.session, self.org, team_id):
            raise InboxTeamNotFoundError
        previous_team = conversation.team_id
        if previous_team == team_id:
            return self._read(conversation)
        previous_assignee = conversation.assignee_user_id
        was_unassigned = previous_assignee is None
        conversation.team_id = team_id
        record_event(
            self.session,
            conversation,
            ConversationEventType.TEAM_CHANGED,
            actor_user_id=self.scope.user_id,
            from_value=previous_team,
            to_value=team_id,
        )
        if previous_assignee is not None and not self._eligible(team_id, previous_assignee):
            self._set_assignee(conversation, None, reason="not_in_new_team", hint=False)
        queue_conversation_hint(
            self.session,
            conversation,
            CONVERSATION_UPDATED,
            previous_team_id=previous_team,
            previous_assignee_id=previous_assignee,
            was_unassigned=was_unassigned,
        )
        return self._commit(conversation)

    def take_over(self, conversation_id: UUID) -> ConversationRead:
        conversation = self.visible_conversation(conversation_id, lock=True)
        if pause_automation(
            self.session, conversation, user_id=self.scope.user_id, reason="manual_takeover"
        ):
            queue_conversation_hint(self.session, conversation, CONVERSATION_UPDATED)
        return self._commit(conversation)

    def resume_automation(self, conversation_id: UUID) -> ConversationRead:
        conversation = self.visible_conversation(conversation_id, lock=True)
        if resume_automation(self.session, conversation, user_id=self.scope.user_id):
            queue_conversation_hint(self.session, conversation, CONVERSATION_UPDATED)
        return self._commit(conversation)

    def mark_read(self, conversation_id: UUID) -> ConversationRead:
        conversation = self.visible_conversation(conversation_id, lock=True)
        if conversation.unread_count:
            conversation.unread_count = 0
            queue_conversation_hint(self.session, conversation, CONVERSATION_UPDATED)
        return self._commit(conversation)

    def add_note(self, conversation_id: UUID, body: str) -> ConversationNoteRead:
        conversation = self.visible_conversation(conversation_id)
        note = ConversationNote(
            organization_id=self.org,
            conversation_id=conversation.id,
            author_user_id=self.scope.user_id,
            body=body,
        )
        self.session.add(note)
        queue_conversation_hint(self.session, conversation, CONVERSATION_NOTE)
        self.session.commit()
        authors = user_summaries(self.session, {self.scope.user_id})
        return ConversationNoteRead.model_validate(note).model_copy(
            update={"author_name": _name(authors, self.scope.user_id)}
        )

    # --- helpers -------------------------------------------------------------------------------

    def _commit(self, conversation: Conversation) -> ConversationRead:
        self.session.commit()
        return self._read(conversation)

    def _eligible(self, team_id: UUID | None, user_id: UUID) -> bool:
        try:
            self._require_eligible(team_id, user_id)
        except AssigneeNotEligibleError:
            return False
        return True

    def _require_eligible(self, team_id: UUID | None, user_id: UUID) -> None:
        require_eligible_assignee(self.session, self.org, team_id, user_id)

    def _set_assignee(
        self,
        conversation: Conversation,
        user_id: UUID | None,
        *,
        reason: str | None,
        hint: bool = True,
    ) -> None:
        previous = conversation.assignee_user_id
        conversation.assignee_user_id = user_id
        conversation.assigned_at = utcnow() if user_id is not None else None
        record_event(
            self.session,
            conversation,
            ConversationEventType.ASSIGNED
            if user_id is not None
            else ConversationEventType.UNASSIGNED,
            actor_user_id=self.scope.user_id,
            from_value=previous,
            to_value=user_id,
            reason=reason,
        )
        if hint:
            queue_conversation_hint(
                self.session,
                conversation,
                CONVERSATION_UPDATED,
                previous_assignee_id=previous,
                was_unassigned=previous is None,
            )


def _name(people: dict[UUID, Any], user_id: UUID | None) -> str | None:
    if user_id is None:
        return None
    person = people.get(user_id)
    return person.full_name if person is not None else None
