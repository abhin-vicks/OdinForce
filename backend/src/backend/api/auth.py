from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.models.auth_session import AuthSession
from backend.models.user import User
from backend.schemas.auth import AuthSessionResponse, LoginRequest, RegisterRequest
from backend.services.auth import (
    clear_session_cookies,
    ensure_browser_session,
    hash_password,
    replace_current_session,
    require_current_principal,
    require_csrf,
    set_authenticated_response,
    verify_password,
)
from backend.services.rate_limiter import enforce_login, enforce_registration

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.get("/session", response_model=AuthSessionResponse)
async def get_session(request: Request, response: Response):
    return await ensure_browser_session(request, response)


@router.post("/register", response_model=AuthSessionResponse, status_code=status.HTTP_201_CREATED)
async def register_account(data: RegisterRequest, request: Request, response: Response):
    await require_csrf(request)
    await enforce_registration(request)
    principal = await require_current_principal(request)
    if not principal.is_guest:
        raise HTTPException(status_code=409, detail="This session already belongs to an account.")

    password_hash = await hash_password(data.password)
    async with request.app.state.postgres_session_factory() as db:
        user = await db.get(User, principal.user_id)
        if user is None or not user.is_guest:
            raise HTTPException(status_code=409, detail="Guest session is no longer available. Refresh and try again.")

        existing = await db.scalar(select(User.id).where(User.email == data.email))
        if existing is not None:
            raise HTTPException(status_code=409, detail="An account with this email already exists. Sign in instead.")

        user.email = data.email
        user.display_name = data.display_name.strip() if data.display_name else None
        user.password_hash = password_hash
        user.is_guest = False
        token, csrf_token = await replace_current_session(db, principal, user.id, is_guest=False)
        try:
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            raise HTTPException(status_code=409, detail="An account with this email already exists.") from exc
        await db.refresh(user)

    return set_authenticated_response(response, token, csrf_token, user)


@router.post("/login", response_model=AuthSessionResponse)
async def login_account(data: LoginRequest, request: Request, response: Response):
    await require_csrf(request)
    await enforce_login(request, data.email)
    principal = await require_current_principal(request)

    async with request.app.state.postgres_session_factory() as db:
        user = await db.scalar(select(User).where(User.email == data.email, User.is_guest.is_(False)))
        if user is None or not user.password_hash or not await verify_password(data.password, user.password_hash):
            raise HTTPException(status_code=401, detail="Email or password is incorrect.")

        # Guest chat is intentionally not persisted or transferred on sign-in.
        token, csrf_token = await replace_current_session(
            db, principal, user.id, is_guest=False, remember_me=data.remember_me
        )
        await db.commit()
        await db.refresh(user)

    return set_authenticated_response(response, token, csrf_token, user)


@router.post("/logout")
async def logout_account(request: Request, response: Response):
    await require_csrf(request)
    principal = await require_current_principal(request)
    async with request.app.state.postgres_session_factory() as db:
        session = await db.get(AuthSession, principal.session_id)
        if session is not None:
            await db.delete(session)
        if principal.is_guest:
            guest_user = await db.get(User, principal.user_id)
            if guest_user is not None and guest_user.is_guest:
                await db.delete(guest_user)
        await db.commit()

    clear_session_cookies(response)
    return {"logged_out": True}
