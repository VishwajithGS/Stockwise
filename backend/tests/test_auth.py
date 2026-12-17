from datetime import datetime, timedelta, timezone

import jwt

from app.core.config import settings
from app.models import Role
from tests.conftest import TEST_PASSWORD


def register(client, headers=None, **overrides):
    body = {"name": "Alice", "email": "alice@example.com", "password": "password123"} | overrides
    return client.post("/api/auth/register", json=body, headers=headers or {})


def assert_error(resp, status, code):
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]


# ---------- registration ----------


def test_setup_status_flips_after_first_user(client):
    assert client.get("/api/auth/setup-status").json() == {"needs_setup": True}
    assert register(client).status_code == 201
    assert client.get("/api/auth/setup-status").json() == {"needs_setup": False}


def test_first_user_becomes_owner_even_if_another_role_is_requested(client):
    resp = register(client, role="SALES_STAFF")
    assert resp.status_code == 201
    body = resp.json()
    assert body["role"] == "OWNER"
    assert body["email"] == "alice@example.com"
    assert "password" not in body and "password_hash" not in body


def test_register_without_login_fails_once_a_user_exists(client, make_user):
    make_user(Role.OWNER)
    assert_error(register(client, email="bob@example.com"), 401, "unauthorized")


def test_owner_can_register_users_with_a_role(client, make_user, headers_for):
    owner = make_user(Role.OWNER)
    resp = register(
        client, headers_for(owner), email="manager@example.com", role="INVENTORY_MANAGER"
    )
    assert resp.status_code == 201
    assert resp.json()["role"] == "INVENTORY_MANAGER"


def test_owner_registration_defaults_to_sales_staff(client, make_user, headers_for):
    owner = make_user(Role.OWNER)
    resp = register(client, headers_for(owner), email="staff@example.com")
    assert resp.json()["role"] == "SALES_STAFF"


def test_non_owner_cannot_register_users(client, make_user, headers_for):
    make_user(Role.OWNER)
    manager = make_user(Role.INVENTORY_MANAGER)
    assert_error(register(client, headers_for(manager), email="x@example.com"), 403, "forbidden")


def test_duplicate_email_is_rejected_case_insensitively(client, make_user, headers_for):
    owner = make_user(Role.OWNER, email="boss@example.com")
    assert_error(register(client, headers_for(owner), email="BOSS@example.com"), 409, "email_taken")


def test_weak_password_is_a_validation_error(client):
    resp = register(client, password="short")
    assert_error(resp, 422, "validation_error")
    assert any(d["field"] == "password" for d in resp.json()["error"]["details"])


# ---------- login ----------


def test_login_returns_token_and_me_works(client, make_user):
    user = make_user(Role.INVENTORY_MANAGER, email="im@example.com")
    resp = client.post("/api/auth/login", json={"email": "IM@example.com", "password": TEST_PASSWORD})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["token_type"] == "bearer"
    assert body["expires_in"] == settings.JWT_EXPIRE_MINUTES * 60
    assert body["user"]["id"] == user.id

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200
    assert me.json()["role"] == "INVENTORY_MANAGER"


def test_login_with_wrong_password_fails(client, make_user):
    make_user(email="a@example.com")
    resp = client.post("/api/auth/login", json={"email": "a@example.com", "password": "wrong-password"})
    assert_error(resp, 401, "unauthorized")


def test_login_with_unknown_email_gives_same_error(client):
    resp = client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "whatever1"})
    assert_error(resp, 401, "unauthorized")
    assert resp.json()["error"]["message"] == "Invalid email or password."


def test_inactive_user_cannot_log_in(client, make_user):
    make_user(email="gone@example.com", is_active=False)
    resp = client.post("/api/auth/login", json={"email": "gone@example.com", "password": TEST_PASSWORD})
    assert_error(resp, 401, "account_inactive")


# ---------- tokens ----------


def test_me_requires_a_token(client):
    assert_error(client.get("/api/auth/me"), 401, "unauthorized")


def test_garbage_token_is_rejected(client):
    assert_error(client.get("/api/auth/me", headers={"Authorization": "Bearer nope"}), 401, "unauthorized")


def test_expired_token_is_rejected(client, make_user):
    user = make_user()
    past = datetime.now(timezone.utc) - timedelta(minutes=5)
    token = jwt.encode(
        {"sub": str(user.id), "role": user.role.value, "iat": past - timedelta(hours=1), "exp": past},
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    resp = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert_error(resp, 401, "unauthorized")
    assert "expired" in resp.json()["error"]["message"]


def test_token_of_deactivated_user_stops_working(client, db, make_user, headers_for):
    user = make_user()
    headers = headers_for(user)
    assert client.get("/api/auth/me", headers=headers).status_code == 200
    user.is_active = False
    db.commit()
    assert_error(client.get("/api/auth/me", headers=headers), 401, "unauthorized")


def test_token_expiry_follows_setting(client, make_user, monkeypatch):
    monkeypatch.setattr(settings, "JWT_EXPIRE_MINUTES", 15)
    make_user(email="t@example.com")
    body = client.post("/api/auth/login", json={"email": "t@example.com", "password": TEST_PASSWORD}).json()
    claims = jwt.decode(body["access_token"], settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
    assert body["expires_in"] == 15 * 60
    assert claims["exp"] - claims["iat"] == 15 * 60
