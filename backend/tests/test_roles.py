import pytest

from app.models import Role
from tests.conftest import TEST_PASSWORD

PRODUCT_BODY = {"sku": "NEW-1", "name": "New", "unit_price": "3.00", "unit_cost": "1.20"}
SUPPLIER_BODY = {"name": "Acme", "avg_lead_time_days": 5, "lead_time_std_days": 1}

# (method, path template, json body); {pid} / {sid} / {uid} are filled in per test.
MANAGER_ONLY = [
    ("post", "/api/products", PRODUCT_BODY),
    ("patch", "/api/products/{pid}", {"name": "Renamed"}),
    ("post", "/api/products/{pid}/deactivate", None),
    ("post", "/api/products/{pid}/activate", None),
    ("post", "/api/products/{pid}/adjustments", {"change": 1, "note": "Found one"}),
    ("get", "/api/suppliers", None),
    ("post", "/api/suppliers", SUPPLIER_BODY),
    ("get", "/api/suppliers/{sid}", None),
    ("patch", "/api/suppliers/{sid}", {"name": "Renamed"}),
    ("delete", "/api/suppliers/{sid}", None),
    ("post", "/api/categories", {"name": "Toys"}),
]

OWNER_ONLY = [
    ("get", "/api/users", None),
    ("patch", "/api/users/{uid}", {"role": "OWNER"}),
    ("post", "/api/auth/register", {"name": "X", "email": "x@example.com", "password": "password123"}),
]

EVERYONE = [
    ("get", "/api/products", None),
    ("get", "/api/products/{pid}", None),
    ("get", "/api/products/{pid}/movements", None),
    ("get", "/api/categories", None),
    ("get", "/api/simulation/clock", None),
    ("get", "/api/auth/me", None),
]


@pytest.fixture
def world(db, make_user, make_product):
    from app.models import Supplier

    owner = make_user(Role.OWNER)
    supplier = Supplier(name="Existing", avg_lead_time_days=3, lead_time_std_days=1)
    db.add(supplier)
    db.commit()
    product = make_product(stock=5)
    return {
        "owner": owner,
        "manager": make_user(Role.INVENTORY_MANAGER),
        "staff": make_user(Role.SALES_STAFF),
        "pid": product.id,
        "sid": supplier.id,
    }


def call(client, world, user, method, path, body):
    url = path.format(pid=world["pid"], sid=world["sid"], uid=world["staff"].id)
    from tests.conftest import auth_headers

    return client.request(method.upper(), url, json=body, headers=auth_headers(user))


@pytest.mark.parametrize("method,path,body", MANAGER_ONLY + OWNER_ONLY)
def test_sales_staff_is_forbidden(client, world, method, path, body):
    resp = call(client, world, world["staff"], method, path, body)
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "forbidden"


@pytest.mark.parametrize("method,path,body", OWNER_ONLY)
def test_inventory_manager_is_forbidden_from_owner_endpoints(client, world, method, path, body):
    resp = call(client, world, world["manager"], method, path, body)
    assert resp.status_code == 403, resp.text


@pytest.mark.parametrize("method,path,body", MANAGER_ONLY)
def test_inventory_manager_can_use_manager_endpoints(client, world, method, path, body):
    resp = call(client, world, world["manager"], method, path, body)
    assert resp.status_code in (200, 201, 204), resp.text


@pytest.mark.parametrize("method,path,body", EVERYONE)
@pytest.mark.parametrize("who", ["owner", "manager", "staff"])
def test_everyone_can_read(client, world, who, method, path, body):
    resp = call(client, world, world[who], method, path, body)
    assert resp.status_code == 200, resp.text


@pytest.mark.parametrize("method,path,body", MANAGER_ONLY + OWNER_ONLY + EVERYONE)
def test_anonymous_requests_are_rejected(client, world, method, path, body):
    url = path.format(pid=world["pid"], sid=world["sid"], uid=world["staff"].id)
    resp = client.request(method.upper(), url, json=body)
    assert resp.status_code == 401, resp.text


# ---------- user management (OWNER) ----------


def test_owner_can_change_role_and_deactivate(client, world, headers_for):
    owner, staff = world["owner"], world["staff"]
    resp = client.patch(f"/api/users/{staff.id}", json={"role": "INVENTORY_MANAGER"}, headers=headers_for(owner))
    assert resp.status_code == 200 and resp.json()["role"] == "INVENTORY_MANAGER"

    resp = client.patch(f"/api/users/{staff.id}", json={"is_active": False}, headers=headers_for(owner))
    assert resp.status_code == 200 and resp.json()["is_active"] is False

    login = client.post("/api/auth/login", json={"email": staff.email, "password": TEST_PASSWORD})
    assert login.status_code == 401


def test_last_owner_cannot_be_demoted_or_deactivated(client, world, headers_for):
    owner = world["owner"]
    for change in ({"role": "SALES_STAFF"}, {"is_active": False}):
        resp = client.patch(f"/api/users/{owner.id}", json=change, headers=headers_for(owner))
        assert resp.status_code == 409, resp.text
        assert resp.json()["error"]["code"] == "last_owner"


def test_owner_can_step_down_when_another_owner_exists(client, world, make_user, headers_for):
    owner = world["owner"]
    make_user(Role.OWNER)
    resp = client.patch(f"/api/users/{owner.id}", json={"role": "INVENTORY_MANAGER"}, headers=headers_for(owner))
    assert resp.status_code == 200
    assert resp.json()["role"] == "INVENTORY_MANAGER"
