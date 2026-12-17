"""Request-side operations: start/complete onboarding, read the registry, ask for work.

Nothing in this file calls Meta. Anything that talks to Meta happens in ``pipeline.py``, in a
Celery task started by an outbox event. That keeps requests fast, and it means a slow or failing
Meta API never holds a database transaction or a web worker hostage (ADR 0003).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.time import utcnow
from app.infrastructure.audit import record_audit
from app.infrastructure.crypto import constant_time_equals, hash_token, new_token
from app.infrastructure.outbox import add_event
from app.modules.identity import OrgAccess
from app.modules.whatsapp_accounts.credentials import CredentialVault
from app.modules.whatsapp_accounts.events import (
    CONNECTION_DISCONNECTED,
    CONNECTION_REVALIDATION_REQUESTED,
    ONBOARDING_CODE_RECEIVED,
    TEMPLATE_SYNC_REQUESTED,
)
from app.modules.whatsapp_accounts.exceptions import (
    ConnectionBusyError,
    ConnectionNotFoundError,
    CredentialMissingError,
    MessagingAccountNotFoundError,
    OnboardingSessionInvalidError,
    OnboardingSessionNotFoundError,
    PhoneNumberNotFoundError,
)
from app.modules.whatsapp_accounts.lifecycle import move_to
from app.modules.whatsapp_accounts.models import (
    AssetStatus,
    ConnectionMode,
    ConnectionState,
    MetaConnection,
    MetaMessagingAccount,
    MetaOnboardingSession,
)
from app.modules.whatsapp_accounts.repository import (
    ConnectionRepository,
    MessagingAccountRepository,
    OnboardingSessionRepository,
    PhoneNumberRepository,
    PortfolioRepository,
    TemplateRepository,
)
from app.modules.whatsapp_accounts.schemas import (
    ConnectionRead,
    MessagingAccountRead,
    OnboardingCancel,
    OnboardingComplete,
    OnboardingSessionCreate,
    OnboardingSessionStarted,
    PhoneNumberRead,
    PhoneNumberUpdate,
    SignupConfig,
    TemplateRead,
)
from app.modules.whatsapp_accounts.state_machine import NEXT_ACTIONS, WORKING_STATES

_RECONNECTABLE = frozenset(
    {
        ConnectionState.IN_PROGRESS,  # the popup was closed without finishing: just retry
        ConnectionState.ACTION_REQUIRED,
        ConnectionState.FAILED,
        ConnectionState.DISCONNECTED,
    }
)


def signup_config(settings: Settings) -> SignupConfig:
    fake = settings.meta_client_mode == "fake"
    configured = fake or bool(
        settings.meta_app_id
        and settings.meta_app_secret
        and settings.meta_embedded_signup_config_id
    )
    return SignupConfig(
        configured=configured,
        mode=settings.meta_client_mode,
        app_id=settings.meta_app_id,
        config_id=settings.meta_embedded_signup_config_id,
        graph_api_version=settings.meta_graph_api_version,
        embedded_signup_version=settings.meta_embedded_signup_version,
    )


class WhatsAppAccountsService:
    def __init__(self, session: Session, settings: Settings, vault: CredentialVault) -> None:
        self.session = session
        self.settings = settings
        self.vault = vault

    # --- helpers ------------------------------------------------------------------------------

    def _connection(self, access: OrgAccess, connection_id: UUID) -> MetaConnection:
        connection = ConnectionRepository(self.session, access.organization_id).get(connection_id)
        if connection is None:
            raise ConnectionNotFoundError
        return connection

    def _nonce_hash(self, nonce: str) -> str:
        return hash_token(nonce, self.settings.auth_refresh_token_pepper.get_secret_value())

    def _checked_session(
        self, access: OrgAccess, session_id: UUID, nonce: str
    ) -> tuple[MetaOnboardingSession, MetaConnection]:
        """The OAuth ``state`` check: is this the attempt WE started, still fresh, unused?"""
        record = OnboardingSessionRepository(self.session, access.organization_id).get(session_id)
        if record is None:
            raise OnboardingSessionNotFoundError
        if (
            record.completed_at is not None
            or record.expires_at < utcnow()
            or not constant_time_equals(record.state_nonce_hash, self._nonce_hash(nonce))
        ):
            raise OnboardingSessionInvalidError
        connection = self._connection(access, record.connection_id)
        if connection.state is not ConnectionState.IN_PROGRESS:
            raise OnboardingSessionInvalidError
        return record, connection

    # --- onboarding ---------------------------------------------------------------------------

    def start_onboarding(
        self, access: OrgAccess, data: OnboardingSessionCreate
    ) -> OnboardingSessionStarted:
        connections = ConnectionRepository(self.session, access.organization_id)
        actor = access.audit_actor
        if data.connection_id is None:
            connection = connections.add(
                MetaConnection(
                    organization_id=access.organization_id,
                    created_by_user_id=access.principal.user_id,
                    state=ConnectionState.CREATED,
                    granted_scopes=[],
                )
            )
            move_to(
                self.session,
                connection,
                ConnectionState.IN_PROGRESS,
                actor=actor,
                reason="embedded_signup_started",
            )
        else:
            connection = self._connection(access, data.connection_id)
            if connection.state not in _RECONNECTABLE:
                raise ConnectionBusyError
            if connection.state is not ConnectionState.IN_PROGRESS:
                move_to(
                    self.session,
                    connection,
                    ConnectionState.IN_PROGRESS,
                    actor=actor,
                    reason="reconnect_started",
                )

        nonce = new_token()
        record = OnboardingSessionRepository(self.session, access.organization_id).add(
            MetaOnboardingSession(
                organization_id=access.organization_id,
                connection_id=connection.id,
                initiated_by_user_id=access.principal.user_id,
                state_nonce_hash=self._nonce_hash(nonce),
                expires_at=utcnow()
                + timedelta(seconds=self.settings.meta_onboarding_session_ttl_seconds),
            )
        )
        self.session.commit()
        return OnboardingSessionStarted(
            session_id=record.id,
            connection_id=connection.id,
            state=nonce,
            expires_at=record.expires_at,
        )

    def complete_onboarding(
        self, access: OrgAccess, session_id: UUID, data: OnboardingComplete
    ) -> ConnectionRead:
        record, connection = self._checked_session(access, session_id, data.state)
        info = data.session_info
        record.completed_at = utcnow()
        record.code_ciphertext = self.vault.encrypt(data.code)  # short-lived, still a secret
        record.session_event = {"event": data.event, "data": info.model_dump(mode="json")}
        # A hint only. The pipeline confirms the mode with Meta's phone number data.
        if info.is_on_biz_app or data.event == "FINISH_WHATSAPP_BUSINESS_APP_ONBOARDING":
            connection.mode = ConnectionMode.COEXISTENCE
        move_to(
            self.session,
            connection,
            ConnectionState.CODE_RECEIVED,
            actor=access.audit_actor,
            reason="embedded_signup_finished",
        )
        add_event(
            self.session,
            event_type=ONBOARDING_CODE_RECEIVED,
            aggregate_type="meta_connection",
            aggregate_id=connection.id,
            organization_id=access.organization_id,
            payload={"connection_id": str(connection.id), "onboarding_session_id": str(record.id)},
        )
        self.session.commit()
        return self.read_connection(access, connection.id)

    def cancel_onboarding(
        self, access: OrgAccess, session_id: UUID, data: OnboardingCancel
    ) -> None:
        record, connection = self._checked_session(access, session_id, data.state)
        record.completed_at = utcnow()
        record.session_event = {
            "event": "CANCEL" if data.reason == "cancelled" else "ERROR",
            "current_step": data.current_step,
            "error_message": data.error_message,
        }
        cancelled = data.reason == "cancelled"
        move_to(
            self.session,
            connection,
            ConnectionState.FAILED,
            actor=access.audit_actor,
            reason="embedded_signup_cancelled" if cancelled else "embedded_signup_error",
            error_code="SIGNUP_CANCELLED" if cancelled else "SIGNUP_ERROR",
            error_message=(
                "The Meta window was closed before finishing. Try connecting again."
                if cancelled
                else "Meta reported an error during signup. Try connecting again."
            ),
        )
        self.session.commit()

    # --- connections --------------------------------------------------------------------------

    def list_connections(self, access: OrgAccess) -> list[ConnectionRead]:
        connections = ConnectionRepository(self.session, access.organization_id).list_all()
        return [
            self._to_read(access, c) for c in connections if c.state is not ConnectionState.CREATED
        ]

    def read_connection(self, access: OrgAccess, connection_id: UUID) -> ConnectionRead:
        return self._to_read(access, self._connection(access, connection_id))

    def revalidate(self, access: OrgAccess, connection_id: UUID) -> ConnectionRead:
        connection = self._connection(access, connection_id)
        if not self.vault.has_token(connection):
            raise CredentialMissingError
        if connection.state in WORKING_STATES:
            raise ConnectionBusyError
        move_to(
            self.session,
            connection,
            ConnectionState.VALIDATING,
            actor=access.audit_actor,
            reason="revalidation_requested",
        )
        add_event(
            self.session,
            event_type=CONNECTION_REVALIDATION_REQUESTED,
            aggregate_type="meta_connection",
            aggregate_id=connection.id,
            organization_id=access.organization_id,
            payload={"connection_id": str(connection.id)},
        )
        self.session.commit()
        return self.read_connection(access, connection.id)

    def disconnect(self, access: OrgAccess, connection_id: UUID) -> None:
        """Stop using the connection NOW; Meta-side cleanup happens in the background."""
        connection = self._connection(access, connection_id)
        if connection.state is ConnectionState.DISCONNECTED:
            return
        move_to(
            self.session,
            connection,
            ConnectionState.DISCONNECTED,
            actor=access.audit_actor,
            reason="disconnected_by_user",
        )
        accounts = MessagingAccountRepository(self.session, access.organization_id).for_connection(
            connection.id
        )
        waba_ids = [account.meta_waba_id for account in accounts]
        for account in accounts:
            account.status = AssetStatus.DISCONNECTED
        for phone in PhoneNumberRepository(self.session, access.organization_id).for_accounts(
            [a.id for a in accounts]
        ):
            phone.status = AssetStatus.DISCONNECTED
        add_event(
            self.session,
            event_type=CONNECTION_DISCONNECTED,
            aggregate_type="meta_connection",
            aggregate_id=connection.id,
            organization_id=access.organization_id,
            payload={"connection_id": str(connection.id), "meta_waba_ids": waba_ids},
        )
        self.session.commit()

    # --- phone numbers & templates ------------------------------------------------------------

    def list_phone_numbers(self, access: OrgAccess) -> list[PhoneNumberRead]:
        phones = PhoneNumberRepository(self.session, access.organization_id).all_numbers()
        return [PhoneNumberRead.model_validate(phone) for phone in phones]

    def update_phone_number(
        self, access: OrgAccess, phone_id: UUID, data: PhoneNumberUpdate
    ) -> PhoneNumberRead:
        phone = PhoneNumberRepository(self.session, access.organization_id).get(phone_id)
        if phone is None:
            raise PhoneNumberNotFoundError
        if phone.sending_paused != data.sending_paused:
            phone.sending_paused = data.sending_paused
            record_audit(
                self.session,
                actor=access.audit_actor,
                action="whatsapp.phone_number_paused"
                if data.sending_paused
                else "whatsapp.phone_number_resumed",
                organization_id=access.organization_id,
                entity_type="meta_phone_number",
                entity_id=phone.id,
                summary={"display_phone_number": phone.display_phone_number},
            )
        self.session.commit()
        return PhoneNumberRead.model_validate(phone)

    def list_templates(
        self,
        access: OrgAccess,
        *,
        messaging_account_id: UUID | None,
        status: str | None,
        include_removed: bool,
    ) -> list[TemplateRead]:
        templates = TemplateRepository(self.session, access.organization_id).search(
            messaging_account_id=messaging_account_id,
            status=status,
            include_removed=include_removed,
        )
        return [TemplateRead.model_validate(t) for t in templates]

    def request_template_sync(self, access: OrgAccess, messaging_account_id: UUID) -> None:
        account = MessagingAccountRepository(self.session, access.organization_id).get(
            messaging_account_id
        )
        if account is None or account.status is not AssetStatus.ACTIVE:
            raise MessagingAccountNotFoundError
        add_event(
            self.session,
            event_type=TEMPLATE_SYNC_REQUESTED,
            aggregate_type="meta_messaging_account",
            aggregate_id=account.id,
            organization_id=access.organization_id,
            payload={"messaging_account_id": str(account.id)},
        )
        self.session.commit()

    # --- views --------------------------------------------------------------------------------

    def _to_read(self, access: OrgAccess, connection: MetaConnection) -> ConnectionRead:
        org = access.organization_id
        accounts: Sequence[MetaMessagingAccount] = MessagingAccountRepository(
            self.session, org
        ).for_connection(connection.id)
        phones = PhoneNumberRepository(self.session, org).for_accounts([a.id for a in accounts])
        portfolios = PortfolioRepository(self.session, org)
        account_reads = []
        for account in accounts:
            portfolio = (
                portfolios.get(account.business_portfolio_id)
                if account.business_portfolio_id
                else None
            )
            read = MessagingAccountRead.model_validate(account)
            read.business_name = portfolio.name if portfolio else None
            read.phone_numbers = [
                PhoneNumberRead.model_validate(p)
                for p in phones
                if p.messaging_account_id == account.id
            ]
            account_reads.append(read)
        return ConnectionRead(
            id=connection.id,
            state=connection.state,
            mode=connection.mode,
            next_action=NEXT_ACTIONS[connection.state],
            is_working=connection.state in WORKING_STATES,
            granted_scopes=list(connection.granted_scopes or []),
            token_expires_at=connection.token_expires_at,
            token_last_validated_at=connection.token_last_validated_at,
            last_error_code=connection.last_error_code,
            last_error_message=connection.last_error_message,
            created_at=connection.created_at,
            state_changed_at=connection.state_changed_at,
            activated_at=connection.activated_at,
            disconnected_at=connection.disconnected_at,
            messaging_accounts=account_reads,
        )
