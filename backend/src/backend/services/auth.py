from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request, Response, status
from pwdlib import PasswordHash
from sqlalchemy import delete, select

from backend.config import get_settings
from backend.models.auth_session import AuthSession
from backend.models.conversation import Conversation
from backend.models.user import User
from backend.services.rate_limiter import enforce_guest_session_creation

SESSION_COOKIE_NAME = "odinforce_session"
CSRF_COOKIE_NAME = "odinforce_csrf"
_PASSWORD_HASHER = PasswordHash.recommended()


@dataclass(frozen=True)
class Principal:
    user_id: object
    session_id: object
    email: str | None
    display_name: str | None
    is_guest: bool


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _idle_ttl(is_guest: bool, remember_me: bool = False) -> timedelta:
    settings = get_settings()
    if is_guest:
        return timedelta(minutes=settings.AUTH_GUEST_IDLE_MINUTES)
    if remember_me:
        return timedelta(days=settings.AUTH_USER_REMEMBER_IDLE_DAYS)
    return timedelta(hours=settings.AUTH_USER_IDLE_HOURS)


def _absolute_ttl(is_guest: bool) -> timedelta:
    settings = get_settings()
    return (
        timedelta(hours=settings.AUTH_GUEST_MAX_HOURS)
        if is_guest
        else timedelta(days=settings.AUTH_USER_MAX_DAYS)
    )


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _cookie_secure() -> bool:
    settings = get_settings()
    return settings.AUTH_COOKIE_SECURE if settings.AUTH_COOKIE_SECURE is not None else settings.ENVIRONMENT.lower() == "production"


def _cookie_options(max_age: int) -> dict:
    return {
        "max_age": max_age,
        "secure": _cookie_secure(),
        "samesite": get_settings().AUTH_COOKIE_SAMESITE.lower(),
        "path": "/",
    }


def _set_session_cookie(response: Response, token: str, is_guest: bool) -> None:
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        httponly=True,
        **_cookie_options(int(_absolute_ttl(is_guest).total_seconds())),
    )


def _set_csrf_cookie(response: Response, token: str, is_guest: bool) -> None:
    response.set_cookie(
        CSRF_COOKIE_NAME,
        token,
        httponly=False,
        **_cookie_options(int(_absolute_ttl(is_guest).total_seconds())),
    )


def clear_session_cookies(response: Response) -> None:
    options = {
        "path": "/",
        "secure": _cookie_secure(),
        "samesite": get_settings().AUTH_COOKIE_SAMESITE.lower(),
    }
    response.delete_cookie(SESSION_COOKIE_NAME, **options)
    response.delete_cookie(CSRF_COOKIE_NAME, **options)


def _csrf_origin_allowed(request: Request) -> bool:
    origin = request.headers.get("origin")
    fetch_site = request.headers.get("sec-fetch-site", "").lower()
    if fetch_site == "cross-site":
        return False
    if origin:
        allowed = {
            item.strip().rstrip("/")
            for item in get_settings().CORS_ALLOWED_ORIGINS.split(",")
            if item.strip()
        }
        return origin.rstrip("/") in allowed
    return get_settings().ENVIRONMENT.lower() != "production"


async def require_csrf(request: Request) -> None:
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME, "")
    header_token = request.headers.get("X-CSRF-Token", "")
    session_token = request.cookies.get(SESSION_COOKIE_NAME, "")
    if (
        not cookie_token
        or not header_token
        or not session_token
        or not hmac.compare_digest(cookie_token, header_token)
        or not _csrf_origin_allowed(request)
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed. Refresh the page and try again.")

    async with request.app.state.postgres_session_factory() as db:
        auth_session = await db.scalar(
            select(AuthSession).where(
                AuthSession.token_hash == _token_hash(session_token),
                AuthSession.expires_at > _now(),
                AuthSession.absolute_expires_at > _now(),
            )
        )
        if auth_session is None or not auth_session.csrf_token_hash or not hmac.compare_digest(
            auth_session.csrf_token_hash, _token_hash(cookie_token)
        ):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="CSRF validation failed. Refresh the page and try again.")


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_PASSWORD_HASHER.hash, password)


async def verify_password(password: str, password_hash: str) -> bool:
    try:
        return await asyncio.to_thread(_PASSWORD_HASHER.verify, password, password_hash)
    except Exception:
        return False


async def get_optional_principal(request: Request) -> Principal | None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None

    now = _now()
    async with request.app.state.postgres_session_factory() as db:
        result = await db.execute(
            select(AuthSession, User)
            .join(User, User.id == AuthSession.user_id)
            .where(
                AuthSession.token_hash == _token_hash(token),
                AuthSession.expires_at > now,
                AuthSession.absolute_expires_at > now,
            )
        )
        row = result.one_or_none()
        if row is None:
            return None
        auth_session, user = row

        # Avoid a write on every request while keeping the idle timeout sliding.
        last_seen = auth_session.last_seen_at
        if last_seen.tzinfo is None:
            last_seen = last_seen.replace(tzinfo=timezone.utc)
        if (now - last_seen).total_seconds() >= 60:
            auth_session.last_seen_at = now
            auth_session.expires_at = min(
                now + _idle_ttl(user.is_guest, auth_session.remember_me),
                auth_session.absolute_expires_at,
            )
            await db.commit()

        return Principal(
            user_id=user.id,
            session_id=auth_session.id,
            email=user.email,
            display_name=user.display_name,
            is_guest=user.is_guest,
        )


