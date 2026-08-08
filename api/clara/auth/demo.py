"""The demo account behind the landing page.

Credentials are published on the landing page on purpose: the fastest way to
show that a trust-focused product is trustworthy is to let someone poke at it
without filling in a form first.

Two things follow from that, and both are enforced rather than hoped for:

* The password is a **fixed, published, low-value string**. It protects nothing,
  so it is not a secret, and treating it as one would be theatre.
* The account is only created when `CLARA_DEMO_ACCOUNT` is on. It defaults to
  on for local development and **must be turned off** for any deployment
  holding real data — a published password on a real workspace is a door, not a
  demo.
"""

from __future__ import annotations

import logging

from clara.appdb import APP_SCHEMA, app_db
from clara.auth.service import AuthError, sign_up
from clara.config import settings

logger = logging.getLogger(__name__)

DEMO_EMAIL = "demo@clara.app"
DEMO_PASSWORD = "explore-clara-2026"
DEMO_NAME = "Demo User"
DEMO_WORKSPACE = "Northwind Coffee"


async def ensure_demo_account() -> bool:
    """Create the demo account if it is missing. Idempotent."""
    if not settings.clara_demo_account:
        return False

    existing = await app_db.fetchval(
        f"SELECT 1 FROM {APP_SCHEMA}.users WHERE email = $1", DEMO_EMAIL
    )
    if existing:
        return False

    try:
        await sign_up(DEMO_EMAIL, DEMO_PASSWORD, DEMO_NAME, DEMO_WORKSPACE)
    except AuthError as exc:
        logger.warning("Could not create the demo account: %s", exc)
        return False

    logger.info("Created the demo account (%s)", DEMO_EMAIL)
    return True


def demo_credentials() -> dict[str, str] | None:
    """What the landing page shows. None when demo mode is off, so the page
    renders without a sign-in box rather than advertising a door that is not
    there."""
    if not settings.clara_demo_account:
        return None
    return {
        "email": DEMO_EMAIL,
        "password": DEMO_PASSWORD,
        "workspace": DEMO_WORKSPACE,
    }
