from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_db
from app.dependencies import CurrentUser, current_user
from app.models.enums import UserRole
from app.repos.firms import create_firm, get_firm
from app.repos.users import bump_token_version, create_user, get_user, get_user_by_email
from app.schemas.auth import LoginRequest, MeOut, RegisterFirmRequest, TokenResponse
from app.services import login_throttle
from app.services.auth import (
    REFRESH_COOKIE_NAME,
    REFRESH_COOKIE_PATH,
    TokenError,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    set_refresh_cookie,
    verify_password,
    verify_password_against_nothing,
)

router = APIRouter()


@router.post("/register-firm", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register_firm(
    body: RegisterFirmRequest,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    if not get_settings().allow_signup:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "self-serve signup is disabled")
    if await get_user_by_email(session, body.admin_email) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered")

    firm = await create_firm(session, name=body.firm_name)
    user = await create_user(
        session,
        firm.id,
        email=body.admin_email,
        password_hash=hash_password(body.admin_password),
        role=UserRole.ADMIN,
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        # Closes the race between the pre-check above and this insert: two
        # concurrent registrations with the same email both pass the check, but
        # the unique constraint on users.email lets only one commit succeed.
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered") from exc

    access_token = create_access_token(user_id=user.id, firm_id=firm.id, role=user.role.value)
    refresh_token = create_refresh_token(
        user_id=user.id, firm_id=firm.id, token_version=user.token_version
    )
    set_refresh_cookie(response, refresh_token)
    return TokenResponse(access_token=access_token)


@router.post("/login", response_model=TokenResponse)
async def login(
    body: LoginRequest,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    # Checked for every email, registered or not, so a 429 doesn't reveal which.
    locked_for = await login_throttle.seconds_locked(body.email)
    if locked_for:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too many failed sign-in attempts; try again later",
            headers={"Retry-After": str(locked_for)},
        )
    user = await get_user_by_email(session, body.email)
    # Same generic error, and the same argon2 cost, whether the email doesn't exist
    # or the password is wrong, so neither the response nor its timing reveals
    # which emails are registered.
    if user is None:
        verify_password_against_nothing(body.password)
        await login_throttle.record_failure(body.email)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    if not verify_password(body.password, user.password_hash):
        await login_throttle.record_failure(body.email)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    if user.disabled_at is not None:
        # Same message as a wrong password: only someone who already holds the
        # password gets this far, and they learn nothing new.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid email or password")
    await login_throttle.clear(body.email)

    access_token = create_access_token(user_id=user.id, firm_id=user.firm_id, role=user.role.value)
    refresh_token = create_refresh_token(
        user_id=user.id, firm_id=user.firm_id, token_version=user.token_version
    )
    set_refresh_cookie(response, refresh_token)
    return TokenResponse(access_token=access_token)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    raw_token = request.cookies.get(REFRESH_COOKIE_NAME)
    if raw_token is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing refresh cookie")

    try:
        payload = decode_token(raw_token, expected_type="refresh")
    except TokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc

    try:
        user_id = UUID(payload["sub"])
        firm_id = UUID(payload["firm_id"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "malformed token") from exc

    # Re-fetch rather than trust the token's claims, exactly like current_user: this
    # picks up role changes since the token was issued and rejects tampered/stale
    # firm_id claims outright (the lookup is firm_id-scoped, so a mismatch => None).
    user = await get_user(session, firm_id, user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user not found")
    if user.disabled_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "account disabled")

    # Revocation check: logout / admin revoke-sessions bump token_version, which
    # invalidates every refresh token minted before that point in one shot. Access
    # tokens carry no such claim and aren't checked here or anywhere else — they
    # simply keep working until their own 15-minute expiry (see CLAUDE.md).
    if payload.get("token_version") != user.token_version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "token revoked")

    access_token = create_access_token(user_id=user.id, firm_id=user.firm_id, role=user.role.value)
    new_refresh_token = create_refresh_token(
        user_id=user.id, firm_id=user.firm_id, token_version=user.token_version
    )
    set_refresh_cookie(response, new_refresh_token)
    return TokenResponse(access_token=access_token)


@router.post("/logout")
async def logout(
    response: Response,
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> dict[str, str]:
    await bump_token_version(session, user.firm_id, user.user_id)
    await session.commit()
    response.delete_cookie(key=REFRESH_COOKIE_NAME, path=REFRESH_COOKIE_PATH)
    return {"detail": "logged out"}


@router.get("/me", response_model=MeOut)
async def me(
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> MeOut:
    row = await get_user(session, user.firm_id, user.user_id)
    firm = await get_firm(session, user.firm_id)
    if row is None or firm is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user not found")
    return MeOut(id=row.id, email=row.email, role=row.role, firm_id=firm.id, firm_name=firm.name)
