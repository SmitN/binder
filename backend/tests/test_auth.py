import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
import pytest
from app.config import get_settings
from app.repos.audit_log import list_audit_log
from app.repos.invites import get_invite
from app.repos.users import get_user
from app.services.auth import JWT_ALGORITHM
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import register_firm

STRONG_PASSWORD = "correct horse battery staple"


async def _register_firm(client: AsyncClient, *, firm_name: str, email: str, password: str) -> str:
    resp = await client.post(
        "/api/auth/register-firm",
        json={"firm_name": firm_name, "admin_email": email, "admin_password": password},
    )
    assert resp.status_code == 201, resp.text
    token: str = resp.json()["access_token"]
    return token


def _auth_headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _decode(token: str) -> dict[str, Any]:
    return jwt.decode(token, get_settings().jwt_secret_key, algorithms=[JWT_ALGORITHM])


def _re_sign(payload: dict[str, Any]) -> str:
    return jwt.encode(payload, get_settings().jwt_secret_key, algorithm=JWT_ALGORITHM)


def _replace_refresh_cookie(client: AsyncClient, value: str) -> None:
    # httpx's cookie jar keys on (name, domain, path); .set() alone would add a
    # second cookie alongside the server's real one (same name, different domain —
    # httpx's ASGITransport client uses an internal domain we shouldn't hardcode)
    # rather than replace it, and a later .get() then raises CookieConflict. Match
    # the existing cookie's domain (if any) so a subsequent real Set-Cookie response
    # replaces this one instead of adding yet another duplicate.
    domain = ""
    for cookie in client.cookies.jar:
        if cookie.name == "refresh_token":
            domain = cookie.domain
            break
    client.cookies.delete("refresh_token")
    client.cookies.set("refresh_token", value, domain=domain, path="/api/auth/refresh")


# --- register / login / refresh happy path -----------------------------------


async def test_register_firm_creates_admin_and_returns_token(client: AsyncClient) -> None:
    token = await _register_firm(
        client, firm_name="Acme CPAs", email="admin1@acme.com", password=STRONG_PASSWORD
    )
    assert token
    assert "refresh_token" in client.cookies


async def test_register_firm_duplicate_email_rejected(client: AsyncClient) -> None:
    await _register_firm(
        client, firm_name="Acme CPAs", email="dupe@acme.com", password=STRONG_PASSWORD
    )
    resp = await client.post(
        "/api/auth/register-firm",
        json={"firm_name": "Other Firm", "admin_email": "dupe@acme.com", "admin_password": STRONG_PASSWORD},
    )
    assert resp.status_code == 409


async def test_login_with_correct_credentials(client: AsyncClient) -> None:
    await _register_firm(
        client, firm_name="Acme CPAs", email="admin2@acme.com", password=STRONG_PASSWORD
    )
    resp = await client.post(
        "/api/auth/login", json={"email": "admin2@acme.com", "password": STRONG_PASSWORD}
    )
    assert resp.status_code == 200
    assert resp.json()["access_token"]


async def test_login_with_wrong_password_rejected(client: AsyncClient) -> None:
    await _register_firm(
        client, firm_name="Acme CPAs", email="admin3@acme.com", password=STRONG_PASSWORD
    )
    resp = await client.post(
        "/api/auth/login", json={"email": "admin3@acme.com", "password": "totally wrong password"}
    )
    assert resp.status_code == 401


async def test_login_with_unknown_email_rejected(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/auth/login", json={"email": "nobody@nowhere.com", "password": STRONG_PASSWORD}
    )
    assert resp.status_code == 401


async def test_refresh_issues_new_access_token(client: AsyncClient) -> None:
    first_token = await _register_firm(
        client, firm_name="Acme CPAs", email="admin4@acme.com", password=STRONG_PASSWORD
    )
    resp = await client.post("/api/auth/refresh")
    assert resp.status_code == 200
    new_token = resp.json()["access_token"]
    assert new_token
    assert new_token != first_token


async def test_refresh_without_cookie_rejected(client: AsyncClient) -> None:
    resp = await client.post("/api/auth/refresh")
    assert resp.status_code == 401


# --- role enforcement ----------------------------------------------------------


