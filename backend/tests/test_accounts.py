from hyb.security import decrypt, encrypt, is_public_ip, verify_password

from .conftest import PASSWORD, make_client, register


async def test_first_user_is_admin_then_registration_closes(app):
    c = await register(app, "a@example.com")
    assert (await c.get("/me")).json()["role"] == "admin"
    r = await make_client(app).post("/auth/register", json={"email": "b@example.com", "password": PASSWORD})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "registration_closed")


async def test_login_logout(app, admin):
    c = make_client(app)
    assert (await c.get("/me")).status_code == 401
    assert (await c.post("/auth/login", json={"email": "admin@example.com", "password": "wrong"})).status_code == 401
    r = await c.post("/auth/login", json={"email": "ADMIN@example.com", "password": PASSWORD})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    token = c.cookies["hyb_session"]
    assert (await c.post("/auth/logout")).status_code == 204
    # The token itself is dead, not only the cookie.
    assert (await make_client(app).get("/me", headers={"authorization": f"Bearer {token}"})).status_code == 401


async def test_csrf_header_is_required(app, admin):
    r = await admin.post("/conversations", json={}, headers={"x-hyb-client": ""})
    assert r.status_code == 201  # present but empty still proves a same-origin or permitted caller
    del admin.headers["x-hyb-client"]
    r = await admin.post("/conversations", json={})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "csrf")


async def test_password_change_ends_other_sessions(app, admin):
    c = make_client(app)
    await c.post("/auth/login", json={"email": "admin@example.com", "password": PASSWORD})
    assert (await admin.post("/me/password", json={"current": PASSWORD, "new": "another long password"})).status_code == 204
    assert (await c.get("/me")).status_code == 401
    assert (await admin.get("/me")).status_code == 200


async def test_validation_errors_do_not_echo_passwords(app):
    r = await make_client(app).post("/auth/register", json={"email": "x@example.com", "password": "short-pw"})
    assert r.status_code == 422 and "short-pw" not in r.text


async def test_admin_routes_need_admin(admin, other):
    for path in ("/admin/users", "/admin/system", "/admin/audit"):
        assert (await other.get(path)).status_code == 403
        assert (await admin.get(path)).status_code == 200


async def test_deactivated_user_is_signed_out(admin, other):
    uid = (await other.get("/me")).json()["id"]
    assert (await admin.patch(f"/admin/users/{uid}", json={"is_active": False})).status_code == 204
    assert (await other.get("/me")).status_code == 401


async def test_auth_rate_limit(app, admin):
    from hyb.config import get_settings
    get_settings().auth_rate_limit_per_minute = 3
    try:
        codes = [(await make_client(app).post("/auth/login", json={"email": "z@example.com", "password": "x"})).status_code for _ in range(8)]
    finally:
        get_settings().auth_rate_limit_per_minute = 1000
    assert 429 in codes


def test_crypto():
    assert decrypt(encrypt("sk-1")) == "sk-1" and "sk-1" not in encrypt("sk-1")
    assert verify_password(None, "x") is False
    for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1", "0.0.0.0", "100.64.0.1"):
        assert not is_public_ip(ip), ip
    assert is_public_ip("1.1.1.1")


async def test_account_deletion_removes_everything(app, admin, other):
    from sqlalchemy import text

    from hyb.db import session
    from hyb.storage import file_dir
    f = await other.upload("note.txt", b"private text")
    uid = (await other.get("/me")).json()["id"]
    assert file_dir(uid, f["id"]).exists()
    assert (await other.post("/me/delete", json={"password": "nope"})).status_code == 403
    assert (await other.post("/me/delete", json={"password": PASSWORD})).status_code == 204
    assert not file_dir(uid, f["id"]).parent.exists()
    async with session() as db:
        assert await db.scalar(text("select count(*) from files")) == 0
