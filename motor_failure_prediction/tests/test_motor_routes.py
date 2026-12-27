"""Integration tests for motor CRUD endpoints. database_setup.create_database()
seeds 9 sample motors (Motor-PLT-01..09), which these tests rely on existing."""

import uuid


def _unique_motor_id():
    return f"Motor-TEST-{uuid.uuid4().hex[:8]}"


def test_list_motors_requires_auth(client):
    resp = client.get("/motors")
    assert resp.status_code == 401


def test_list_motors_includes_seeded_sample_motors(client, api_headers):
    resp = client.get("/motors", headers=api_headers)
    assert resp.status_code == 200
    body = resp.get_json()
    motor_ids = {m["motor_id"] for m in body["motors"]}
    assert "Motor-PLT-01" in motor_ids
    assert body["count"] >= 9


def test_create_motor(client, api_headers):
    motor_id = _unique_motor_id()
    resp = client.post(
        "/motors",
        headers=api_headers,
        json={"motor_id": motor_id, "motor_type": "AC Induction", "location": "Test Rig"},
    )
    assert resp.status_code == 201
    body = resp.get_json()["motor"]
    assert body["motor_id"] == motor_id
    assert body["status"] == "Optimal"
    assert body["active"] == 1


def test_create_motor_rejects_duplicate_id(client, api_headers):
    motor_id = _unique_motor_id()
    payload = {"motor_id": motor_id, "motor_type": "AC Induction"}
    first = client.post("/motors", headers=api_headers, json=payload)
    assert first.status_code == 201

    second = client.post("/motors", headers=api_headers, json=payload)
    assert second.status_code == 409


def test_create_motor_rejects_missing_motor_type(client, api_headers):
    resp = client.post(
        "/motors",
        headers=api_headers,
        json={"motor_id": _unique_motor_id()},
    )
    assert resp.status_code == 400


def test_get_motor_details(client, api_headers):
    resp = client.get("/motors/Motor-PLT-01", headers=api_headers)
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["motor_id"] == "Motor-PLT-01"
    assert body["status"] in ("Optimal", "Degrading", "Critical")


def test_get_nonexistent_motor_is_404(client, api_headers):
    resp = client.get(f"/motors/{_unique_motor_id()}", headers=api_headers)
    assert resp.status_code == 404


def test_deactivate_then_reactivate_motor(client, api_headers):
    motor_id = _unique_motor_id()
    client.post("/motors", headers=api_headers, json={"motor_id": motor_id, "motor_type": "Servo Motor"})

    deactivate_resp = client.delete(f"/motors/{motor_id}", headers=api_headers)
    assert deactivate_resp.status_code == 200
    assert deactivate_resp.get_json()["action"] == "deactivated"

    listed = client.get("/motors", headers=api_headers).get_json()
    assert motor_id not in {m["motor_id"] for m in listed["motors"]}

    reactivate_resp = client.post(f"/motors/{motor_id}/reactivate", headers=api_headers)
    assert reactivate_resp.status_code == 200

    listed_again = client.get("/motors", headers=api_headers).get_json()
    assert motor_id in {m["motor_id"] for m in listed_again["motors"]}


def test_reactivate_nonexistent_motor_is_404(client, api_headers):
    resp = client.post(f"/motors/{_unique_motor_id()}/reactivate", headers=api_headers)
    assert resp.status_code == 404
