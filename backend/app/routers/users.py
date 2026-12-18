from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.dependencies import CurrentUser, current_user, require_role
from app.models.enums import UserRole
from app.repos.audit_log import create_audit_log_entry
from app.repos.invites import create_invite, get_invite_by_token_hash, mark_invite_accepted
from app.repos.users import bump_token_version, create_user, get_user_by_email, list_users
from app.schemas.auth import (
    AcceptInviteRequest,
    InviteRequest,
    InviteResponse,
    TokenResponse,
    UserOut,
)
from app.services.auth import (
    INVITE_TOKEN_TTL,
    create_access_token,
    create_refresh_token,
    generate_invite_token,
    hash_invite_token,
    hash_password,
    set_refresh_cookie,
)

router = APIRouter()


@router.get("", response_model=list[UserOut])
async def list_firm_users(
    session: AsyncSession = Depends(get_db),
    user: CurrentUser = Depends(current_user),
) -> list[UserOut]:
    users = await list_users(session, user.firm_id)
    return [
        UserOut(id=u.id, email=u.email, role=u.role) for u in sorted(users, key=lambda u: u.email)
    ]


@router.post("/invite", response_model=InviteResponse, status_code=status.HTTP_201_CREATED)
async def invite_user(
    body: InviteRequest,
    session: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_role(UserRole.ADMIN)),
) -> InviteResponse:
    if await get_user_by_email(session, body.email) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered")

    raw_token = generate_invite_token()
    invite = await create_invite(
        session,
        admin.firm_id,
        email=body.email,
        role=body.role,
        token_hash=hash_invite_token(raw_token),
        invited_by=admin.user_id,
        expires_at=datetime.now(UTC) + INVITE_TOKEN_TTL,
    )
    await session.commit()

    return InviteResponse(
        id=invite.id,
        email=invite.email,
        role=invite.role,
        expires_at=invite.expires_at,
        token=raw_token,
    )


@router.post("/accept-invite", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def accept_invite(
    body: AcceptInviteRequest,
    response: Response,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    invite = await get_invite_by_token_hash(session, hash_invite_token(body.token))
    if invite is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid invite token")
    if invite.accepted_at is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invite already accepted")
    if invite.expires_at < datetime.now(UTC):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invite expired")
    if await get_user_by_email(session, invite.email) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered")

    user = await create_user(
        session,
        invite.firm_id,
        email=invite.email,
        password_hash=hash_password(body.password),
        role=invite.role,
    )
    await mark_invite_accepted(session, invite.firm_id, invite.id, accepted_at=datetime.now(UTC))
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "email already registered") from exc

    access_token = create_access_token(user_id=user.id, firm_id=user.firm_id, role=user.role.value)
    refresh_token = create_refresh_token(
        user_id=user.id, firm_id=user.firm_id, token_version=user.token_version
    )
    set_refresh_cookie(response, refresh_token)
    return TokenResponse(access_token=access_token)


@router.post("/{user_id}/revoke-sessions")
async def revoke_sessions(
    user_id: UUID,
    session: AsyncSession = Depends(get_db),
    admin: CurrentUser = Depends(require_role(UserRole.ADMIN)),
) -> dict[str, str]:
    # firm_id-scoped like everything else: a user_id outside the admin's own firm
    # simply resolves to None, same as any other cross-firm lookup — 404, not 403,
    # so an admin can't use this to probe whether a user exists in another firm.
    target = await bump_token_version(session, admin.firm_id, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "user not found")

    await create_audit_log_entry(
        session,
        admin.firm_id,
        user_id=admin.user_id,
        action="revoke_sessions",
        entity_type="user",
        entity_id=target.id,
        after={"token_version": target.token_version},
    )
    await session.commit()
    return {"detail": "sessions revoked"}
