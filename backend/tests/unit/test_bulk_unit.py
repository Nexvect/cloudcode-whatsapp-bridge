"""Phase 8: the bulk job definition and the eligibility rules, without a database."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.modules.bulk import eligibility
from app.modules.bulk.definition import MAX_PARAMETER_LENGTH, JobDefinition, OptInPolicy
from app.modules.bulk.eligibility import Exclusion, resolve
from app.modules.contacts import Audience, AudienceMember, OptInStatus

PHONE = str(uuid4())
TEMPLATE = str(uuid4())


def definition(**overrides: Any) -> JobDefinition:
    return JobDefinition.model_validate(
        {
            "phone_number_id": PHONE,
            "template_id": TEMPLATE,
            "variables": [{"source": "contact_name", "fallback": "there"}],
            "audience": {"all_contacts": True},
            **overrides,
        }
    )


def member(
    e164: str | None = "+923001234567",
    *,
    name: str | None = "Ayesha",
    status: OptInStatus | None = OptInStatus.OPTED_IN,
    **fields: Any,
) -> AudienceMember:
    return AudienceMember(
        contact_id=uuid4(),
        display_name=name,
        e164=e164,
        opt_in_status=status,
        suppressed=fields.pop("suppressed", False),
        has_excluded_tag=fields.pop("tagged", False),
        custom_fields=fields.pop("custom", {}),
    )


def run(
    monkeypatch: pytest.MonkeyPatch,
    members: list[AudienceMember],
    job: JobDefinition | None = None,
    *,
    unavailable: list[UUID] | None = None,
    max_recipients: int = 100,
) -> eligibility.Resolution:
    def fake_members(*_: Any, **__: Any) -> Audience:
        return Audience(members=members, unavailable_contact_ids=unavailable or [])

    monkeypatch.setattr(eligibility, "audience_members", fake_members)
    return resolve(None, uuid4(), job or definition(), max_recipients=max_recipients)  # type: ignore[arg-type]


class TestDefinition:
    def test_defaults_are_the_safe_ones(self) -> None:
        job = definition()
        assert job.schema_version == 1
        assert job.opt_in_policy is OptInPolicy.OPTED_IN_ONLY

    def test_audience_must_pick_someone(self) -> None:
        with pytest.raises(ValidationError):
            definition(audience={})

    def test_unknown_variable_source_is_refused(self) -> None:
        with pytest.raises(ValidationError):
            definition(variables=[{"source": "sql", "value": "1"}])

    def test_custom_field_keys_and_tags_are_collected(self) -> None:
        tag = str(uuid4())
        job = definition(
            variables=[{"source": "custom_field", "key": "city"}],
            audience={"tag_ids": [tag], "exclude_tag_ids": [tag]},
        )
        assert set(job.custom_field_keys()) == {"city"}
        assert UUID(tag) in job.tag_ids()


class TestEligibility:
    def test_first_matching_reason_wins_and_order_is_kept(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        members = [
            member("+923001110001"),
            member("+923001110002", tagged=True, suppressed=True),
            member(None),
            member("+923001110003", suppressed=True, status=OptInStatus.OPTED_OUT),
            member("+923001110004", status=OptInStatus.OPTED_OUT),
            member("+923001110005", status=None),
        ]
        result = run(monkeypatch, members)
        assert [c.exclusion for c in result.candidates] == [
            None,
            Exclusion.EXCLUDED_TAG,
            Exclusion.NO_PHONE,
            Exclusion.SUPPRESSED,
            Exclusion.OPTED_OUT,
            Exclusion.NOT_OPTED_IN,
        ]
        first_number = "923001110001"
        assert result.candidates[0].identity_key == first_number
        assert all(c.identity_key is None for c in result.candidates[1:])

    def test_allow_unknown_still_never_sends_to_opted_out(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        job = definition(opt_in_policy="allow_unknown")
        result = run(
            monkeypatch,
            [
                member("+923001110001", status=None),
                member("+923001110002", status=OptInStatus.OPTED_OUT),
            ],
            job,
        )
        assert [c.exclusion for c in result.candidates] == [None, Exclusion.OPTED_OUT]

    def test_the_same_number_is_sent_to_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = run(monkeypatch, [member("+923001110001"), member("+92 300 1110001")])
        assert [c.exclusion for c in result.candidates] == [None, Exclusion.DUPLICATE]
        assert result.exclusion_counts() == {"duplicate": 1}

    def test_an_unusable_number_is_left_out(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = run(monkeypatch, [member("not a number")])
        assert result.candidates[0].exclusion is Exclusion.INVALID_NUMBER

    def test_values_are_cleaned_and_checked(self, monkeypatch: pytest.MonkeyPatch) -> None:
        job = definition(variables=[{"source": "custom_field", "key": "note"}])
        result = run(
            monkeypatch,
            [
                member("+923001110001", custom={"note": "  two\nlines\tand   spaces "}),
                member("+923001110002", custom={"note": "   "}),
                member("+923001110003", custom={"note": "x" * (MAX_PARAMETER_LENGTH + 1)}),
            ],
            job,
        )
        assert result.candidates[0].body_parameters == ("two lines and spaces",)
        assert result.candidates[1].exclusion is Exclusion.MISSING_VARIABLE
        assert result.candidates[2].exclusion is Exclusion.VARIABLE_TOO_LONG

    def test_name_falls_back(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = run(monkeypatch, [member(name=None)])
        assert result.candidates[0].body_parameters == ("there",)

    def test_unavailable_contacts_are_reported(self, monkeypatch: pytest.MonkeyPatch) -> None:
        gone = uuid4()
        result = run(monkeypatch, [], unavailable=[gone])
        assert result.candidates[0].contact_id == gone
        assert result.candidates[0].exclusion is Exclusion.CONTACT_UNAVAILABLE

    def test_too_many_contacts_stops_the_run(self, monkeypatch: pytest.MonkeyPatch) -> None:
        result = run(monkeypatch, [member(f"+92300111000{n}") for n in range(3)], max_recipients=2)
        assert result.too_many
        assert result.candidates == []
