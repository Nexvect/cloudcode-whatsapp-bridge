"""Phase 5 end to end: contacts, tags, custom fields, duplicates and merging, CSV import and
export. The tests play the bulk worker (``ImportRunner``, ``ExportRunner``, the sweeper) on the
same database transaction the API uses, with an in-memory object store.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.time import utcnow
from app.db.tenancy import bind_tenant
from app.infrastructure.audit import AuditEvent
from app.infrastructure.outbox import OutboxEvent
from app.infrastructure.storage import InMemoryObjectStorage
from app.modules.contacts import CONTACTS_MERGED, EXPORT_REQUESTED, IMPORT_QUEUED
from app.modules.contacts.exports import ExportRunner, sweep_exports
from app.modules.contacts.imports import ImportRunner, RunOutcome, sweep_imports
from app.modules.contacts.models import ExportJob, ImportJob, ImportState
from app.modules.contacts.routes import get_storage
from app.modules.contacts.tasks import BULK_QUEUE, RUN_EXPORT_REQUESTED, RUN_IMPORT_QUEUED
from app.modules.identity.models import OrganizationRole
from app.modules.messaging.models import Conversation
from app.modules.messaging.service import move_contact_conversations
from app.modules.messaging.tasks import MOVE_MERGED_CONTACT
from app.workers.event_routes import EVENT_ROUTES
from app.workers.queues import QueueName
from tests.integration.test_messaging import CUSTOMER, Env
from tests.support import Factory, org_url

pytestmark = pytest.mark.integration

NEW_TABLES = (
    "contact_phone_numbers",
    "tags",
    "contact_tags",
    "custom_field_definitions",
    "contact_custom_field_values",
    "contact_merge_events",
    "import_jobs",
    "import_row_errors",
    "export_jobs",
)


@pytest.fixture
def storage(app: FastAPI) -> Iterator[InMemoryObjectStorage]:
    store = InMemoryObjectStorage()
    app.dependency_overrides[get_storage] = lambda: store
    yield store
    app.dependency_overrides.pop(get_storage, None)


@dataclass
class Crm:
    """One organization with a manager and an agent, and helpers for the contacts API."""

    client: TestClient
    db: Session
    settings: Settings
    storage: InMemoryObjectStorage
    organization_id: UUID
    manager: dict[str, str]
    agent: dict[str, str]

    def url(self, path: str) -> str:
        return org_url(self.organization_id, path)

    def get(
        self, path: str, *, headers: dict[str, str] | None = None, **params: Any
    ) -> httpx.Response:
        return self.client.get(self.url(path), headers=headers or self.manager, params=params)

    def post(
        self, path: str, body: Any = None, *, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        return self.client.post(self.url(path), json=body, headers=headers or self.manager)

    def contact(
        self, name: str, *numbers: str, email: str | None = None, **extra: Any
    ) -> dict[str, Any]:
        body = {
            "display_name": name,
            "email": email,
            "phones": [{"number": n} for n in numbers],
            **extra,
        }
        response = self.post("/contacts", body)
        assert response.status_code == 201, response.text
        return dict(response.json())

    def tag(self, name: str) -> str:
        response = self.post("/contact-tags", {"name": name})
        assert response.status_code == 201, response.text
        return str(response.json()["id"])

    def field(self, key: str, field_type: str = "text") -> str:
        response = self.post(
            "/contact-fields", {"key": key, "label": key.title(), "field_type": field_type}
        )
        assert response.status_code == 201, response.text
        return str(response.json()["id"])

    def upload(self, content: str, *, allow_duplicate: bool = False) -> httpx.Response:
        return self.client.post(
            self.url("/contact-imports"),
            content=content.encode("utf-8"),
            params={"filename": "people.csv", "allow_duplicate": allow_duplicate},
            headers={**self.manager, "Content-Type": "text/csv"},
        )

    def run_import(self, import_id: str, *, chunk: int = 500) -> RunOutcome:
        settings = self.settings.model_copy(update={"contacts_import_chunk_rows": chunk})
        result = ImportRunner(self.db, settings, self.storage).run(
            self.organization_id, UUID(import_id)
        )
        if result.delete_key:
            self.storage.delete(result.delete_key)
        return result.outcome

    def run_export(self, export_id: str) -> None:
        ExportRunner(self.db, self.settings, self.storage).run(
            self.organization_id, UUID(export_id)
        )
        bind_tenant(self.db, self.organization_id)

    def audit_actions(self) -> list[str]:
        return list(
            self.db.scalars(
                select(AuditEvent.action)
                .where(AuditEvent.organization_id == self.organization_id)
                .order_by(AuditEvent.id)
            )
        )

    def outbox(self, event_type: str) -> list[OutboxEvent]:
        return list(
            self.db.scalars(select(OutboxEvent).where(OutboxEvent.event_type == event_type))
        )


@pytest.fixture
def crm(
    client: TestClient,
    factory: Factory,
    db_session: Session,
    settings: Settings,
    storage: InMemoryObjectStorage,
) -> Crm:
    organization = factory.organization()
    manager = factory.login(factory.member(organization, OrganizationRole.MANAGER))
    agent = factory.login(factory.member(organization, OrganizationRole.AGENT))
    return Crm(client, db_session, settings, storage, organization.id, manager, agent)


# --- contacts, phones, tags, fields --------------------------------------------------------------


class TestContacts:
    def test_create_read_and_edit(self, crm: Crm) -> None:
        vip = crm.tag("VIP")
        crm.field("city")
        created = crm.contact(
            "Ali Khan",
            "+92 300 1234567",
            email="Ali@Example.com",
            tag_ids=[vip],
            custom_fields={"city": "Lahore"},
        )
        assert created["email"] == "ali@example.com"
        assert created["primary_phone"] == "+923001234567"
        assert [tag["name"] for tag in created["tags"]] == ["VIP"]
        assert created["custom_fields"] == {"city": "Lahore"}

        contact_id = created["id"]
        added = crm.post(
            f"/contacts/{contact_id}/phones", {"number": "0321 7654321", "default_country": "PK"}
        )
        assert added.status_code == 201, added.text
        phones = added.json()["phones"]
        assert [p["e164"] for p in phones] == ["+923001234567", "+923217654321"]
        assert [p["is_primary"] for p in phones] == [True, False]

        renamed = crm.client.patch(
            crm.url(f"/contacts/{contact_id}"), json={"display_name": "Ali K."}, headers=crm.manager
        )
        assert renamed.status_code == 200
        assert renamed.json()["display_name"] == "Ali K."
        assert {"contacts.created", "contacts.phone_added", "contacts.updated"} <= set(
            crm.audit_actions()
        )

    def test_a_number_belongs_to_one_contact(self, crm: Crm) -> None:
        first = crm.contact("Ali", "+923001234567")
        response = crm.post(
            "/contacts", {"display_name": "Copy", "phones": [{"number": "00923001234567"}]}
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "PHONE_IN_USE"
        assert response.json()["error"]["details"]["contact_id"] == first["id"]

    def test_bad_numbers_are_refused(self, crm: Crm) -> None:
        response = crm.post(
            "/contacts", {"display_name": "X", "phones": [{"number": "0300 1234567"}]}
        )
        assert response.status_code == 422
        assert response.json()["error"]["details"]["reason"] == "PHONE_NEEDS_COUNTRY"

    def test_search_and_filters(self, crm: Crm) -> None:
        vip = crm.tag("vip")
        crm.contact("Ali Khan", "+923001234567", email="ali@shop.pk", tag_ids=[vip])
        crm.contact("Sara Malik", "+923331112222")
        crm.contact("Zed 100%_off", "+923449998888")

        def names(**params: Any) -> list[str]:
            response = crm.get("/contacts", **params)
            assert response.status_code == 200, response.text
            return sorted(item["display_name"] for item in response.json()["items"])

        assert names(q="khan") == ["Ali Khan"]
        assert names(q="shop.pk") == ["Ali Khan"]
        assert names(q="0333 111") == ["Sara Malik"]
        assert names(q="%") == ["Zed 100%_off"]  # LIKE wildcards are matched literally
        assert names(tag_id=vip) == ["Ali Khan"]
        assert len(names()) == 3

    def test_keyset_pages(self, crm: Crm) -> None:
        for index in range(5):
            crm.contact(f"Person {index}", f"+92300000000{index}")
        first = crm.get("/contacts", limit=3).json()
        second = crm.get("/contacts", limit=3, after=first["next_cursor"]).json()
        assert len(first["items"]) == 3
        assert len(second["items"]) == 2
        assert second["next_cursor"] is None

    def test_custom_field_values_are_checked(self, crm: Crm) -> None:
        crm.field("orders", "number")
        contact = crm.contact("Ali", "+923001234567")
        bad = crm.client.put(
            crm.url(f"/contacts/{contact['id']}/custom-fields"),
            json={"values": {"orders": "many"}},
            headers=crm.manager,
        )
        assert bad.status_code == 422
        good = crm.client.put(
            crm.url(f"/contacts/{contact['id']}/custom-fields"),
            json={"values": {"orders": "12"}},
            headers=crm.manager,
        )
        assert good.json()["custom_fields"] == {"orders": "12"}

    def test_tag_names_are_unique_ignoring_case(self, crm: Crm) -> None:
        crm.tag("Lead")
        response = crm.post("/contact-tags", {"name": "lead"})
        assert response.status_code == 409


class TestAccess:
    def test_agents_read_but_do_not_change(self, crm: Crm) -> None:
        crm.contact("Ali", "+923001234567")
        assert crm.get("/contacts", headers=crm.agent).status_code == 200
        assert crm.post("/contacts", {"display_name": "X"}, headers=crm.agent).status_code == 403
        assert crm.post("/contact-exports", {}, headers=crm.agent).status_code == 403
        assert crm.get("/contact-imports", headers=crm.agent).status_code == 403

    def test_other_organizations_see_nothing(self, crm: Crm, factory: Factory) -> None:
        contact = crm.contact("Ali", "+923001234567")
        tag = crm.tag("VIP")
        upload = crm.upload("phone\n+923001112222\n").json()
        export = crm.post("/contact-exports", {}).json()

        other, other_headers = factory.org_with_admin()
        for path in (
            f"/contacts/{contact['id']}",
            f"/contact-imports/{upload['id']}",
            f"/contact-exports/{export['id']}",
        ):
            response = crm.client.get(org_url(other.id, path), headers=other_headers)
            assert response.status_code == 404, path
        listed = crm.client.get(org_url(other.id, "/contacts"), headers=other_headers)
        assert listed.json()["items"] == []
        # Their own number is free in their organization.
        theirs = crm.client.post(
            org_url(other.id, "/contacts"),
            json={
                "display_name": "Theirs",
                "phones": [{"number": "+923001234567"}],
                "tag_ids": [tag],
            },
            headers=other_headers,
        )
        assert theirs.status_code == 404  # someone else's tag does not exist here
        # And our API refuses their organization outright.
        assert (
            crm.client.get(org_url(other.id, "/contacts"), headers=crm.manager).status_code == 404
        )

    def test_rls_hides_other_tenants_rows(self, crm: Crm, factory: Factory) -> None:
        contact = crm.contact("Ali", "+923001234567", tag_ids=[crm.tag("VIP")])
        crm.upload("phone\n+923001112222\n")
        crm.post("/contact-exports", {})
        crm.field("city")
        other = crm.contact("Ali 2", email=None)
        crm.post(f"/contacts/{contact['id']}/merge", {"merge_contact_id": other["id"]})
        bind_tenant(crm.db, factory.organization().id)
        for table in NEW_TABLES:
            assert crm.db.scalar(text(f"SELECT count(*) FROM {table}")) == 0, table  # noqa: S608
        bind_tenant(crm.db, crm.organization_id)
        for table in NEW_TABLES:
            if table not in ("import_row_errors", "contact_custom_field_values"):
                assert crm.db.scalar(text(f"SELECT count(*) FROM {table}")), table  # noqa: S608


# --- duplicates and merging ----------------------------------------------------------------------


class TestMerge:
    def test_duplicates_by_email_and_merge(self, crm: Crm) -> None:
        crm.field("city")
        crm.field("tier")
        vip, lead = crm.tag("VIP"), crm.tag("Lead")
        kept = crm.contact(
            "Ali",
            "+923001234567",
            email="ali@x.pk",
            tag_ids=[vip],
            custom_fields={"city": "Lahore"},
        )
        loser = crm.contact(
            "Ali Khan",
            "+923217654321",
            email="ALI@x.pk",
            tag_ids=[vip, lead],
            custom_fields={"city": "Karachi", "tier": "gold"},
        )

        groups = crm.get("/contact-duplicates").json()
        assert len(groups) == 1
        assert groups[0]["reason"] == "email"
        assert {c["id"] for c in groups[0]["contacts"]} == {kept["id"], loser["id"]}

        response = crm.post(f"/contacts/{kept['id']}/merge", {"merge_contact_id": loser["id"]})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["moved_phones"] == 1
        assert result["added_tags"] == 1
        assert result["filled_custom_fields"] == 1
        merged_into = result["contact"]
        assert [p["e164"] for p in merged_into["phones"]] == ["+923001234567", "+923217654321"]
        assert merged_into["phones"][0]["is_primary"] is True
        assert merged_into["custom_fields"] == {"city": "Lahore", "tier": "gold"}  # kept values win
        assert sorted(t["name"] for t in merged_into["tags"]) == ["Lead", "VIP"]

        old = crm.get(f"/contacts/{loser['id']}").json()
        assert old["status"] == "merged"
        assert old["merged_into_id"] == kept["id"]
        assert old["phones"] == []
        assert crm.get("/contact-duplicates").json() == []
        assert "contacts.merged" in crm.audit_actions()
        (event,) = crm.outbox(CONTACTS_MERGED)
        assert event.payload == {"kept_contact_id": kept["id"], "merged_contact_id": loser["id"]}

        again = crm.post(f"/contacts/{kept['id']}/merge", {"merge_contact_id": loser["id"]})
        assert again.status_code == 422
        edit = crm.client.patch(
            crm.url(f"/contacts/{loser['id']}"), json={"display_name": "x"}, headers=crm.manager
        )
        assert edit.status_code == 409
        assert edit.json()["error"]["code"] == "CONTACT_MERGED"

    def test_cannot_merge_into_itself(self, crm: Crm) -> None:
        contact = crm.contact("Ali", "+923001234567")
        response = crm.post(f"/contacts/{contact['id']}/merge", {"merge_contact_id": contact["id"]})
        assert response.status_code == 422


# --- CSV import -----------------------------------------------------------------------------------

PEOPLE = (
    "Name,Mobile,E-mail,Tags,City,Opt in\n"
    "Ali Khan,+92 300 1234567,ali@x.pk,VIP;Lead,Lahore,yes\n"
    "Sara,0333 1112222,,lead,,\n"
    "\n"
    "Bad Number,12,,,,\n"
    '=HYPERLINK("http://evil"),+92 321 7654321,not-an-email,,,\n'
    "Existing,+92 345 0000000,,,Quetta,\n"
)


class TestImport:
    def _upload(self, crm: Crm, content: str = PEOPLE) -> dict[str, Any]:
        response = crm.upload(content)
        assert response.status_code == 201, response.text
        return dict(response.json())

    def _mapping(self, crm: Crm, uploaded: dict[str, Any], **options: Any) -> dict[str, Any]:
        return {
            "columns": uploaded["suggested_mapping"],
            "options": {"default_country": "PK", **options},
        }

    def test_upload_preview_start_and_run(self, crm: Crm) -> None:
        crm.field("city")
        existing = crm.contact("Old name", "+923450000000")
        uploaded = self._upload(crm)
        assert uploaded["state"] == "uploaded"
        assert uploaded["total_rows"] == 6
        assert uploaded["suggested_mapping"] == {
            "Name": "display_name",
            "Mobile": "phone",
            "E-mail": "email",
            "Tags": "tags",
            "City": "custom:city",
            "Opt in": "opt_in_status",
        }
        mapping = self._mapping(crm, uploaded)

        preview = crm.post(f"/contact-imports/{uploaded['id']}/preview", mapping)
        assert preview.status_code == 200, preview.text
        rows = preview.json()["rows"]
        assert [(r["row_number"], r["outcome"], r["error_code"]) for r in rows] == [
            (1, "created", None),
            (2, "created", None),
            (3, "skipped", "ROW_EMPTY"),
            (4, "failed", "PHONE_INVALID"),
            (5, "failed", "EMAIL_INVALID"),
            (6, "updated", None),
        ]
        assert rows[5]["contact_id"] == existing["id"]
        assert (
            crm.get("/contacts").json()["items"][0]["id"] == existing["id"]
        )  # preview wrote nothing

        started = crm.post(f"/contact-imports/{uploaded['id']}/start", mapping)
        assert started.status_code == 200, started.text
        assert started.json()["state"] == "queued"
        assert len(crm.outbox(IMPORT_QUEUED)) == 1

        assert crm.run_import(uploaded["id"], chunk=2) is RunOutcome.COMPLETED
        job = crm.get(f"/contact-imports/{uploaded['id']}").json()
        assert job["state"] == "completed"
        assert (job["processed_rows"], job["created_count"], job["updated_count"]) == (6, 2, 1)
        assert (job["skipped_count"], job["failed_count"]) == (1, 2)

        errors = crm.get(f"/contact-imports/{uploaded['id']}/errors").json()["items"]
        assert [(e["row_number"], e["error_code"], e["column"]) for e in errors] == [
            (3, "ROW_EMPTY", None),
            (4, "PHONE_INVALID", "Mobile"),
            (5, "EMAIL_INVALID", "E-mail"),
        ]
        assert errors[1]["value_excerpt"] == "12"

        ali = crm.get("/contacts", q="Ali Khan").json()["items"][0]
        detail = crm.get(f"/contacts/{ali['id']}").json()
        assert detail["source"] == "csv_import"
        assert detail["phones"][0]["opt_in_status"] == "opted_in"
        assert detail["custom_fields"] == {"city": "Lahore"}
        assert sorted(t["name"] for t in detail["tags"]) == ["Lead", "VIP"]
        sara = crm.get("/contacts", q="Sara").json()["items"][0]
        assert [t["name"] for t in sara["tags"]] == ["Lead"]  # matched "lead" to the new "Lead"
        updated = crm.get(f"/contacts/{existing['id']}").json()
        assert updated["display_name"] == "Existing"
        assert updated["custom_fields"] == {"city": "Quetta"}
        assert not crm.storage.objects  # the uploaded file is deleted once the import is done
        assert {
            "contacts.import_uploaded",
            "contacts.import_started",
            "contacts.import_finished",
        } <= set(crm.audit_actions())

    def test_running_twice_imports_once(self, crm: Crm) -> None:
        uploaded = self._upload(crm)
        crm.post(f"/contact-imports/{uploaded['id']}/start", self._mapping(crm, uploaded))
        crm.run_import(uploaded["id"])
        assert crm.run_import(uploaded["id"]) is RunOutcome.SKIPPED
        assert len(crm.get("/contacts").json()["items"]) == 3

    def test_resumes_after_the_last_saved_chunk(self, crm: Crm) -> None:
        uploaded = self._upload(crm, "phone\n+923000000001\n+923000000002\n+923000000003\n")
        crm.post(f"/contact-imports/{uploaded['id']}/start", {"columns": {"phone": "phone"}})
        # A worker died after saving the first row's chunk (its contact exists, progress says 1).
        crm.contact("First", "+923000000001")
        crm.db.execute(
            update(ImportJob)
            .where(ImportJob.id == UUID(uploaded["id"]))
            .values(state=ImportState.RUNNING, processed_rows=1, created_count=1)
        )
        assert crm.run_import(uploaded["id"]) is RunOutcome.COMPLETED
        job = crm.get(f"/contact-imports/{uploaded['id']}").json()
        assert (job["processed_rows"], job["created_count"], job["skipped_count"]) == (3, 3, 0)

    def test_update_existing_off_skips_known_numbers(self, crm: Crm) -> None:
        crm.contact("Kept", "+923001234567")
        uploaded = self._upload(crm, "name,phone\nChanged,+923001234567\n")
        crm.post(
            f"/contact-imports/{uploaded['id']}/start",
            {
                "columns": {"name": "display_name", "phone": "phone"},
                "options": {"update_existing": False},
            },
        )
        crm.run_import(uploaded["id"])
        job = crm.get(f"/contact-imports/{uploaded['id']}").json()
        assert (job["skipped_count"], job["updated_count"]) == (1, 0)
        assert crm.get("/contacts").json()["items"][0]["display_name"] == "Kept"

    def test_the_same_file_twice_is_refused(self, crm: Crm) -> None:
        first = self._upload(crm)
        again = crm.upload(PEOPLE)
        assert again.status_code == 409
        assert again.json()["error"]["code"] == "IMPORT_DUPLICATE_FILE"
        assert again.json()["error"]["details"]["import_id"] == first["id"]
        assert crm.upload(PEOPLE, allow_duplicate=True).status_code == 201

    @pytest.mark.parametrize(
        ("content", "reason"),
        [
            ("", "CSV_EMPTY"),
            ("name,phone\n", "CSV_NO_ROWS"),
            ("a,b\n1,2,3\n", "CSV_ROW_TOO_MANY_CELLS"),
        ],
    )
    def test_bad_files_are_refused(self, crm: Crm, content: str, reason: str) -> None:
        response = crm.upload(content)
        assert response.status_code == 422
        assert response.json()["error"]["details"]["reason"] == reason
        assert not crm.storage.objects

    def test_mapping_needs_a_phone_column(self, crm: Crm) -> None:
        uploaded = self._upload(crm)
        response = crm.post(
            f"/contact-imports/{uploaded['id']}/start", {"columns": {"Name": "display_name"}}
        )
        assert response.status_code == 422
        assert response.json()["error"]["details"]["reason"] == "no_phone_column"
        unknown = crm.post(
            f"/contact-imports/{uploaded['id']}/start", {"columns": {"Nope": "phone"}}
        )
        assert unknown.json()["error"]["details"]["reason"] == "unknown_column"

    def test_cancel(self, crm: Crm) -> None:
        uploaded = self._upload(crm)
        crm.post(f"/contact-imports/{uploaded['id']}/start", self._mapping(crm, uploaded))
        cancelled = crm.post(f"/contact-imports/{uploaded['id']}/cancel")
        assert cancelled.json()["state"] == "cancelled"
        assert crm.run_import(uploaded["id"]) is RunOutcome.SKIPPED
        assert crm.get("/contacts").json()["items"] == []
        assert crm.post(f"/contact-imports/{uploaded['id']}/cancel").status_code == 409

    def test_sweeper_drops_abandoned_uploads_and_restarts_stale_jobs(self, crm: Crm) -> None:
        abandoned = self._upload(crm)
        stale = self._upload(crm, "phone\n+923000000001\n")
        crm.post(f"/contact-imports/{stale['id']}/start", {"columns": {"phone": "phone"}})
        long_ago = utcnow() - timedelta(days=2)
        crm.db.execute(update(ImportJob).values(created_at=long_ago, updated_at=long_ago))
        result = sweep_imports(crm.db, crm.settings)
        bind_tenant(crm.db, crm.organization_id)
        assert result.redispatch == [(crm.organization_id, UUID(stale["id"]))]
        assert len(result.to_delete) == 1
        assert crm.get(f"/contact-imports/{abandoned['id']}").json()["state"] == "cancelled"


# --- CSV export -----------------------------------------------------------------------------------


class TestExport:
    def test_export_is_safe_to_open_and_audited(self, crm: Crm) -> None:
        crm.field("city")
        vip = crm.tag("VIP")
        crm.contact(
            "=cmd|' /C calc'!A0",
            "+923001234567",
            "+923217654321",
            tag_ids=[vip],
            custom_fields={"city": "@home"},
        )
        crm.contact("Untagged", "+923331112222")
        requested = crm.post("/contact-exports", {"filters": {"tag_id": vip}})
        assert requested.status_code == 202, requested.text
        export_id = requested.json()["id"]
        assert len(crm.outbox(EXPORT_REQUESTED)) == 1
        not_ready = crm.get(f"/contact-exports/{export_id}/download-url")
        assert not_ready.status_code == 409
        crm.contact("Too late", "+923449998888", tag_ids=[vip])  # after the snapshot

        # The test runs in one transaction, so now() never moves: date this one after the snapshot.
        crm.db.execute(
            text(
                "UPDATE contacts SET created_at = now() + interval '1 hour' "
                "WHERE display_name = 'Too late'"
            )
        )
        crm.run_export(export_id)
        job = crm.get(f"/contact-exports/{export_id}").json()
        assert job["state"] == "completed"
        assert job["row_count"] == 1

        link = crm.get(f"/contact-exports/{export_id}/download-url")
        assert link.status_code == 200, link.text
        assert link.headers["cache-control"] == "no-store"
        assert "contacts.export_downloaded" in crm.audit_actions()

        (stored,) = crm.storage.objects.values()
        rows = list(csv.reader(io.StringIO(stored.data.decode("utf-8-sig"))))
        assert rows[0][:5] == ["id", "display_name", "email", "status", "phone"]
        assert rows[0][-1] == "city"
        assert rows[1][1] == "'=cmd|' /C calc'!A0"
        assert rows[1][4] == "'+923001234567"
        assert rows[1][5] == "'+923217654321"
        assert rows[1][7] == "VIP"
        assert rows[1][-1] == "'@home"

    def test_expired_exports_are_removed(self, crm: Crm) -> None:
        crm.contact("Ali", "+923001234567")
        export_id = crm.post("/contact-exports", {}).json()["id"]
        crm.run_export(export_id)
        crm.db.execute(update(ExportJob).values(expires_at=utcnow() - timedelta(minutes=1)))
        result = sweep_exports(crm.db, crm.settings)
        bind_tenant(crm.db, crm.organization_id)
        assert len(result.to_delete) == 1
        assert crm.get(f"/contact-exports/{export_id}").json()["state"] == "expired"
        assert crm.get(f"/contact-exports/{export_id}/download-url").status_code == 409


# --- wiring ---------------------------------------------------------------------------------------


def test_bulk_queue_and_event_routes() -> None:
    assert QueueName.BULK.value == BULK_QUEUE
    assert EVENT_ROUTES[IMPORT_QUEUED][0].task_name == RUN_IMPORT_QUEUED
    assert EVENT_ROUTES[EXPORT_REQUESTED][0].task_name == RUN_EXPORT_REQUESTED
    assert EVENT_ROUTES[CONTACTS_MERGED][0].task_name == MOVE_MERGED_CONTACT
    assert all(route.queue is QueueName.BULK for route in EVENT_ROUTES[IMPORT_QUEUED])


# --- WhatsApp customers and merging -----------------------------------------------------------


class TestWithWhatsApp:
    def test_a_customer_writing_from_a_known_number_joins_that_contact(self, env: Env) -> None:
        created = env.client.post(
            org_url(env.organization_id, "/contacts"),
            json={"display_name": "Imported Ali", "phones": [{"number": "+" + CUSTOMER}]},
            headers=env.headers,
        ).json()
        assert env.customer_says("hi", wamid="wamid.known-1").status_code == 200
        env.process_webhooks()
        conversation = env.db.scalars(select(Conversation)).one()
        assert str(conversation.contact_id) == created["id"]
        contact = env.client.get(
            org_url(env.organization_id, f"/contacts/{created['id']}"), headers=env.headers
        ).json()
        assert [identity["identifier_value"] for identity in contact["identities"]] == [CUSTOMER]

    def test_merging_moves_the_conversations(self, env: Env) -> None:
        url = org_url(env.organization_id, "/contacts")
        typed_in = env.client.post(
            url,
            json={"display_name": "Ali", "phones": [{"number": "+" + CUSTOMER}]},
            headers=env.headers,
        ).json()
        # First message without a phone number (username only): a new contact. Then one with
        # both: the phone number joins that contact, so two contacts now share it.
        env.customer_says("hi", wamid="wamid.bsuid-1", wa_id=None, bsuid="PK.ali")
        env.customer_says("me again", wamid="wamid.bsuid-2", wa_id=CUSTOMER, bsuid="PK.ali")
        env.process_webhooks()
        conversations = list(env.db.scalars(select(Conversation)))
        assert len({c.contact_id for c in conversations}) == 1  # one per identity, same contact
        from_whatsapp = str(conversations[0].contact_id)
        assert from_whatsapp != typed_in["id"]

        groups = env.client.get(
            org_url(env.organization_id, "/contact-duplicates"), headers=env.headers
        ).json()
        assert [(g["reason"], g["value"]) for g in groups] == [("phone", "+" + CUSTOMER)]

        merged = env.client.post(
            f"{url}/{typed_in['id']}/merge",
            json={"merge_contact_id": from_whatsapp},
            headers=env.headers,
        )
        assert merged.status_code == 200, merged.text
        assert merged.json()["moved_identities"] == 2
        # The messaging worker handles the outbox event.
        (event,) = env.db.scalars(
            select(OutboxEvent).where(OutboxEvent.event_type == CONTACTS_MERGED)
        )
        moved = move_contact_conversations(
            env.db,
            env.organization_id,
            from_contact_id=UUID(str(event.payload["merged_contact_id"])),
            to_contact_id=UUID(str(event.payload["kept_contact_id"])),
        )
        assert moved == len(conversations)
        # Later messages land on the kept contact too (the identities moved with the merge).
        env.customer_says("still me", wamid="wamid.bsuid-3", wa_id=CUSTOMER)
        env.process_webhooks()
        owners = set(env.db.scalars(select(Conversation.contact_id)))
        assert owners == {UUID(typed_in["id"])}