async def require_current_principal(request: Request) -> Principal:
    principal = await get_optional_principal(request)
    if principal is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Your session has expired. Refresh the page to continue.")
    return principal


async def require_account_principal(request: Request) -> Principal:
    principal = await require_current_principal(request)
    if principal.is_guest:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Sign in to save and access conversations.")
    return principal


async def _create_session(db, user_id, is_guest: bool, remember_me: bool = False) -> tuple[str, str]:
    now = _now()
    token = secrets.token_urlsafe(48)
    csrf_token = secrets.token_urlsafe(32)
    absolute_expires_at = now + _absolute_ttl(is_guest)
    db.add(AuthSession(
        user_id=user_id,
        token_hash=_token_hash(token),
        csrf_token_hash=_token_hash(csrf_token),
        expires_at=min(now + _idle_ttl(is_guest, remember_me), absolute_expires_at),
        absolute_expires_at=absolute_expires_at,
        last_seen_at=now,
        remember_me=remember_me,
    ))
    return token, csrf_token


async def ensure_browser_session(request: Request, response: Response) -> dict:
    principal = await get_optional_principal(request)
    if principal is not None:
        async with request.app.state.postgres_session_factory() as db:
            auth_session = await db.get(AuthSession, principal.session_id)
            csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME, "")
            if auth_session is None:
                raise HTTPException(status_code=401, detail="Session expired. Refresh the page.")
            if not csrf_cookie or not auth_session.csrf_token_hash or not hmac.compare_digest(
                auth_session.csrf_token_hash, _token_hash(csrf_cookie)
            ):
                csrf_cookie = secrets.token_urlsafe(32)
                auth_session.csrf_token_hash = _token_hash(csrf_cookie)
                await db.commit()
            raw_token = request.cookies.get(SESSION_COOKIE_NAME)
            if raw_token:
                _set_session_cookie(response, raw_token, principal.is_guest)
            _set_csrf_cookie(response, csrf_cookie, principal.is_guest)
        return _principal_payload(principal, csrf_cookie)

    # Only a genuinely new guest identity consumes this quota. Existing
    # sessions are not charged on every /auth/session refresh.
    await enforce_guest_session_creation(request)

    async with request.app.state.postgres_session_factory() as db:
        # Remove an expired guest identity associated with this stale browser token.
        stale_token = request.cookies.get(SESSION_COOKIE_NAME)
        if stale_token:
            stale_session = await db.scalar(
                select(AuthSession).where(AuthSession.token_hash == _token_hash(stale_token))
            )
            if stale_session is not None:
                stale_user = await db.get(User, stale_session.user_id)
                await db.delete(stale_session)
                if stale_user is not None and stale_user.is_guest:
                    await db.delete(stale_user)

        user = User(is_guest=True)
        db.add(user)
        await db.flush()
        token, csrf_token = await _create_session(db, user.id, is_guest=True)
        await db.commit()
        principal = Principal(user.id, None, None, None, True)

    _set_session_cookie(response, token, is_guest=True)
    _set_csrf_cookie(response, csrf_token, is_guest=True)
    return _principal_payload(principal, csrf_token)


def _principal_payload(principal: Principal, csrf_token: str) -> dict:
    return {
        "user_id": principal.user_id,
        "email": principal.email,
        "display_name": principal.display_name,
        "is_guest": principal.is_guest,
        "csrf_token": csrf_token,
    }


async def replace_current_session(db, principal: Principal, user_id, is_guest: bool, remember_me: bool = False) -> tuple[str, str]:
    old_session = await db.get(AuthSession, principal.session_id)
    if old_session is not None:
        await db.delete(old_session)
    token, csrf_token = await _create_session(db, user_id, is_guest, remember_me)
    if principal.is_guest and principal.user_id != user_id:
        guest_user = await db.get(User, principal.user_id)
        if guest_user is not None and guest_user.is_guest:
            await db.delete(guest_user)
    return token, csrf_token


def set_authenticated_response(response: Response, token: str, csrf_token: str, user: User) -> dict:
    _set_session_cookie(response, token, is_guest=False)
    _set_csrf_cookie(response, csrf_token, is_guest=False)
    return {
        "user_id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "is_guest": user.is_guest,
        "csrf_token": csrf_token,
    }


async def cleanup_expired_sessions(session_factory) -> int:
    """Remove expired sessions and their now-unreferenced guest identities."""
    now = _now()
    async with session_factory() as db:
        expired_sessions = await db.execute(
            delete(AuthSession).where(
                (AuthSession.expires_at <= now)
                | (AuthSession.absolute_expires_at <= now)
            )
        )
        await db.execute(
            delete(Conversation).where(
                Conversation.owner_id.in_(select(User.id).where(User.is_guest.is_(True)))
            )
        )
        await db.execute(
            delete(User).where(
                User.is_guest.is_(True),
                ~select(AuthSession.id).where(AuthSession.user_id == User.id).exists(),
            )
        )
        await db.commit()
        return int(expired_sessions.rowcount or 0)
