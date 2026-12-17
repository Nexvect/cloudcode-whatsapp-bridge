"""Operator commands. Run inside the backend environment / container:

    python -m app.cli create-platform-admin --email ops@example.com --name "Ops Admin"
    python -m app.cli simulate-inbound --phone-number-id 3... --waba-id 2... --text "Hi"

The password is read from the terminal (hidden) or from the ``ADMIN_PASSWORD`` environment
variable for automation. It is never accepted as a command-line argument, because arguments
are visible to other users in the process list and are saved in shell history.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import time
import uuid

import httpx2 as httpx

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import unit_of_work
from app.infrastructure.storage import S3ObjectStorage, build_object_storage
from app.modules.identity.bootstrap import create_platform_admin
from app.modules.webhooks.receiver import SIGNATURE_HEADER, app_secret, sign


def _read_password() -> str:
    from_env = os.environ.get("ADMIN_PASSWORD")
    if from_env:
        return from_env
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    return first


def _simulate_inbound(args: argparse.Namespace) -> None:
    """Local/test only: sign and POST a fake customer message to the local webhook endpoint,
    exactly as Meta would. The number must be connected (e.g. through the fake Meta)."""
    settings = get_settings()
    secret = app_secret(settings)
    if not settings.is_developer_environment or secret is None:
        sys.exit("simulate-inbound runs only in local/test with an App Secret or fake Meta.")
    body = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": args.waba_id,
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {"phone_number_id": args.phone_number_id},
                                "contacts": [
                                    {"wa_id": args.sender, "profile": {"name": args.name}}
                                ],
                                "messages": [
                                    {
                                        "id": f"wamid.SIM{uuid.uuid4().hex}",
                                        "from": args.sender,
                                        "timestamp": str(int(time.time())),
                                        "type": "text",
                                        "text": {"body": args.text},
                                    }
                                ],
                            },
                        }
                    ],
                }
            ],
        }
    ).encode()
    response = httpx.post(
        f"{args.api_url.rstrip('/')}/api/v1/webhooks/meta",
        content=body,
        headers={SIGNATURE_HEADER: sign(body, secret), "Content-Type": "application/json"},
        timeout=10,
    )
    sys.stdout.write(f"{response.status_code} {response.text}\n")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-platform-admin", help="Create a platform super admin")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True)
    inbound = commands.add_parser(
        "simulate-inbound", help="Local only: send a signed fake customer message webhook"
    )
    inbound.add_argument("--phone-number-id", required=True, help="Meta phone number ID")
    inbound.add_argument("--waba-id", required=True, help="Meta WhatsApp Business Account ID")
    inbound.add_argument("--from", dest="sender", default="923001234567")
    inbound.add_argument("--name", default="Test Customer")
    inbound.add_argument("--text", default="Hello!")
    inbound.add_argument("--api-url", default="http://localhost:8000")
    commands.add_parser(
        "ensure-storage-bucket", help="Create the file storage bucket if missing (local MinIO)"
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(level=settings.log_level, json_output=settings.log_json)
    if args.command == "create-platform-admin":
        password = _read_password()
        with unit_of_work() as session:
            user_id = create_platform_admin(
                session, email=args.email, full_name=args.name, password=password
            )
        sys.stdout.write(f"Platform super admin ready: {args.email} ({user_id})\n")
    elif args.command == "simulate-inbound":
        _simulate_inbound(args)
    elif args.command == "ensure-storage-bucket":
        storage = build_object_storage(settings)
        if not isinstance(storage, S3ObjectStorage):
            sys.stdout.write("Storage is in memory: no bucket to create.\n")
            return
        created = storage.ensure_bucket()
        state = "created" if created else "already exists"
        sys.stdout.write(f"Bucket {storage.bucket}: {state}\n")


if __name__ == "__main__":
    main()