async def test_admin_can_invite(client: AsyncClient) -> None:
    admin_token = await _register_firm(
        client, firm_name="Admin Invite Firm", email="admin6@acme.com", password=STRONG_PASSWORD
    )
    resp = await client.post(
        "/api/users/invite",
        json={"email": "invitee6@acme.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["email"] == "invitee6@acme.com"
    assert body["role"] == "preparer"
    assert body["token"]


async def test_preparer_cannot_invite(client: AsyncClient) -> None:
    admin_token = await _register_firm(
        client, firm_name="Role Test Firm", email="admin5@acme.com", password=STRONG_PASSWORD
    )
    invite_resp = await client.post(
        "/api/users/invite",
        json={"email": "preparer5@acme.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    accept_resp = await client.post(
        "/api/users/accept-invite",
        json={"token": invite_resp.json()["token"], "password": STRONG_PASSWORD},
    )
    assert accept_resp.status_code == 201, accept_resp.text
    preparer_token = accept_resp.json()["access_token"]

    resp = await client.post(
        "/api/users/invite",
        json={"email": "someone5@acme.com", "role": "preparer"},
        headers=_auth_headers(preparer_token),
    )
    assert resp.status_code == 403


async def test_invite_requires_authentication(client: AsyncClient) -> None:
    resp = await client.post("/api/users/invite", json={"email": "x@acme.com", "role": "preparer"})
    assert resp.status_code == 401


# --- accept-invite -------------------------------------------------------------


async def test_accept_invite_creates_user_with_invited_role(client: AsyncClient) -> None:
    admin_token = await _register_firm(
        client, firm_name="Accept Firm", email="admin7@acme.com", password=STRONG_PASSWORD
    )
    invite_resp = await client.post(
        "/api/users/invite",
        json={"email": "newpreparer7@acme.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    raw_token = invite_resp.json()["token"]

    accept_resp = await client.post(
        "/api/users/accept-invite", json={"token": raw_token, "password": STRONG_PASSWORD}
    )
    assert accept_resp.status_code == 201
    assert accept_resp.json()["access_token"]

    # single-use: the same token can't be accepted twice
    second_attempt = await client.post(
        "/api/users/accept-invite", json={"token": raw_token, "password": STRONG_PASSWORD}
    )
    assert second_attempt.status_code == 400


async def test_accept_invite_with_bad_token_rejected(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/users/accept-invite", json={"token": "not-a-real-token", "password": STRONG_PASSWORD}
    )
    assert resp.status_code == 400


async def test_accept_expired_invite_rejected(client: AsyncClient, db_session: AsyncSession) -> None:
    admin_token = await _register_firm(
        client, firm_name="Expired Invite Firm", email="admin13@acme.com", password=STRONG_PASSWORD
    )
    invite_resp = await client.post(
        "/api/users/invite",
        json={"email": "late13@acme.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    invite_id = UUID(invite_resp.json()["id"])
    payload = _decode(admin_token)
    invite = await get_invite(db_session, UUID(payload["firm_id"]), invite_id)
    assert invite is not None
    invite.expires_at = datetime.now(UTC) - timedelta(days=1)
    await db_session.flush()

    resp = await client.post(
        "/api/users/accept-invite",
        json={"token": invite_resp.json()["token"], "password": STRONG_PASSWORD},
    )
    assert resp.status_code == 400


# --- cross-firm access denial ---------------------------------------------------


async def test_cross_firm_token_rejected(client: AsyncClient) -> None:
    """A token whose firm_id claim doesn't match the user's real firm must be
    rejected: current_user always re-derives firm_id from a firm_id-scoped DB
    lookup keyed on (firm_id, user_id) together, it never trusts the claim alone."""
    token_a = await _register_firm(
        client, firm_name="Firm A", email="admina@acme.com", password=STRONG_PASSWORD
    )
    payload = _decode(token_a)
    forged = _re_sign({**payload, "firm_id": str(uuid.uuid4())})

    resp = await client.post(
        "/api/users/invite",
        json={"email": "victim@acme.com", "role": "preparer"},
        headers=_auth_headers(forged),
    )
    assert resp.status_code == 401


async def test_invite_rejects_injected_firm_id_field(client: AsyncClient) -> None:
    """The invite request schema has no firm_id field — extra="forbid" means even
    attempting to inject one is rejected outright at validation, not silently
    ignored and not honored."""
    admin_token = await _register_firm(
        client, firm_name="Injection Test Firm", email="admin8@acme.com", password=STRONG_PASSWORD
    )
    resp = await client.post(
        "/api/users/invite",
        json={
            "email": "victim8@acme.com",
            "role": "preparer",
            "firm_id": "00000000-0000-0000-0000-000000000000",
        },
        headers=_auth_headers(admin_token),
    )
    assert resp.status_code == 422


async def test_invite_is_scoped_to_inviting_admins_firm(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    admin_token = await _register_firm(
        client, firm_name="Scoping Firm", email="admin9@acme.com", password=STRONG_PASSWORD
    )
    admin_firm_id = UUID(_decode(admin_token)["firm_id"])

    resp = await client.post(
        "/api/users/invite",
        json={"email": "invitee9@acme.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    invite_id = UUID(resp.json()["id"])

    invite = await get_invite(db_session, admin_firm_id, invite_id)
    assert invite is not None
    assert invite.firm_id == admin_firm_id


# --- expired / malformed token rejection ----------------------------------------


async def test_expired_access_token_rejected(client: AsyncClient) -> None:
    admin_token = await _register_firm(
        client, firm_name="Expiry Firm", email="admin10@acme.com", password=STRONG_PASSWORD
    )
    payload = _decode(admin_token)
    expired = _re_sign(
        {
            **payload,
            "iat": datetime.now(UTC) - timedelta(minutes=30),
            "exp": datetime.now(UTC) - timedelta(minutes=15),
        }
    )

    resp = await client.post(
        "/api/users/invite",
        json={"email": "x10@acme.com", "role": "preparer"},
        headers=_auth_headers(expired),
    )
    assert resp.status_code == 401


async def test_expired_refresh_token_rejected(client: AsyncClient) -> None:
    await _register_firm(
        client, firm_name="Expiry Refresh Firm", email="admin11@acme.com", password=STRONG_PASSWORD
    )
    refresh_cookie = client.cookies.get("refresh_token")
    assert refresh_cookie is not None
    payload = _decode(refresh_cookie)
    expired = _re_sign(
        {**payload, "iat": datetime.now(UTC) - timedelta(days=8), "exp": datetime.now(UTC) - timedelta(days=1)}
    )
    _replace_refresh_cookie(client, expired)

    resp = await client.post("/api/auth/refresh")
    assert resp.status_code == 401


async def test_refresh_token_cannot_be_used_as_access_token(client: AsyncClient) -> None:
    await _register_firm(
        client, firm_name="Token Type Firm", email="admin12@acme.com", password=STRONG_PASSWORD
    )
    refresh_cookie = client.cookies.get("refresh_token")
    assert refresh_cookie is not None

    resp = await client.post(
        "/api/users/invite",
        json={"email": "x12@acme.com", "role": "preparer"},
        headers=_auth_headers(refresh_cookie),
    )
    assert resp.status_code == 401


async def test_garbage_token_rejected(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/users/invite",
        json={"email": "x14@acme.com", "role": "preparer"},
        headers=_auth_headers("not.a.jwt"),
    )
    assert resp.status_code == 401


async def test_missing_token_rejected(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/users/invite", json={"email": "x15@acme.com", "role": "preparer"}
    )
    assert resp.status_code == 401


# --- refresh-token revocation ----------------------------------------------------


async def test_logout_rejects_old_refresh_token(client: AsyncClient) -> None:
    access_token = await _register_firm(
        client, firm_name="Logout Firm", email="logout1@acme.com", password=STRONG_PASSWORD
    )
    old_refresh = client.cookies.get("refresh_token")
    assert old_refresh is not None

    logout_resp = await client.post("/api/auth/logout", headers=_auth_headers(access_token))
    assert logout_resp.status_code == 200

    # the cookie jar's own copy was cleared by the Set-Cookie the response sent...
    resp_after_clear = await client.post("/api/auth/refresh")
    assert resp_after_clear.status_code == 401

    # ...and even if an attacker had captured the raw pre-logout token separately
    # (cookie theft, log leak, etc.), replaying it is rejected on its own merits:
    # its token_version claim no longer matches the user's current one.
    _replace_refresh_cookie(client, old_refresh)
    resp_replayed = await client.post("/api/auth/refresh")
    assert resp_replayed.status_code == 401


async def test_login_after_logout_gets_a_working_refresh_token(client: AsyncClient) -> None:
    """Logout must only invalidate PRIOR refresh tokens -- a fresh login afterward
    mints one against the new token_version and works normally."""
    access_token = await _register_firm(
        client, firm_name="Relogin Firm", email="relogin@acme.com", password=STRONG_PASSWORD
    )
    logout_resp = await client.post("/api/auth/logout", headers=_auth_headers(access_token))
    assert logout_resp.status_code == 200

    login_resp = await client.post(
        "/api/auth/login", json={"email": "relogin@acme.com", "password": STRONG_PASSWORD}
    )
    assert login_resp.status_code == 200

    resp = await client.post("/api/auth/refresh")
    assert resp.status_code == 200


async def test_admin_revoke_sessions_kills_target_users_refresh(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    admin_token = await _register_firm(
        client, firm_name="Revoke Firm", email="revoke-admin@acme.com", password=STRONG_PASSWORD
    )
    invite_resp = await client.post(
        "/api/users/invite",
        json={"email": "revoke-target@acme.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    accept_resp = await client.post(
        "/api/users/accept-invite",
        json={"token": invite_resp.json()["token"], "password": STRONG_PASSWORD},
    )
    target_access = accept_resp.json()["access_token"]
    target_user_id = _decode(target_access)["sub"]
    target_refresh = client.cookies.get("refresh_token")
    assert target_refresh is not None

    # sanity: the target's refresh token works before revocation
    _replace_refresh_cookie(client, target_refresh)
    pre_revoke = await client.post("/api/auth/refresh")
    assert pre_revoke.status_code == 200
    # /auth/refresh above rotated the cookie; recapture the still-valid (pre-revoke)
    # token issued just now so we replay a token minted before revocation, not after
    target_refresh = client.cookies.get("refresh_token")
    assert target_refresh is not None

    revoke_resp = await client.post(
        f"/api/users/{target_user_id}/revoke-sessions", headers=_auth_headers(admin_token)
    )
    assert revoke_resp.status_code == 200, revoke_resp.text

    _replace_refresh_cookie(client, target_refresh)
    resp = await client.post("/api/auth/refresh")
    assert resp.status_code == 401

    # the admin's own session is untouched -- revocation is targeted, not global
    still_admin = await client.post(
        "/api/users/invite",
        json={"email": "still-fine@acme.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    assert still_admin.status_code == 201


async def test_revoke_sessions_requires_admin_role(client: AsyncClient) -> None:
    admin_token = await _register_firm(
        client, firm_name="Revoke Role Firm", email="revoke-role-admin@acme.com", password=STRONG_PASSWORD
    )
    invite_resp = await client.post(
        "/api/users/invite",
        json={"email": "revoke-role-preparer@acme.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    accept_resp = await client.post(
        "/api/users/accept-invite",
        json={"token": invite_resp.json()["token"], "password": STRONG_PASSWORD},
    )
    preparer_token = accept_resp.json()["access_token"]
    preparer_id = _decode(preparer_token)["sub"]

    resp = await client.post(
        f"/api/users/{preparer_id}/revoke-sessions", headers=_auth_headers(preparer_token)
    )
    assert resp.status_code == 403


async def test_revoke_sessions_unknown_user_404(client: AsyncClient) -> None:
    admin_token = await _register_firm(
        client, firm_name="Revoke 404 Firm", email="revoke-404-admin@acme.com", password=STRONG_PASSWORD
    )
    resp = await client.post(
        f"/api/users/{uuid.uuid4()}/revoke-sessions", headers=_auth_headers(admin_token)
    )
    assert resp.status_code == 404


async def test_revoke_sessions_cannot_target_another_firms_user(client: AsyncClient) -> None:
    """A user_id that's real but belongs to a different firm must 404, not succeed
    -- proves the lookup is firm_id-scoped, not just existence-checked."""
    admin_a = await _register_firm(
        client, firm_name="Firm A Revoke", email="firma-revoke@acme.com", password=STRONG_PASSWORD
    )
    admin_b_token = await _register_firm(
        client, firm_name="Firm B Revoke", email="firmb-revoke@acme.com", password=STRONG_PASSWORD
    )
    admin_b_id = _decode(admin_b_token)["sub"]

    resp = await client.post(
        f"/api/users/{admin_b_id}/revoke-sessions", headers=_auth_headers(admin_a)
    )
    assert resp.status_code == 404


async def test_revoke_sessions_is_audit_logged(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    admin_token = await _register_firm(
        client, firm_name="Audit Revoke Firm", email="audit-revoke-admin@acme.com", password=STRONG_PASSWORD
    )
    admin_firm_id = UUID(_decode(admin_token)["firm_id"])
    invite_resp = await client.post(
        "/api/users/invite",
        json={"email": "audit-revoke-target@acme.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    accept_resp = await client.post(
        "/api/users/accept-invite",
        json={"token": invite_resp.json()["token"], "password": STRONG_PASSWORD},
    )
    target_id = UUID(_decode(accept_resp.json()["access_token"])["sub"])

    resp = await client.post(
        f"/api/users/{target_id}/revoke-sessions", headers=_auth_headers(admin_token)
    )
    assert resp.status_code == 200

    entries = await list_audit_log(db_session, admin_firm_id)
    revoke_entries = [e for e in entries if e.action == "revoke_sessions"]
    assert len(revoke_entries) == 1
    assert revoke_entries[0].entity_type == "user"
    assert revoke_entries[0].entity_id == target_id
    assert revoke_entries[0].user_id == UUID(_decode(admin_token)["sub"])

    target = await get_user(db_session, admin_firm_id, target_id)
    assert target is not None
    assert target.token_version == 1


async def test_access_token_still_valid_after_logout_until_expiry(client: AsyncClient) -> None:
    """Documented tradeoff (see CLAUDE.md Auth section): revocation invalidates
    refresh tokens immediately, but an access token minted before it keeps working
    until its own 15-minute expiry -- current_user never consults token_version."""
    access_token = await _register_firm(
        client, firm_name="Still Valid Firm", email="stillvalid@acme.com", password=STRONG_PASSWORD
    )

    logout_resp = await client.post("/api/auth/logout", headers=_auth_headers(access_token))
    assert logout_resp.status_code == 200

    resp = await client.post(
        "/api/users/invite",
        json={"email": "poststill@acme.com", "role": "preparer"},
        headers=_auth_headers(access_token),
    )
    assert resp.status_code == 201


async def test_access_token_still_valid_after_admin_revoke_until_expiry(
    client: AsyncClient,
) -> None:
    admin_token = await _register_firm(
        client, firm_name="Still Valid Revoke Firm", email="svr-admin@acme.com", password=STRONG_PASSWORD
    )
    invite_resp = await client.post(
        "/api/users/invite",
        json={"email": "svr-target@acme.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    accept_resp = await client.post(
        "/api/users/accept-invite",
        json={"token": invite_resp.json()["token"], "password": STRONG_PASSWORD},
    )
    target_access = accept_resp.json()["access_token"]
    target_id = _decode(target_access)["sub"]

    revoke_resp = await client.post(
        f"/api/users/{target_id}/revoke-sessions", headers=_auth_headers(admin_token)
    )
    assert revoke_resp.status_code == 200

    # the target's pre-revoke ACCESS token still authenticates -- only their
    # refresh token was invalidated.
    resp = await client.post(
        "/api/users/invite",
        json={"email": "svr-attempt@acme.com", "role": "preparer"},
        headers=_auth_headers(target_access),
    )
    # 403, not 401: the token is still accepted by current_user (proving it's
    # still valid), it's just that this preparer isn't allowed to invite anyone.
    assert resp.status_code == 403


# --- email case normalization ------------------------------------------------


async def test_register_stores_email_lowercase(client: AsyncClient, db_session: AsyncSession) -> None:
    token = await _register_firm(
        client, firm_name="Case Firm", email="Mixed.Case@Example.COM", password=STRONG_PASSWORD
    )
    claims = _decode(token)
    user = await get_user(db_session, UUID(claims["firm_id"]), UUID(claims["sub"]))
    assert user is not None
    assert user.email == "mixed.case@example.com"


async def test_register_rejects_email_differing_only_by_case(client: AsyncClient) -> None:
    await _register_firm(client, firm_name="First", email="dup@example.com", password=STRONG_PASSWORD)
    resp = await client.post(
        "/api/auth/register-firm",
        json={"firm_name": "Second", "admin_email": "DUP@Example.com", "admin_password": STRONG_PASSWORD},
    )
    assert resp.status_code == 409


async def test_login_is_case_insensitive_on_email(client: AsyncClient) -> None:
    await _register_firm(client, firm_name="Firm", email="login@example.com", password=STRONG_PASSWORD)
    resp = await client.post(
        "/api/auth/login", json={"email": "LOGIN@Example.com", "password": STRONG_PASSWORD}
    )
    assert resp.status_code == 200, resp.text


async def test_invite_stores_email_lowercase(client: AsyncClient, db_session: AsyncSession) -> None:
    admin_token = await _register_firm(
        client, firm_name="Firm", email="admin-case@example.com", password=STRONG_PASSWORD
    )
    resp = await client.post(
        "/api/users/invite",
        json={"email": "New.Hire@Example.com", "role": "preparer"},
        headers=_auth_headers(admin_token),
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["email"] == "new.hire@example.com"
    invite = await get_invite(
        db_session, UUID(_decode(admin_token)["firm_id"]), UUID(resp.json()["id"])
    )
    assert invite is not None
    assert invite.email == "new.hire@example.com"


# --- login timing: unknown email does the same argon2 work -------------------


async def test_login_unknown_email_still_runs_password_verification(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.services.auth as auth_service

    calls: list[str] = []
    real_verify = auth_service.verify_password

    def spy(password: str, password_hash: str) -> bool:
        calls.append(password_hash)
        return real_verify(password, password_hash)

    monkeypatch.setattr(auth_service, "verify_password", spy)
    resp = await client.post(
        "/api/auth/login", json={"email": "nobody@example.com", "password": STRONG_PASSWORD}
    )
    assert resp.status_code == 401
    assert resp.json()["detail"] == "invalid email or password"
    # One real argon2 verification ran, against a genuine argon2 hash.
    assert len(calls) == 1
    assert calls[0].startswith("$argon2")


# --- team listing and signup switch ------------------------------------------


async def test_list_users_returns_only_own_firm(client: AsyncClient) -> None:
    token_a = await _register_firm(client, firm_name="A", email="a-admin@example.com", password=STRONG_PASSWORD)
    await _register_firm(client, firm_name="B", email="b-admin@example.com", password=STRONG_PASSWORD)
    resp = await client.get("/api/users", headers=_auth_headers(token_a))
    assert resp.status_code == 200
    assert [u["email"] for u in resp.json()] == ["a-admin@example.com"]
    assert set(resp.json()[0]) == {"id", "email", "role", "disabled_at"}


async def test_list_users_requires_auth(client: AsyncClient) -> None:
    assert (await client.get("/api/users")).status_code == 401


async def test_register_firm_blocked_when_signup_disabled(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "allow_signup", False)
    resp = await client.post(
        "/api/auth/register-firm",
        json={"firm_name": "X", "admin_email": "x@example.com", "admin_password": STRONG_PASSWORD},
    )
    assert resp.status_code == 403


async def test_me_returns_identity_and_firm_name(client: AsyncClient) -> None:
    token = await _register_firm(client, firm_name="Rivera CPA", email="me@example.com", password=STRONG_PASSWORD)
    resp = await client.get("/api/auth/me", headers=_auth_headers(token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "me@example.com"
    assert body["firm_name"] == "Rivera CPA"
    assert body["role"] == "admin"
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_validation_errors_never_echo_passwords(client) -> None:
    """422 bodies carry the rejected input by default; for auth payloads that's a
    password (security review L5)."""
    secret = "short7!"
    resp = await client.post(
        "/api/auth/register-firm",
        json={"firm_name": "F", "admin_email": "a@example.com", "admin_password": secret},
    )
    assert resp.status_code == 422
    assert secret not in resp.text
    resp = await client.post("/api/auth/login", json={"email": "nope", "password": secret})
    assert resp.status_code == 422
    assert secret not in resp.text


async def test_login_locks_after_repeated_failures(client, monkeypatch) -> None:
    from app.services import login_throttle

    monkeypatch.setattr(login_throttle, "MAX_FAILURES", 3)
    await register_firm(client, email="lock@example.com")
    bad = {"email": "lock@example.com", "password": "wrong-password"}
    for _ in range(3):
        assert (await client.post("/api/auth/login", json=bad)).status_code == 401
    good = {"email": "lock@example.com", "password": "correct horse battery staple"}
    resp = await client.post("/api/auth/login", json=good)
    assert resp.status_code == 429
    assert int(resp.headers["retry-after"]) > 0
    # Unknown emails lock the same way, so a 429 doesn't reveal registration.
    ghost = {"email": "ghost@example.com", "password": "x"}
    for _ in range(3):
        assert (await client.post("/api/auth/login", json=ghost)).status_code == 401
    assert (await client.post("/api/auth/login", json=ghost)).status_code == 429


async def test_successful_login_clears_failures(client, monkeypatch) -> None:
    from app.services import login_throttle

    monkeypatch.setattr(login_throttle, "MAX_FAILURES", 3)
    await register_firm(client, email="ok@example.com")
    bad = {"email": "ok@example.com", "password": "wrong-password"}
    good = {"email": "ok@example.com", "password": "correct horse battery staple"}
    for _ in range(2):
        await client.post("/api/auth/login", json=bad)
    assert (await client.post("/api/auth/login", json=good)).status_code == 200
    for _ in range(2):
        await client.post("/api/auth/login", json=bad)
    assert (await client.post("/api/auth/login", json=good)).status_code == 200
