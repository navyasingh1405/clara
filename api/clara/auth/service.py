"""Accounts and sessions.

The security decisions here are the boring, correct ones, and they are listed
so a reviewer can check them rather than take them on trust:

* **Argon2id** for password hashing, with the library's current defaults.
  Plaintext is never stored, never logged, and never leaves the request.
* **Session tokens are random 32-byte values**; only their SHA-256 is stored, so
  a database dump does not hand out live sessions.
* **Constant-time verification**, and a dummy hash verified on unknown emails so
  "no such user" and "wrong password" take the same time and return the same
  message — otherwise the login form is an account-enumeration oracle.
* **httpOnly, SameSite=Lax cookies**, so the token is not readable from
  JavaScript and does not ride along on cross-site form posts.

What is deliberately NOT here, and would be needed before this held real
customer data: email verification, password reset, MFA, per-IP rate limiting,
and audit logging. See README → Known limitations.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from clara.appdb import APP_SCHEMA, app_db

SESSION_COOKIE = "clara_session"
SESSION_TTL = timedelta(days=14)
MIN_PASSWORD_LENGTH = 10

_hasher = PasswordHasher()

# Verified when the email is unknown, so the response time does not reveal
# whether an account exists.
_DUMMY_HASH = _hasher.hash("clara-timing-equaliser")

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AuthError(Exception):
    """Anything that should stop a sign-in or sign-up, with a safe message."""

    def __init__(self, message: str, field: str | None = None) -> None:
        self.field = field
        super().__init__(message)


@dataclass
class User:
    id: int
    email: str
    full_name: str
    role: str
    workspace_id: int
    workspace_name: str
    workspace_slug: str

    def to_json(self) -> dict[str, object]:
        return {
            "id": self.id,
            "email": self.email,
            "full_name": self.full_name,
            "role": self.role,
            "workspace": {
                "id": self.workspace_id,
                "name": self.workspace_name,
                "slug": self.workspace_slug,
            },
        }


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:40] or "workspace"


def validate_password(password: str) -> None:
    """Length first, then obvious weakness.

    A length floor does more for real accounts than a character-class rule,
    which mostly teaches people to end passwords with "1!".
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"Use at least {MIN_PASSWORD_LENGTH} characters.", field="password")
    if password.lower() in {"password12", "clara12345", "1234567890", "qwertyuiop"}:
        raise AuthError("That password is too easy to guess.", field="password")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def sign_up(
    email: str, password: str, full_name: str, workspace_name: str
) -> tuple[User, str]:
    email = email.strip().lower()
    if not EMAIL_PATTERN.match(email):
        raise AuthError("That does not look like an email address.", field="email")
    validate_password(password)
    if not workspace_name.strip():
        raise AuthError("Give your workspace a name.", field="workspace_name")

    existing = await app_db.fetchval(f"SELECT 1 FROM {APP_SCHEMA}.users WHERE email = $1", email)
    if existing:
        raise AuthError("An account with that email already exists.", field="email")

    slug = _slugify(workspace_name)
    taken = await app_db.fetchval(f"SELECT 1 FROM {APP_SCHEMA}.workspaces WHERE slug = $1", slug)
    if taken:
        slug = f"{slug}-{secrets.token_hex(3)}"

    workspace_id = await app_db.fetchval(
        f"INSERT INTO {APP_SCHEMA}.workspaces (name, slug) VALUES ($1, $2) RETURNING id",
        workspace_name.strip(),
        slug,
    )

    user_id = await app_db.fetchval(
        f"""
        INSERT INTO {APP_SCHEMA}.users (email, full_name, password_hash, workspace_id, role)
        VALUES ($1, $2, $3, $4, 'owner') RETURNING id
        """,
        email,
        full_name.strip(),
        _hasher.hash(password),
        workspace_id,
    )

    assert isinstance(user_id, int)
    user = await get_user(user_id)
    assert user is not None
    return user, await create_session(user.id)


async def sign_in(email: str, password: str, user_agent: str = "") -> tuple[User, str]:
    email = email.strip().lower()
    record = await app_db.fetchrow(
        f"SELECT id, password_hash FROM {APP_SCHEMA}.users WHERE email = $1", email
    )

    # Same work and the same message either way — the form must not reveal
    # whether an account exists.
    stored = record["password_hash"] if record else _DUMMY_HASH
    try:
        _hasher.verify(stored, password)
    except (VerifyMismatchError, InvalidHashError):
        raise AuthError("That email and password do not match.") from None

    if record is None:
        raise AuthError("That email and password do not match.")

    if _hasher.check_needs_rehash(stored):
        await app_db.execute(
            f"UPDATE {APP_SCHEMA}.users SET password_hash = $1 WHERE id = $2",
            _hasher.hash(password),
            record["id"],
        )

    await app_db.execute(
        f"UPDATE {APP_SCHEMA}.users SET last_seen_at = now() WHERE id = $1", record["id"]
    )
    user = await get_user(int(record["id"]))
    assert user is not None
    return user, await create_session(user.id, user_agent)


async def create_session(user_id: int, user_agent: str = "") -> str:
    token = secrets.token_urlsafe(32)
    await app_db.execute(
        f"""
        INSERT INTO {APP_SCHEMA}.sessions (token_hash, user_id, expires_at, user_agent)
        VALUES ($1, $2, $3, $4)
        """,
        _hash_token(token),
        user_id,
        datetime.now(UTC) + SESSION_TTL,
        user_agent[:300],
    )
    return token


async def get_user(user_id: int) -> User | None:
    record = await app_db.fetchrow(
        f"""
        SELECT u.id, u.email, u.full_name, u.role,
               w.id AS workspace_id, w.name AS workspace_name, w.slug AS workspace_slug
        FROM {APP_SCHEMA}.users u
        JOIN {APP_SCHEMA}.workspaces w ON w.id = u.workspace_id
        WHERE u.id = $1
        """,
        user_id,
    )
    return None if record is None else User(**dict(record))


async def user_for_token(token: str | None) -> User | None:
    if not token:
        return None
    record = await app_db.fetchrow(
        f"""
        SELECT user_id FROM {APP_SCHEMA}.sessions
        WHERE token_hash = $1 AND expires_at > now()
        """,
        _hash_token(token),
    )
    return None if record is None else await get_user(int(record["user_id"]))


async def sign_out(token: str | None) -> None:
    if token:
        await app_db.execute(
            f"DELETE FROM {APP_SCHEMA}.sessions WHERE token_hash = $1", _hash_token(token)
        )


async def purge_expired_sessions() -> int:
    result = await app_db.execute(f"DELETE FROM {APP_SCHEMA}.sessions WHERE expires_at <= now()")
    return int(result.split()[-1]) if result.startswith("DELETE") else 0
