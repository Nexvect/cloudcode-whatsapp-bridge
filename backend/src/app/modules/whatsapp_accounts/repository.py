from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select

from app.db.tenancy import TenantScopedRepository, platform_scope
from app.modules.whatsapp_accounts.models import (
    AssetStatus,
    MetaAccountLink,
    MetaBusinessPortfolio,
    MetaConnection,
    MetaMessagingAccount,
    MetaOnboardingSession,
    MetaPhoneNumber,
    MetaTemplate,
    MetaWhatsAppAccount,
)


class ConnectionRepository(TenantScopedRepository[MetaConnection]):
    model = MetaConnection

    def list_all(self) -> Sequence[MetaConnection]:
        return self.session.scalars(self._select().order_by(MetaConnection.created_at)).all()


class OnboardingSessionRepository(TenantScopedRepository[MetaOnboardingSession]):
    model = MetaOnboardingSession

    def latest_completed_for(self, connection_id: UUID) -> MetaOnboardingSession | None:
        """The attempt whose Embedded Signup result the pipeline should use.

        Ordered by ``completed_at`` (set by the app when the result arrives), not by
        ``created_at``: Postgres ``now()`` is the TRANSACTION start time, so two rows created
        in one transaction would tie.
        """
        return self.session.scalars(
            self._select()
            .where(
                MetaOnboardingSession.connection_id == connection_id,
                MetaOnboardingSession.completed_at.is_not(None),
            )
            .order_by(MetaOnboardingSession.completed_at.desc())
            .limit(1)
        ).first()


class PortfolioRepository(TenantScopedRepository[MetaBusinessPortfolio]):
    model = MetaBusinessPortfolio

    def by_meta_id(self, meta_business_id: str) -> MetaBusinessPortfolio | None:
        return self.session.scalars(
            self._select().where(MetaBusinessPortfolio.meta_business_id == meta_business_id)
        ).one_or_none()


class MessagingAccountRepository(TenantScopedRepository[MetaMessagingAccount]):
    model = MetaMessagingAccount

    def by_meta_id(self, meta_waba_id: str) -> MetaMessagingAccount | None:
        """This organization's row for a WABA (active or not): reconnecting reuses it."""
        return self.session.scalars(
            self._select()
            .where(MetaMessagingAccount.meta_waba_id == meta_waba_id)
            .order_by(MetaMessagingAccount.created_at.desc())
            .limit(1)
        ).first()

    def for_connection(self, connection_id: UUID) -> Sequence[MetaMessagingAccount]:
        return self.session.scalars(
            self._select()
            .where(MetaMessagingAccount.connection_id == connection_id)
            .order_by(MetaMessagingAccount.created_at)
        ).all()

    def active(self) -> Sequence[MetaMessagingAccount]:
        return self.session.scalars(
            self._select().where(MetaMessagingAccount.status == AssetStatus.ACTIVE)
        ).all()

    def connected_elsewhere(self, meta_waba_id: str) -> bool:
        """Is this WABA actively connected to ANOTHER organization?

        RLS hides other tenants' rows, so this one narrow check runs in platform scope and
        returns only a yes/no, never the other organization's data.
        """
        with platform_scope(self.session):
            other = self.session.scalars(
                select(MetaMessagingAccount.id).where(
                    MetaMessagingAccount.meta_waba_id == meta_waba_id,
                    MetaMessagingAccount.status == AssetStatus.ACTIVE,
                    MetaMessagingAccount.organization_id != self.organization_id,
                )
            ).first()
        return other is not None


class WhatsAppAccountRepository(TenantScopedRepository[MetaWhatsAppAccount]):
    model = MetaWhatsAppAccount

    def by_meta_id(self, meta_waac_id: str) -> MetaWhatsAppAccount | None:
        return self.session.scalars(
            self._select().where(MetaWhatsAppAccount.meta_waac_id == meta_waac_id)
        ).one_or_none()


class AccountLinkRepository(TenantScopedRepository[MetaAccountLink]):
    model = MetaAccountLink

    def exists(self, messaging_account_id: UUID, whatsapp_account_id: UUID) -> bool:
        return (
            self.session.scalars(
                self._select().where(
                    MetaAccountLink.messaging_account_id == messaging_account_id,
                    MetaAccountLink.whatsapp_account_id == whatsapp_account_id,
                )
            ).first()
            is not None
        )


class PhoneNumberRepository(TenantScopedRepository[MetaPhoneNumber]):
    model = MetaPhoneNumber

    def by_meta_id(self, meta_phone_number_id: str) -> MetaPhoneNumber | None:
        return self.session.scalars(
            self._select()
            .where(MetaPhoneNumber.meta_phone_number_id == meta_phone_number_id)
            .order_by(MetaPhoneNumber.created_at.desc())
            .limit(1)
        ).first()

    def for_accounts(self, account_ids: Sequence[UUID]) -> Sequence[MetaPhoneNumber]:
        if not account_ids:
            return []
        return self.session.scalars(
            self._select()
            .where(MetaPhoneNumber.messaging_account_id.in_(account_ids))
            .order_by(MetaPhoneNumber.display_phone_number)
        ).all()

    def all_numbers(self) -> Sequence[MetaPhoneNumber]:
        return self.session.scalars(
            self._select().order_by(MetaPhoneNumber.display_phone_number)
        ).all()

    def connected_elsewhere(self, meta_phone_number_id: str) -> bool:
        with platform_scope(self.session):
            other = self.session.scalars(
                select(MetaPhoneNumber.id).where(
                    MetaPhoneNumber.meta_phone_number_id == meta_phone_number_id,
                    MetaPhoneNumber.status == AssetStatus.ACTIVE,
                    MetaPhoneNumber.organization_id != self.organization_id,
                )
            ).first()
        return other is not None


class TemplateRepository(TenantScopedRepository[MetaTemplate]):
    model = MetaTemplate

    def for_account(self, messaging_account_id: UUID) -> Sequence[MetaTemplate]:
        return self.session.scalars(
            self._select().where(MetaTemplate.messaging_account_id == messaging_account_id)
        ).all()

    def search(
        self, *, messaging_account_id: UUID | None, status: str | None, include_removed: bool
    ) -> Sequence[MetaTemplate]:
        query = self._select().order_by(MetaTemplate.name, MetaTemplate.language)
        if messaging_account_id is not None:
            query = query.where(MetaTemplate.messaging_account_id == messaging_account_id)
        if status is not None:
            query = query.where(MetaTemplate.status == status)
        if not include_removed:
            query = query.where(MetaTemplate.removed_at.is_(None))
        return self.session.scalars(query).all()
