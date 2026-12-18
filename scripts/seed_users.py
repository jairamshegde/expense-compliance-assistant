"""Create or update the two login accounts from environment variables.

    python scripts/seed_users.py

Needs DATABASE_URL, DEMO_PASSWORD and PRESENTER_PASSWORD (12 characters or more). Run it after
`alembic upgrade head`. A changed password logs out that account's open sessions.
"""

import os
import sys

import psycopg
from dotenv import load_dotenv

from expense_compliance.auth.models import Tier
from expense_compliance.auth.store import upsert_user

MIN_PASSWORD = 12
# (username, password variable, tier, employee)
ACCOUNTS: list[tuple[str, str, Tier, str]] = [
    ("demo", "DEMO_PASSWORD", "demo", "E1001"),
    ("presenter", "PRESENTER_PASSWORD", "presenter", "E1002"),
]


def main() -> None:
    load_dotenv()
    url = os.getenv("DATABASE_URL")
    if not url:
        sys.exit("Set DATABASE_URL.")
    passwords = {}
    for _, variable, _, _ in ACCOUNTS:
        password = os.getenv(variable) or ""
        if len(password) < MIN_PASSWORD:
            sys.exit(f"Set {variable} to at least {MIN_PASSWORD} characters.")
        passwords[variable] = password
    with psycopg.connect(url) as conn:
        for username, variable, tier, employee_id in ACCOUNTS:
            result = upsert_user(conn, username, passwords[variable], tier, employee_id)
            print(f"{username}: {result}")


if __name__ == "__main__":
    main()
