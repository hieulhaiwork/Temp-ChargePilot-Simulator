"""Provision explicit local demo accounts once, using secrets from SEED_USERS_JSON."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.config import get_settings  # noqa: E402
from src.services import auth, repository  # noqa: E402


def main() -> int:
    url = os.environ.get("DATABASE_URL")
    if not url or get_settings().app_env != "development" or not get_settings().g7_isolated_checkpoint:
        print(
            "Explicit local development checkpoint DATABASE_URL and G7_ISOLATED_CHECKPOINT required.", file=sys.stderr
        )
        return 1
    try:
        with repository.unused_account_provisioning(url):
            count = auth.ensure_seed_users(strict=True, require_catalog=True)
    except Exception as exc:
        print(
            f"Account provisioning refused ({type(exc).__name__}). No existing user was overwritten.", file=sys.stderr
        )
        return 1
    print(f"Accounts provisioned or already present: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
