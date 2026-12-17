from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.modules.whatsapp_accounts.models import ConnectionState as S
from app.modules.whatsapp_accounts.schemas import EmbeddedSignupSessionInfo
from app.modules.whatsapp_accounts.state_machine import (
    NEXT_ACTIONS,
    TRANSITIONS,
    WORKING_STATES,
    IllegalStateTransitionError,
    check_transition,
)


class TestStateMachine:
    @pytest.mark.parametrize(
        ("current", "target"),
        [
            (S.CREATED, S.ACTIVE),  # skipping token + webhook checks is a bug
            (S.CODE_RECEIVED, S.ASSETS_DISCOVERED),
            (S.DISCONNECTED, S.ACTIVE),
            (S.FAILED, S.ACTIVE),
        ],
    )
    def test_illegal_jumps_are_refused(self, current: S, target: S) -> None:
        with pytest.raises(IllegalStateTransitionError):
            check_transition(current, target)

    def test_every_state_is_covered(self) -> None:
        assert set(TRANSITIONS) == set(S)
        assert set(NEXT_ACTIONS) == set(S)

    def test_every_working_state_can_fail_and_be_disconnected(self) -> None:
        for state in WORKING_STATES:
            assert {S.FAILED, S.DISCONNECTED} <= TRANSITIONS[state]

    def test_every_state_can_reach_active(self) -> None:
        for start in set(S) - {S.CREATED}:
            seen, frontier = {start}, [start]
            while frontier:
                for nxt in TRANSITIONS[frontier.pop()] - seen:
                    seen.add(nxt)
                    frontier.append(nxt)
            assert S.ACTIVE in seen, start


class TestSessionInfo:
    def test_v5_fields_and_legacy_waba_id(self) -> None:
        info = EmbeddedSignupSessionInfo.model_validate(
            {
                "business_id": 123,
                "messaging_account_ids": ["111"],
                "waba_id": "222",
                "primary_waac_ids": [],
                "is_on_biz_app": True,
                "some_future_field": "ignored",
            }
        )
        assert info.business_id == "123"
        assert info.messaging_account_ids == ["111", "222"]
        assert info.is_on_biz_app

    def test_ids_must_be_digits(self) -> None:
        with pytest.raises(ValidationError):
            EmbeddedSignupSessionInfo.model_validate({"messaging_account_ids": ["../me"]})
