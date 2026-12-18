"""Admin deactivation: users.disabled_at locks a user out immediately."""

from app.repos.audit_log import list_audit_log
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import AuthedUser, register_firm
from tests.intake_helpers import PASSWORD, make_preparer


async def _email(client: AsyncClient, admin: AuthedUser, user_id) -> str:
    users = (await client.get("/api/users", headers=admin.headers)).json()
    return next(u["email"] for u in users if u["id"] == str(user_id))


async def test_deactivated_user_is_locked_out_everywhere(
    client: AsyncClient, db_session: AsyncSession, admin: AuthedUser
) -> None:
    prep = await make_preparer(client, admin)
    refresh = client.cookies.get("refresh_token")
    email = await _email(client, admin, prep.user_id)
    assert (await client.get("/api/clients", headers=prep.headers)).status_code == 200

    resp = await client.post(f"/api/users/{prep.user_id}/deactivate", headers=admin.headers)
    assert resp.status_code == 200, resp.text
    assert resp.json()["disabled_at"] is not None

    # The still-unexpired access token dies on its next request...
    assert (await client.get("/api/clients", headers=prep.headers)).status_code == 401
    # ...the refresh cookie is rejected...
    client.cookies.clear()
    client.cookies.set("refresh_token", refresh, path="/api/auth/refresh")
    assert (await client.post("/api/auth/refresh")).status_code == 401
    # ...and the right password no longer logs in (same message as a wrong one).
    resp = await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 401
    assert resp.json()["detail"] == "invalid email or password"

    users = (await client.get("/api/users", headers=admin.headers)).json()
    assert next(u for u in users if u["id"] == str(prep.user_id))["disabled_at"]

    resp = await client.post(f"/api/users/{prep.user_id}/reactivate", headers=admin.headers)
    assert resp.status_code == 200
    assert resp.json()["disabled_at"] is None
    resp = await client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert resp.status_code == 200

    actions = [
        e.action
        for e in await list_audit_log(db_session, admin.firm_id)
        if e.entity_id == prep.user_id
    ]
    assert actions == ["deactivate_user", "reactivate_user"]


async def test_deactivate_rules(client: AsyncClient, admin: AuthedUser) -> None:
    prep = await make_preparer(client, admin)
    # Admin only.
    resp = await client.post(f"/api/users/{admin.user_id}/deactivate", headers=prep.headers)
    assert resp.status_code == 403
    # Never yourself (so a firm can't lose its last admin this way).
    resp = await client.post(f"/api/users/{admin.user_id}/deactivate", headers=admin.headers)
    assert resp.status_code == 409
    # Another firm's user is simply not found.
    other = await register_firm(client, firm_name="Other Firm")
    resp = await client.post(f"/api/users/{other.user_id}/deactivate", headers=admin.headers)
    assert resp.status_code == 404
    resp = await client.post(f"/api/users/{other.user_id}/reactivate", headers=admin.headers)
    assert resp.status_code == 404
    # Idempotent.
    for _ in range(2):
        resp = await client.post(f"/api/users/{prep.user_id}/deactivate", headers=admin.headers)
        assert resp.status_code == 200
