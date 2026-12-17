"""Background onboarding pipeline: everything that talks to Meta (spec sections 7.2-8.4).

``advance()`` looks at the connection's state and runs the next step, commits, and repeats
until the connection rests (ACTIVE, ACTION_REQUIRED, FAILED, DISCONNECTED):

    CODE_RECEIVED      exchange the code for a token, check it with debug_token
    TOKEN_EXCHANGED    discover WABAs the token is REALLY granted, their numbers, portfolio
    ASSETS_DISCOVERED  subscribe our app to each WABA's webhooks, verify the subscription
    WEBHOOK_SUBSCRIBED standard: register numbers / Coexistence: start the app data sync
    SYNCING            (Coexistence) sync was requested; go on to validation
    VALIDATING         token valid? webhooks on? numbers ready? sync templates → ACTIVE

Why commit after each step? Progress becomes visible to the customer at once, and if the
worker dies or Meta has an outage, a retry RESUMES from the last finished step instead of
starting over (and, e.g., exchanging an already-used code).

Failure handling:
  MetaTransientError    → re-raised; Celery retries later with backoff (state unchanged)
  AUTH / PERMISSION     → ACTION_REQUIRED (a person must reconnect or grant access)
  OnboardingProblem     → ACTION_REQUIRED or FAILED, with a customer-friendly message
  other Meta errors     → FAILED, with a diagnostic stored for support
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import timedelta
from uuid import UUID

import structlog
from redis import Redis
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.time import utcnow
from app.db.tenancy import bind_tenant, platform_scope
from app.infrastructure.audit import AuditActor
from app.infrastructure.locks import redis_lock
from app.infrastructure.meta import (
    MetaApiError,
    MetaErrorKind,
    MetaGraphClient,
    MetaTransientError,
    PhoneNumberInfo,
    TokenInfo,
)
from app.modules.whatsapp_accounts.credentials import CredentialVault
from app.modules.whatsapp_accounts.exceptions import OnboardingProblem
from app.modules.whatsapp_accounts.lifecycle import move_to
from app.modules.whatsapp_accounts.models import (
    AssetStatus,
    ConnectionMode,
    ConnectionState,
    MetaAccountLink,
    MetaBusinessPortfolio,
    MetaConnection,
    MetaMessagingAccount,
    MetaPhoneNumber,
    MetaTemplate,
    MetaTemplateSnapshot,
    MetaWhatsAppAccount,
    SyncState,
)
from app.modules.whatsapp_accounts.repository import (
    AccountLinkRepository,
    ConnectionRepository,
    MessagingAccountRepository,
    OnboardingSessionRepository,
    PhoneNumberRepository,
    PortfolioRepository,
    TemplateRepository,
    WhatsAppAccountRepository,
)
from app.modules.whatsapp_accounts.schemas import EmbeddedSignupSessionInfo
from app.modules.whatsapp_accounts.state_machine import WORKING_STATES

logger = structlog.get_logger(__name__)
# Longer than any single pipeline run; a crashed worker frees the lock after this.
PIPELINE_LOCK_SECONDS = 15 * 60

MANAGEMENT_SCOPE = "whatsapp_business_management"
MESSAGING_SCOPE = "whatsapp_business_messaging"
REQUIRED_SCOPES = frozenset({MANAGEMENT_SCOPE, MESSAGING_SCOPE})
COEXISTENCE_MAX_MPS = 20  # Meta's documented fixed throughput for Coexistence numbers
COEXISTENCE_SYNC_WINDOW = timedelta(hours=24)
COEXISTENCE_SYNC_TYPES = ("smb_app_state_sync", "history")  # contacts/app state, then history
SYSTEM = AuditActor.system()

S = ConnectionState


class OnboardingPipeline:
    def __init__(
        self,
        session: Session,
        *,
        organization_id: UUID,
        client: MetaGraphClient,
        vault: CredentialVault,
        redis: Redis,
    ) -> None:
        self.session = session
        self.redis = redis
        self.org = organization_id
        self.client = client
        self.vault = vault
        bind_tenant(session, organization_id)

    # --- driver -------------------------------------------------------------------------------

    def advance(self, connection_id: UUID) -> ConnectionState | None:
        # Two deliveries of the same event (at-least-once!) must not run the pipeline in
        # parallel, e.g. registering a number twice. The second one simply stops.
        lock_name = f"lock:whatsapp:connection:{connection_id}"
        with redis_lock(self.redis, lock_name, ttl_seconds=PIPELINE_LOCK_SECONDS) as acquired:
            if not acquired:
                logger.info("whatsapp.pipeline_already_running", connection_id=str(connection_id))
                return None
            connection = ConnectionRepository(self.session, self.org).get(connection_id)
            if connection is None:
                return None
            steps = {
                S.CODE_RECEIVED: self._exchange_code,
                S.TOKEN_EXCHANGED: self._discover_assets,
                S.ASSETS_DISCOVERED: self._subscribe_webhooks,
                S.WEBHOOK_SUBSCRIBED: self._prepare_numbers,
                S.SYNCING: self._after_sync_started,
                S.VALIDATING: self._validate,
            }
            while connection.state in WORKING_STATES:
                before = connection.state
                try:
                    steps[connection.state](connection)
                except MetaTransientError:
                    self.session.rollback()
                    raise  # Celery retries the task; we resume from ``before``
                except MetaApiError as exc:
                    self.session.rollback()
                    self._fail_from_meta(connection, exc)
                except OnboardingProblem as problem:
                    self.session.rollback()
                    move_to(
                        self.session,
                        connection,
                        S.FAILED if problem.failed else S.ACTION_REQUIRED,
                        actor=SYSTEM,
                        reason=f"step_{before.value}_problem",
                        error_code=problem.code,
                        error_message=problem.message,
                    )
                self.session.commit()
                if connection.state is before:  # a step must always move the state
                    raise AssertionError(f"step {before} did not change the state")
            return connection.state

    def give_up(self, connection_id: UUID, error: MetaApiError) -> None:
        """Retries are exhausted: stop showing "working…" forever."""
        connection = ConnectionRepository(self.session, self.org).get(connection_id)
        if connection is not None and connection.state in WORKING_STATES:
            move_to(
                self.session,
                connection,
                S.FAILED,
                actor=SYSTEM,
                reason="retries_exhausted",
                error_code="META_UNAVAILABLE",
                error_message=error.message,
                diagnostic=error.diagnostic,
            )

    def _fail_from_meta(self, connection: MetaConnection, exc: MetaApiError) -> None:
        needs_person = exc.error_kind in {MetaErrorKind.AUTH, MetaErrorKind.PERMISSION}
        logger.warning(
            "whatsapp.pipeline_meta_error", state=connection.state.value, **exc.diagnostic
        )
        move_to(
            self.session,
            connection,
            S.ACTION_REQUIRED if needs_person else S.FAILED,
            actor=SYSTEM,
            reason=f"meta_error_in_{connection.state.value}",
            error_code=f"META_{exc.error_kind.value.upper()}",
            error_message=exc.message,
            diagnostic=exc.diagnostic,
        )

    # --- steps --------------------------------------------------------------------------------

    def _exchange_code(self, connection: MetaConnection) -> None:
        record = OnboardingSessionRepository(self.session, self.org).latest_completed_for(
            connection.id
        )
        if record is None or not record.code_ciphertext:
            raise OnboardingProblem(
                "SIGNUP_CODE_MISSING",
                "The Meta sign-in result was lost. Connect again.",
                failed=True,
            )
        try:
            grant = self.client.exchange_code(self.vault.decrypt(record.code_ciphertext))
        except MetaApiError as exc:
            if isinstance(exc, MetaTransientError):
                raise
            # Codes are single-use and short-lived. Nothing a retry can fix.
            raise OnboardingProblem(
                "SIGNUP_CODE_REJECTED",
                "The Meta sign-in expired before we could finish. Connect again.",
                failed=True,
            ) from exc
        info = self.client.debug_token(grant.access_token)
        self._check_token(info)
        self.vault.store(connection, grant, info)
        record.code_ciphertext = None  # used; never needed again
        move_to(self.session, connection, S.TOKEN_EXCHANGED, actor=SYSTEM, reason="code_exchanged")

    def _check_token(self, info: TokenInfo) -> None:
        if not info.is_valid:
            raise OnboardingProblem("META_TOKEN_INVALID", "Meta did not accept the connection.")
        if info.app_id and info.app_id != self.client.credentials.app_id:
            raise OnboardingProblem(
                "META_TOKEN_WRONG_APP", "This Meta grant belongs to a different app.", failed=True
            )
        missing = REQUIRED_SCOPES - set(info.scopes)
        if missing:
            raise OnboardingProblem(
                "META_PERMISSIONS_MISSING",
                "Some WhatsApp permissions were not granted. Reconnect and allow all requested "
                "permissions.",
            )

    def _session_info(self, connection: MetaConnection) -> EmbeddedSignupSessionInfo:
        record = OnboardingSessionRepository(self.session, self.org).latest_completed_for(
            connection.id
        )
        data = ((record.session_event or {}).get("data") if record else None) or {}
        return EmbeddedSignupSessionInfo.model_validate(data)

    def _discover_assets(self, connection: MetaConnection) -> None:
        """Which WABAs may we use? Only those the TOKEN is granted (spec section 7.3).

        The browser's ``messaging_account_ids`` narrow the choice; they never widen it.
        """
        token = self.vault.token_for(connection)
        info = self.client.debug_token(token)
        granted = info.target_ids(MANAGEMENT_SCOPE)
        session_info = self._session_info(connection)
        declared = session_info.messaging_account_ids
        waba_ids = [w for w in declared if w in granted] if declared else granted
        if declared and set(declared) - set(granted):
            logger.warning("whatsapp.declared_waba_not_granted", declared=declared, granted=granted)
        if not waba_ids:
            raise OnboardingProblem(
                "NO_WHATSAPP_ACCOUNT_SHARED",
                "No WhatsApp Business Account was shared with us. Reconnect and select the "
                "account you want to use.",
            )

        accounts = [self._sync_account(connection, token, waba_id) for waba_id in waba_ids]
        self._record_waacs(accounts, session_info.primary_waac_ids)
        phones = [p for account in accounts for p in self._sync_numbers(token, account)]
        if not phones:
            raise OnboardingProblem(
                "NO_PHONE_NUMBER",
                "The shared WhatsApp Business Account has no phone number yet. Add one in Meta, "
                "then check again.",
            )
        if session_info.is_on_biz_app or any(p.is_coexistence for p in phones):
            connection.mode = ConnectionMode.COEXISTENCE
        elif connection.mode is ConnectionMode.UNKNOWN:
            connection.mode = ConnectionMode.STANDARD
        move_to(
            self.session, connection, S.ASSETS_DISCOVERED, actor=SYSTEM, reason="assets_discovered"
        )

    def _sync_account(
        self, connection: MetaConnection, token: str, waba_id: str
    ) -> MetaMessagingAccount:
        accounts = MessagingAccountRepository(self.session, self.org)
        if accounts.connected_elsewhere(waba_id):
            raise OnboardingProblem(
                "ACCOUNT_CONNECTED_ELSEWHERE",
                "This WhatsApp Business Account is already connected to another organization.",
            )
        meta = self.client.get_messaging_account(token, waba_id)
        portfolio_id = None
        if meta.owner_business_info is not None:
            portfolio_id = self._upsert_portfolio(
                meta.owner_business_info.id, meta.owner_business_info.name
            ).id
            connection.business_portfolio_id = portfolio_id
        account = accounts.by_meta_id(waba_id) or accounts.add(
            MetaMessagingAccount(
                organization_id=self.org, connection_id=connection.id, meta_waba_id=waba_id
            )
        )
        account.connection_id = connection.id
        account.business_portfolio_id = portfolio_id
        account.name = meta.name
        account.currency = meta.currency
        account.timezone_id = meta.timezone_id
        account.template_namespace = meta.message_template_namespace
        account.status = AssetStatus.ACTIVE
        account.assets_synced_at = utcnow()
        account.last_sync_error = None
        self.session.flush()
        return account

    def _upsert_portfolio(self, meta_business_id: str, name: str | None) -> MetaBusinessPortfolio:
        portfolios = PortfolioRepository(self.session, self.org)
        portfolio = portfolios.by_meta_id(meta_business_id) or portfolios.add(
            MetaBusinessPortfolio(organization_id=self.org, meta_business_id=meta_business_id)
        )
        portfolio.name = name
        return portfolio

    def _record_waacs(self, accounts: list[MetaMessagingAccount], waac_ids: list[str]) -> None:
        """Store v5 ``primary_waac_ids`` as reported (unverified): spec section 7.3."""
        waacs = WhatsAppAccountRepository(self.session, self.org)
        links = AccountLinkRepository(self.session, self.org)
        for waac_id in waac_ids:
            waac = waacs.by_meta_id(waac_id) or waacs.add(
                MetaWhatsAppAccount(organization_id=self.org, meta_waac_id=waac_id)
            )
            for account in accounts:
                if not links.exists(account.id, waac.id):
                    links.add(
                        MetaAccountLink(
                            organization_id=self.org,
                            messaging_account_id=account.id,
                            whatsapp_account_id=waac.id,
                        )
                    )

    def _sync_numbers(self, token: str, account: MetaMessagingAccount) -> list[MetaPhoneNumber]:
        phones = PhoneNumberRepository(self.session, self.org)
        synced: list[MetaPhoneNumber] = []
        for info in self.client.list_phone_numbers(token, account.meta_waba_id):
            if phones.connected_elsewhere(info.id):
                raise OnboardingProblem(
                    "NUMBER_CONNECTED_ELSEWHERE",
                    f"The number {info.display_phone_number} is already connected to another "
                    "organization.",
                )
            phone = phones.by_meta_id(info.id) or phones.add(
                MetaPhoneNumber(
                    organization_id=self.org,
                    messaging_account_id=account.id,
                    meta_phone_number_id=info.id,
                    display_phone_number=info.display_phone_number,
                )
            )
            _apply_phone_info(phone, info)
            phone.messaging_account_id = account.id
            phone.status = AssetStatus.ACTIVE
            synced.append(phone)
        self.session.flush()
        return synced

    def _accounts(self, connection: MetaConnection) -> list[MetaMessagingAccount]:
        return [
            a
            for a in MessagingAccountRepository(self.session, self.org).for_connection(
                connection.id
            )
            if a.status is AssetStatus.ACTIVE
        ]

    def _subscribe_webhooks(self, connection: MetaConnection) -> None:
        token = self.vault.token_for(connection)
        for account in self._accounts(connection):
            self.client.subscribe_app(token, account.meta_waba_id)
            account.webhook_subscribed_at = utcnow()
            self._verify_subscription(token, account)
        move_to(
            self.session,
            connection,
            S.WEBHOOK_SUBSCRIBED,
            actor=SYSTEM,
            reason="webhooks_subscribed",
        )

    def _verify_subscription(self, token: str, account: MetaMessagingAccount) -> None:
        if self.client.credentials.app_id not in self.client.subscribed_app_ids(
            token, account.meta_waba_id
        ):
            account.webhook_verified_at = None
            raise OnboardingProblem(
                "WEBHOOK_NOT_SUBSCRIBED",
                "Meta did not confirm the message subscription. Check again in a few minutes.",
            )
        account.webhook_verified_at = utcnow()

    def _prepare_numbers(self, connection: MetaConnection) -> None:
        token = self.vault.token_for(connection)
        phones = PhoneNumberRepository(self.session, self.org).for_accounts(
            [a.id for a in self._accounts(connection)]
        )
        coexistence = [p for p in phones if p.is_coexistence]
        # Standard numbers must be registered for Cloud API. Coexistence numbers are already
        # registered by Meta's Coexistence flow: registering them again is wrong (spec 7.2.13).
        for phone in phones:
            if phone.is_coexistence or phone.platform_type == "CLOUD_API":
                continue
            if not phone.registration_pin_ciphertext:
                # The number's two-step verification PIN. Kept (encrypted) so a retry reuses it.
                phone.registration_pin_ciphertext = self.vault.encrypt(
                    f"{secrets.randbelow(1_000_000):06d}"
                )
                self.session.flush()
            pin = self.vault.decrypt(phone.registration_pin_ciphertext)
            self.client.register_phone_number(token, phone.meta_phone_number_id, pin)
            phone.registered_at = utcnow()
        if coexistence:
            for phone in coexistence:
                if phone.coexistence_sync_state is not SyncState.REQUESTED:
                    for sync_type in COEXISTENCE_SYNC_TYPES:
                        self.client.start_coexistence_sync(
                            token, phone.meta_phone_number_id, sync_type
                        )
                    phone.coexistence_sync_state = SyncState.REQUESTED
                    phone.coexistence_sync_deadline_at = utcnow() + COEXISTENCE_SYNC_WINDOW
            move_to(
                self.session,
                connection,
                S.SYNCING,
                actor=SYSTEM,
                reason="coexistence_sync_requested",
            )
        else:
            move_to(
                self.session, connection, S.VALIDATING, actor=SYSTEM, reason="numbers_registered"
            )

    def _after_sync_started(self, connection: MetaConnection) -> None:
        # History and contacts arrive as webhooks (Phase 4) over the next hours. Messaging can
        # start now; the number's ``coexistence_sync_state`` tracks the import separately.
        move_to(self.session, connection, S.VALIDATING, actor=SYSTEM, reason="sync_in_background")

    def _validate(self, connection: MetaConnection) -> None:
        """Final checks before ACTIVE (spec 7.2.15). Also used by refresh and health checks."""
        token = self.vault.token_for(connection)
        info = self.client.debug_token(token)
        self._check_token(info)
        connection.granted_scopes = sorted(info.scopes)
        connection.token_expires_at = info.expires_at_datetime
        connection.token_last_validated_at = utcnow()
        granted = set(info.target_ids(MANAGEMENT_SCOPE))

        for account in self._accounts(connection):
            if account.meta_waba_id not in granted:
                raise OnboardingProblem(
                    "ACCOUNT_ACCESS_REMOVED",
                    f"Access to the WhatsApp Business Account {account.name or ''} was removed in "
                    "Meta. Reconnect and share it again.",
                )
            self._sync_account(connection, token, account.meta_waba_id)
            for phone in self._sync_numbers(token, account):
                if not phone.is_coexistence and phone.platform_type != "CLOUD_API":
                    raise OnboardingProblem(
                        "NUMBER_NOT_REGISTERED",
                        f"The number {phone.display_phone_number} is not ready for the Cloud "
                        "API yet. Check it in WhatsApp Manager, then check again.",
                    )
            self._verify_subscription(token, account)
            self._sync_templates_quietly(token, account)
        move_to(self.session, connection, S.ACTIVE, actor=SYSTEM, reason="validated")

    def _sync_templates_quietly(self, token: str, account: MetaMessagingAccount) -> None:
        """Templates are useful, not essential: a template hiccup must not block ACTIVE."""
        try:
            sync_templates(self.session, self.org, self.client, token, account)
        except MetaApiError as exc:
            if exc.error_kind in {MetaErrorKind.AUTH, MetaErrorKind.PERMISSION}:
                raise
            account.last_sync_error = exc.message

    # --- maintenance --------------------------------------------------------------------------

    def cleanup_disconnected(self, connection_id: UUID, meta_waba_ids: list[str]) -> None:
        """After a disconnect: unsubscribe webhooks (best effort), then shred the token."""
        connection = ConnectionRepository(self.session, self.org).get(connection_id)
        if connection is None or connection.state is not S.DISCONNECTED:
            return
        if self.vault.has_token(connection):
            token = self.vault.token_for(connection)
            for waba_id in meta_waba_ids:
                try:
                    self.client.unsubscribe_app(token, waba_id)
                except MetaTransientError:
                    raise
                except MetaApiError as exc:  # token already revoked, asset gone: nothing to undo
                    logger.info("whatsapp.unsubscribe_skipped", **exc.diagnostic)
        self.vault.shred(connection)

    def health_check(self, connection_id: UUID) -> None:
        """Daily: is the token still accepted? If not, ask a person to reconnect."""
        connection = ConnectionRepository(self.session, self.org).get(connection_id)
        if connection is None or connection.state is not S.ACTIVE:
            return
        try:
            info = self.client.debug_token(self.vault.token_for(connection))
            self._check_token(info)
        except OnboardingProblem as problem:
            move_to(
                self.session,
                connection,
                S.ACTION_REQUIRED,
                actor=SYSTEM,
                reason="health_check_failed",
                error_code=problem.code,
                error_message=problem.message,
            )
            return
        connection.token_last_validated_at = utcnow()
        connection.granted_scopes = sorted(info.scopes)


def _apply_phone_info(phone: MetaPhoneNumber, info: PhoneNumberInfo) -> None:
    phone.display_phone_number = info.display_phone_number
    phone.verified_name = info.verified_name
    phone.meta_status = info.status
    phone.quality_rating = info.quality_rating
    phone.platform_type = info.platform_type
    phone.code_verification_status = info.code_verification_status
    phone.messaging_limit_tier = info.messaging_limit_tier
    if info.is_on_biz_app is not None:
        phone.is_coexistence = info.is_on_biz_app
    phone.max_messages_per_second = COEXISTENCE_MAX_MPS if phone.is_coexistence else None
    phone.synced_at = utcnow()


def _content_hash(content: dict[str, object]) -> str:
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def sync_templates(
    session: Session,
    organization_id: UUID,
    client: MetaGraphClient,
    token: str,
    account: MetaMessagingAccount,
) -> int:
    """Mirror a WABA's templates (all pages). Changed content gets a new snapshot; templates
    Meta no longer returns are marked removed, never deleted (old runs still reference them).
    """
    now = utcnow()
    existing = {
        t.meta_template_id: t
        for t in TemplateRepository(session, organization_id).for_account(account.id)
    }
    seen: set[str] = set()
    for info in client.list_templates(token, account.meta_waba_id):
        seen.add(info.id)
        content: dict[str, object] = {
            "name": info.name,
            "language": info.language,
            "category": info.category,
            "parameter_format": info.parameter_format,
            "components": info.components,
        }
        digest = _content_hash(content)
        template = existing.get(info.id)
        if template is None:
            template = MetaTemplate(
                organization_id=organization_id,
                messaging_account_id=account.id,
                meta_template_id=info.id,
                content_hash=digest,
                synced_at=now,
            )
            session.add(template)
        template.name = info.name
        template.language = info.language
        template.category = info.category
        template.status = info.status
        template.quality_score = (info.quality_score or {}).get("score")
        template.parameter_format = info.parameter_format
        template.components = info.components
        template.content_hash = digest
        template.synced_at = now
        template.removed_at = None
        session.flush()
        session.execute(
            insert(MetaTemplateSnapshot)
            .values(
                organization_id=organization_id,
                template_id=template.id,
                content_hash=digest,
                content=content,
                captured_at=now,
            )
            .on_conflict_do_nothing(index_elements=["template_id", "content_hash"])
        )
    for meta_id, template in existing.items():
        if meta_id not in seen and template.removed_at is None:
            template.removed_at = now
    account.templates_synced_at = now
    account.last_sync_error = None
    return len(seen)


def connections_in_states(
    session: Session, states: set[ConnectionState]
) -> list[tuple[UUID, UUID]]:
    """(organization_id, connection_id) pairs across ALL tenants, for scheduled jobs."""
    with platform_scope(session):
        rows = session.execute(
            select(MetaConnection.organization_id, MetaConnection.id).where(
                MetaConnection.state.in_(states)
            )
        ).all()
    return [(row[0], row[1]) for row in rows]


def active_messaging_accounts(session: Session) -> list[tuple[UUID, UUID]]:
    with platform_scope(session):
        rows = session.execute(
            select(MetaMessagingAccount.organization_id, MetaMessagingAccount.id)
            .join(MetaConnection, MetaConnection.id == MetaMessagingAccount.connection_id)
            .where(
                MetaMessagingAccount.status == AssetStatus.ACTIVE,
                MetaConnection.state == ConnectionState.ACTIVE,
            )
        ).all()
    return [(row[0], row[1]) for row in rows]


def sync_account_templates(
    session: Session,
    *,
    organization_id: UUID,
    messaging_account_id: UUID,
    client: MetaGraphClient,
    vault: CredentialVault,
) -> int:
    bind_tenant(session, organization_id)
    account = MessagingAccountRepository(session, organization_id).get(messaging_account_id)
    if account is None or account.status is not AssetStatus.ACTIVE:
        return 0
    connection = ConnectionRepository(session, organization_id).get(account.connection_id)
    if connection is None or not vault.has_token(connection):
        return 0
    try:
        return sync_templates(
            session, organization_id, client, vault.token_for(connection), account
        )
    except MetaTransientError:
        raise
    except MetaApiError as exc:
        account.last_sync_error = exc.message
        if exc.error_kind in {MetaErrorKind.AUTH, MetaErrorKind.PERMISSION} and (
            connection.state is ConnectionState.ACTIVE
        ):
            move_to(
                session,
                connection,
                ConnectionState.ACTION_REQUIRED,
                actor=SYSTEM,
                reason="template_sync_auth_error",
                error_code=f"META_{exc.error_kind.value.upper()}",
                error_message=exc.message,
                diagnostic=exc.diagnostic,
            )
        return 0
