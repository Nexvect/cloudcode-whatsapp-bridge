"""The webhook normalizer is a pure function: Meta's payload in, typed changes out.

The Coexistence and BSUID shapes are parsed defensively: their exact field names are not
confirmed against live Meta payloads yet (see ADR 0010).
"""

from __future__ import annotations

from app.modules.webhooks import normalizer
from app.modules.webhooks.receiver import dedup_key


def test_messages_with_contact_profile_and_reply_context() -> None:
    change = normalizer.normalize(
        "messages",
        {
            "metadata": {"phone_number_id": "300000000000001"},
            "contacts": [{"wa_id": "923001234567", "profile": {"name": "Ali"}, "user_id": "PK.1"}],
            "messages": [
                {
                    "id": "wamid.A",
                    "from": "923001234567",
                    "timestamp": "1700000000",
                    "type": "text",
                    "text": {"body": "hi"},
                    "context": {"id": "wamid.PREV"},
                }
            ],
        },
    )
    assert change.meta_phone_number_id == "300000000000001"
    [message] = change.inbound
    assert (message.wa_id, message.bsuid, message.profile_name) == ("923001234567", "PK.1", "Ali")
    assert message.content == {"body": "hi"}
    assert message.reply_to_wamid == "wamid.PREV"
    assert not message.from_history


def test_statuses_keep_callback_data_and_errors() -> None:
    change = normalizer.normalize(
        "messages",
        {
            "statuses": [
                {
                    "id": "wamid.B",
                    "status": "FAILED",
                    "timestamp": "1700000001",
                    "biz_opaque_callback_data": "our-id",
                    "errors": [{"code": 131026}],
                }
            ]
        },
    )
    [status] = change.statuses
    assert status.status == "failed"
    assert status.callback_data == "our-id"
    assert status.errors == [{"code": 131026}]


def test_malformed_items_are_skipped_not_fatal() -> None:
    change = normalizer.normalize(
        "messages", {"messages": [{"id": "x"}, "junk", {"timestamp": "bad"}], "statuses": None}
    )
    assert change.inbound == []
    assert change.statuses == []


def test_history_splits_customer_and_business_messages() -> None:
    change = normalizer.normalize(
        "history",
        {
            "history": [
                {
                    "metadata": {"progress": "100"},
                    "threads": [
                        {
                            "id": "923001234567",
                            "messages": [
                                {
                                    "id": "w1",
                                    "from": "923001234567",
                                    "timestamp": "1",
                                    "type": "text",
                                },
                                {
                                    "id": "w2",
                                    "from": "923000000000",
                                    "timestamp": "2",
                                    "type": "text",
                                },
                            ],
                        }
                    ],
                }
            ]
        },
    )
    assert change.history_progress == 100
    assert [m.wamid for m in change.inbound] == ["w1"]
    assert change.inbound[0].from_history
    assert [e.wamid for e in change.echoes] == ["w2"]
    assert change.echoes[0].from_history


def test_account_level_fields() -> None:
    template = normalizer.normalize(
        "message_template_status_update", {"message_template_id": 123, "event": "PAUSED"}
    )
    assert template.template_status == normalizer.TemplateStatusChange("123", "PAUSED")
    quality = normalizer.normalize(
        "phone_number_quality_update",
        {"display_phone_number": "+92 300 0000000", "current_limit": "TIER_1K"},
    )
    assert quality.phone_quality is not None
    assert quality.phone_quality.messaging_limit_tier == "TIER_1K"
    assert normalizer.normalize("brand_new_field", {}).supported is False


def test_dedup_key_ignores_key_order_but_not_content() -> None:
    assert dedup_key("1", "messages", {"a": 1, "b": 2}) == dedup_key(
        "1", "messages", {"b": 2, "a": 1}
    )
    assert dedup_key("1", "messages", {"a": 1}) != dedup_key("1", "messages", {"a": 2})
    assert dedup_key("1", "messages", {"a": 1}) != dedup_key("2", "messages", {"a": 1})
