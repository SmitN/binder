from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models.enums import UserRole
from app.repos.users import get_user
from app.services.auth import TokenError, decode_token

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class CurrentUser:
    user_id: UUID
    firm_id: UUID
    role: UserRole


async def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_db),
) -> CurrentUser:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")

    try:
        payload = decode_token(credentials.credentials, expected_type="access")
    except TokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc

    try:
        user_id = UUID(payload["sub"])
        firm_id = UUID(payload["firm_id"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "malformed token") from exc

    # The token's firm_id claim is never trusted on its own — every protected route
    # gets firm_id from here, and here it's re-derived from an actual firm_id-scoped
    # DB lookup. If the claim were tampered with (or stale after a user moved firms),
    # this lookup simply finds nothing and the request is rejected.
    user = await get_user(session, firm_id, user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user not found")
    # Because of this lookup, deactivation is immediate: an access token issued
    # before it stops working on its next request (unlike logout/revoke-sessions,
    # which only close the refresh path).
    if user.disabled_at is not None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "account disabled")

    return CurrentUser(user_id=user.id, firm_id=user.firm_id, role=user.role)


def require_role(*roles: UserRole) -> Callable[..., Awaitable[CurrentUser]]:
    async def _check(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "insufficient role")
        return user

    return _check
