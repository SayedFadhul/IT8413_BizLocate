"""Make and look after the app's accounts (sign-in is on in the online version).

    python scripts/manage_users.py add "Sayed Fadhul" --group    # asks for the password twice (not shown)
    python scripts/manage_users.py list
    python scripts/manage_users.py password "Ali Haji"          # a new password
    python scripts/manage_users.py role "Ali Haji" user          # group = sees every question, no daily limit
    python scripts/manage_users.py delete "Some Name"            # the account and its saved questions

The database is the one the app uses: BIZLOCATE_DATABASE_URL if set, otherwise [database] url in
.streamlit/secrets.toml, otherwise the local file logs/bizlocate.db. Passwords are typed here and never shown,
written to a file or sent anywhere; only their scrambled hash is stored. Give each person their password in private.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import storage  # noqa: E402
from app.storage import AccountError  # noqa: E402

SECRETS = ROOT / ".streamlit" / "secrets.toml"


def database_url() -> str | None:
    if os.environ.get("BIZLOCATE_DATABASE_URL"):
        return os.environ["BIZLOCATE_DATABASE_URL"]
    if SECRETS.exists():
        return tomllib.loads(SECRETS.read_text(encoding="utf-8")).get("database", {}).get("url")
    return None


def new_password(name: str) -> str:
    first = getpass.getpass(f"Password for {name} (not shown): ")
    if first != getpass.getpass("The same password again: "):
        raise AccountError("The two passwords are not the same. Nothing was changed.")
    return first


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    add = sub.add_parser("add", help="make an account")
    add.add_argument("name")
    add.add_argument("--group", action="store_true", help="the project group or the tutor: sees every question")
    sub.add_parser("list", help="show the accounts (never the passwords)")
    pw = sub.add_parser("password", help="set a new password")
    pw.add_argument("name")
    role = sub.add_parser("role", help="change the role")
    role.add_argument("name")
    role.add_argument("role", choices=storage.ROLES)
    delete = sub.add_parser("delete", help="delete an account and its saved questions")
    delete.add_argument("name")
    args = ap.parse_args(argv)

    engine = storage.connect(database_url())
    print(f"Database: {storage.where(engine)}")
    try:
        if args.command == "add":
            storage.check_new_account(args.name, "x" * storage.MIN_PASSWORD + "-check")   # the name, before the password
            if storage.get_user(engine, args.name) is not None:
                raise AccountError("That username is taken.")
            user = storage.create_user(engine, args.name, new_password(args.name), "group" if args.group else "user")
            print(f"Made the account '{user.username}' (role: {user.role}).")
        elif args.command == "list":
            accounts = storage.list_users(engine)
            for a in accounts:
                print(f"  {a['username']:<28} {a['role']:<6} made {a['created_at']}  last sign-in "
                      f"{a['last_sign_in_at'] or '-':<20}  questions {a['questions']}")
            print(f"{len(accounts)} account(s).")
        elif args.command == "password":
            if storage.get_user(engine, args.name) is None:
                raise AccountError(f"There is no account '{args.name}'.")
            storage.set_password(engine, args.name, new_password(args.name))
            print(f"New password set for '{args.name}'.")
        elif args.command == "role":
            storage.set_role(engine, args.name, args.role)
            print(f"'{args.name}' now has the role {args.role}.")
        elif args.command == "delete":
            if storage.get_user(engine, args.name) is None:
                raise AccountError(f"There is no account '{args.name}'.")
            typed = input(f"Type the name again to delete '{args.name}' and all its questions: ")
            if storage.username_key(typed) != storage.username_key(args.name):
                print("Not deleted.")
                return 1
            removed = storage.delete_user(engine, args.name)
            print(f"Deleted '{args.name}' and {removed} saved question(s).")
    except AccountError as err:
        print(f"Not done: {err}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
