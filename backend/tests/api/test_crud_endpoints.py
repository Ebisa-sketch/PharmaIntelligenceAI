import pytest
from fastapi.testclient import TestClient


def test_users_roles_and_crud(client: TestClient, admin_token_headers: dict):
    # 1. List roles
    res = client.get("/api/v1/users/roles", headers=admin_token_headers)
    assert res.status_code == 200
    roles = res.json()
    assert len(roles) > 0
    role_names = [r["name"] for r in roles]
    assert "admin" in role_names or "pharmacist" in role_names

    # 2. Create user
    new_user_payload = {
        "email": "test_crud_nurse@pharmaintelligence.et",
        "full_name": "Test CRUD Nurse",
        "password": "SecurePassword123!",
        "role": "pharmacist",
        "facility_id": 1,
    }
    create_res = client.post("/api/v1/users/", json=new_user_payload, headers=admin_token_headers)
    assert create_res.status_code == 201
    created_user = create_res.json()
    user_id = created_user["id"]
    assert created_user["email"] == new_user_payload["email"]

    # 3. Update user
    update_payload = {"full_name": "Updated CRUD Nurse"}
    update_res = client.put(f"/api/v1/users/{user_id}", json=update_payload, headers=admin_token_headers)
    assert update_res.status_code == 200
    assert update_res.json()["full_name"] == "Updated CRUD Nurse"

    # 4. Deactivate (Delete) user
    del_res = client.delete(f"/api/v1/users/{user_id}", headers=admin_token_headers)
    assert del_res.status_code == 200
    assert del_res.json()["status"] == "success"


def test_facilities_update(client: TestClient, admin_token_headers: dict):
    # Fetch facility 1
    get_res = client.get("/api/v1/facilities/1", headers=admin_token_headers)
    assert get_res.status_code == 200
    fac = get_res.json()

    # Update facility storage capacity
    update_payload = {"storage_capacity_m3": 1500.0}
    put_res = client.put("/api/v1/facilities/1", json=update_payload, headers=admin_token_headers)
    assert put_res.status_code == 200
    assert put_res.json()["storage_capacity_m3"] == 1500.0


def test_medicines_update(client: TestClient, admin_token_headers: dict):
    # Fetch medicine 1
    get_res = client.get("/api/v1/medicines/1", headers=admin_token_headers)
    assert get_res.status_code == 200

    # Update medicine lead time
    update_payload = {"lead_time_days": 45}
    put_res = client.put("/api/v1/medicines/1", json=update_payload, headers=admin_token_headers)
    assert put_res.status_code == 200
    assert put_res.json()["lead_time_days"] == 45


def test_batches_crud(client: TestClient, admin_token_headers: dict):
    # List batches
    list_res = client.get("/api/v1/batches/", headers=admin_token_headers)
    assert list_res.status_code == 200
    batches = list_res.json()
    assert len(batches) > 0

    batch_id = batches[0]["id"]
    # Update batch
    update_payload = {"unit_cost_etb": 75.5}
    put_res = client.put(f"/api/v1/batches/{batch_id}", json=update_payload, headers=admin_token_headers)
    assert put_res.status_code == 200
    assert put_res.json()["unit_cost_etb"] == 75.5
