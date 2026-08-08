"""Auth endpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from clara.auth.service import (
    SESSION_COOKIE,
    SESSION_TTL,
    AuthError,
    User,
    sign_in,
    sign_out,
    sign_up,
    user_for_token,
)
from clara.config import settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class SignUpRequest(BaseModel):
    email: str
    password: str = Field(min_length=1)
    full_name: str = ""
    workspace_name: str = "My workspace"


class SignInRequest(BaseModel):
    email: str
    password: str = Field(min_length=1)


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_TTL.total_seconds()),
        # Not readable from JavaScript, so an XSS bug cannot exfiltrate it.
        httponly=True,
        # Not sent on cross-site form posts, which covers the common CSRF shape.
        samesite="lax",
        # Over HTTPS only in production. Left off locally because localhost is
        # plain HTTP and the cookie would silently never be set.
        secure=not settings.clara_dev_mode,
        path="/",
    )


async def current_user(
    clara_session: Annotated[str | None, Cookie()] = None,
) -> User | None:
    return await user_for_token(clara_session)


async def require_user(
    user: Annotated[User | None, Depends(current_user)],
) -> User:
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to continue.",
        )
    return user


@router.post("/signup")
async def signup(body: SignUpRequest, response: Response) -> dict[str, Any]:
    try:
        user, token = await sign_up(body.email, body.password, body.full_name, body.workspace_name)
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"message": str(exc), "field": exc.field},
        ) from None

    _set_session_cookie(response, token)
    return {"user": user.to_json()}


@router.post("/signin")
async def signin(body: SignInRequest, request: Request, response: Response) -> dict[str, Any]:
    try:
        user, token = await sign_in(
            body.email, body.password, request.headers.get("user-agent", "")
        )
    except AuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"message": str(exc), "field": exc.field},
        ) from None

    _set_session_cookie(response, token)
    return {"user": user.to_json()}


@router.post("/signout")
async def signout(
    response: Response, clara_session: Annotated[str | None, Cookie()] = None
) -> dict[str, bool]:
    await sign_out(clara_session)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
async def me(user: Annotated[User | None, Depends(current_user)]) -> dict[str, Any]:
    """Who is signed in. Returns null rather than 401 so the client can render
    a signed-out state without treating it as an error."""
    return {"user": user.to_json() if user else None}
