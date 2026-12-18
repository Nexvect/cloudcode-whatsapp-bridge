"""Operator commands. Run inside the backend environment / container:

    python -m app.cli create-platform-admin --email ops@example.com --name "Ops Admin"
    python -m app.cli simulate-inbound --phone-number-id 3... --waba-id 2... --text "Hi"
    python -m app.cli load-webhooks --phone-number-id 3... --waba-id 2... --requests 500
    python -m app.cli rotate-encryption-keys   (see docs/runbooks/key-rotation.md)

The password is read from the terminal (hidden) or from the ``ADMIN_PASSWORD`` environment
variable for automation. It is never accepted as a command-line argument, because arguments
are visible to other users in the process list and are saved in shell history.
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import math
import os
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx2 as httpx

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import unit_of_work
from app.infrastructure.crypto import get_secret_box
from app.infrastructure.storage import S3ObjectStorage, build_object_storage
from app.modules.identity.bootstrap import create_platform_admin
from app.modules.operations import rotate_encryption_keys
from app.modules.webhooks.receiver import SIGNATURE_HEADER, app_secret, sign

LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "api", "backend"})


def _read_password() -> str:
    from_env = os.environ.get("ADMIN_PASSWORD")
    if from_env:
        return from_env
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    return first


def _inbound_body(
    *, waba_id: str, phone_number_id: str, sender: str, name: str, text: str
) -> bytes:
    """A customer text message webhook, shaped exactly as Meta sends it."""
    return json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "id": waba_id,
                    "changes": [
                        {
                            "field": "messages",
                            "value": {
                                "messaging_product": "whatsapp",
                                "metadata": {"phone_number_id": phone_number_id},
                                "contacts": [{"wa_id": sender, "profile": {"name": name}}],
                                "messages": [
                                    {
                                        "id": f"wamid.SIM{uuid.uuid4().hex}",
                                        "from": sender,
                                        "timestamp": str(int(time.time())),
                                        "type": "text",
                                        "text": {"body": text},
                                    }
                                ],
                            },
                        }
                    ],
                }
            ],
        }
    ).encode()


def _local_secret() -> str:
    settings = get_settings()
    secret = app_secret(settings)
    if not settings.is_developer_environment or secret is None:
        sys.exit("This command runs only in local/test with an App Secret or fake Meta.")
    return secret


def _require_local_url(url: str) -> str:
    """The load and simulate commands never send to anything but this machine."""
    host = (urlsplit(url).hostname or "").lower()
    if host not in LOCAL_HOSTS:
        sys.exit(f"Refusing to send to {host or url!r}: only local addresses are allowed.")
    return url.rstrip("/")


def _simulate_inbound(args: argparse.Namespace) -> None:
    """Local/test only: sign and POST a fake customer message to the local webhook endpoint,
    exactly as Meta would. The number must be connected (e.g. through the fake Meta)."""
    secret = _local_secret()
    body = _inbound_body(
        waba_id=args.waba_id,
        phone_number_id=args.phone_number_id,
        sender=args.sender,
        name=args.name,
        text=args.text,
    )
    response = httpx.post(
        f"{_require_local_url(args.api_url)}/api/v1/webhooks/meta",
        content=body,
        headers={SIGNATURE_HEADER: sign(body, secret), "Content-Type": "application/json"},
        timeout=10,
    )
    sys.stdout.write(f"{response.status_code} {response.text}\n")


def percentile(samples: list[float], fraction: float) -> float:
    """Nearest-rank percentile; 0.0 for no samples."""
    if not samples:
        return 0.0
    ordered = sorted(samples)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[rank - 1]


def _load_webhooks(args: argparse.Namespace) -> None:
    """Local/test only: send many signed customer messages at once and report how fast the
    webhook answered. Each message comes from its own made-up sender, spread over
    ``--senders`` conversations, so the run also exercises contact and conversation creation."""
    secret = _local_secret()
    url = f"{_require_local_url(args.api_url)}/api/v1/webhooks/meta"
    # One log line per request would drown the report.
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    statuses: Counter[int] = Counter()
    latencies: list[float] = []
    lock = threading.Lock()

    def send(index: int, client: httpx.Client) -> None:
        body = _inbound_body(
            waba_id=args.waba_id,
            phone_number_id=args.phone_number_id,
            sender=f"92300{index % args.senders:07d}",
            name=f"Load Customer {index % args.senders}",
            text=f"Load message {index}",
        )
        started = time.perf_counter()
        try:
            response = client.post(
                url,
                content=body,
                headers={SIGNATURE_HEADER: sign(body, secret), "Content-Type": "application/json"},
            )
            status = response.status_code
        except httpx.HTTPError:
            status = 0
        elapsed = time.perf_counter() - started
        with lock:
            statuses[status] += 1
            latencies.append(elapsed)

    started = time.perf_counter()
    with (
        httpx.Client(timeout=30) as client,
        ThreadPoolExecutor(max_workers=args.concurrency) as pool,
    ):
        for future in [pool.submit(send, i, client) for i in range(args.requests)]:
            future.result()
    total = time.perf_counter() - started

    sys.stdout.write(f"{args.requests} requests in {total:.2f}s ({args.requests / total:.1f}/s)\n")
    for status, count in sorted(statuses.items()):
        label = "connection error" if status == 0 else str(status)
        sys.stdout.write(f"  {label}: {count}\n")
    for name, fraction in (("p50", 0.5), ("p95", 0.95), ("p99", 0.99)):
        sys.stdout.write(f"  {name}: {percentile(latencies, fraction) * 1000:.0f} ms\n")
    if set(statuses) - {200}:
        sys.exit(1)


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
    load = commands.add_parser(
        "load-webhooks",
        help="Local only: send many signed fake customer messages and report response times",
    )
    load.add_argument("--phone-number-id", required=True, help="Meta phone number ID")
    load.add_argument("--waba-id", required=True, help="Meta WhatsApp Business Account ID")
    load.add_argument("--requests", type=int, default=500)
    load.add_argument("--concurrency", type=int, default=20)
    load.add_argument("--senders", type=int, default=50, help="Distinct customers to spread over")
    load.add_argument("--api-url", default="http://localhost:8000")
    commands.add_parser(
        "ensure-storage-bucket", help="Create the file storage bucket if missing (local MinIO)"
    )
    commands.add_parser(
        "rotate-encryption-keys",
        help="Re-encrypt stored secrets with the first key in ENCRYPTION_KEYS",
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
    elif args.command == "load-webhooks":
        _load_webhooks(args)
    elif args.command == "ensure-storage-bucket":
        storage = build_object_storage(settings)
        if not isinstance(storage, S3ObjectStorage):
            sys.stdout.write("Storage is in memory: no bucket to create.\n")
            return
        created = storage.ensure_bucket()
        state = "created" if created else "already exists"
        sys.stdout.write(f"Bucket {storage.bucket}: {state}\n")
    elif args.command == "rotate-encryption-keys":
        with unit_of_work() as session:
            counts = rotate_encryption_keys(session, get_secret_box())
        for place, count in counts.items():
            sys.stdout.write(f"{place}: {count} re-encrypted\n")


if __name__ == "__main__":
    main()
