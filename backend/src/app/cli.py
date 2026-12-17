"""Operator commands. Run inside the backend environment / container:

    python -m app.cli create-platform-admin --email ops@example.com --name "Ops Admin"

The password is read from the terminal (hidden) or from the ``ADMIN_PASSWORD`` environment
variable for automation. It is never accepted as a command-line argument, because arguments
are visible to other users in the process list and are saved in shell history.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import unit_of_work
from app.modules.identity.bootstrap import create_platform_admin


def _read_password() -> str:
    from_env = os.environ.get("ADMIN_PASSWORD")
    if from_env:
        return from_env
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        sys.exit("Passwords do not match.")
    return first


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-platform-admin", help="Create a platform super admin")
    admin.add_argument("--email", required=True)
    admin.add_argument("--name", required=True)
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


if __name__ == "__main__":
    main()
