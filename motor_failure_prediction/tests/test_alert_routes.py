"""
Integration tests for alert listing and acknowledgment.

There's no public endpoint to create an alert directly (alerts are
normally produced by the prediction/alerting pipeline), so these tests
insert a row straight into the `alerts` table to set up fixtures, then
exercise the real GET/ack endpoints against it.
"""


def _insert_test_alert(motor_id: str, severity: str = "Critical") -> int:
    # Imported lazily: safe only after the flask_app fixture has already
    # chdir'd into the test working directory and built the schema there.
    from config import now_iso
    from models.database import db_manager

    db_manager.execute_update(
        "INSERT INTO alerts (motor_id, timestamp, severity, message) VALUES (?, ?, ?, ?)",
        (motor_id, now_iso(), severity, "Test alert"),
    )
    row = db_manager.execute_query(
        "SELECT alert_id FROM alerts WHERE motor_id = ? ORDER BY alert_id DESC LIMIT 1",
        (motor_id,),
        fetch_one=True,
    )
    return row[0]


def test_list_alerts_requires_auth(client):
    resp = client.get("/alerts")
    assert resp.status_code == 401


def test_list_alerts_returns_seeded_alert(client, api_headers, flask_app):
    alert_id = _insert_test_alert("Motor-PLT-01", severity="Critical")

    resp = client.get("/alerts?severity=Critical", headers=api_headers)
    assert resp.status_code == 200
    body = resp.get_json()
    assert any(a["alert_id"] == alert_id for a in body["alerts"])


def test_acknowledge_alert(client, api_headers, flask_app):
    alert_id = _insert_test_alert("Motor-PLT-02", severity="Warning")

    resp = client.post(f"/alerts/{alert_id}/ack", headers=api_headers)
    assert resp.status_code == 200

    listed = client.get("/alerts?acknowledged=true", headers=api_headers).get_json()
    assert any(a["alert_id"] == alert_id for a in listed["alerts"])


def test_acknowledge_nonexistent_alert_is_404(client, api_headers):
    resp = client.post("/alerts/999999999/ack", headers=api_headers)
    assert resp.status_code == 404


def test_batch_acknowledge_alerts(client, api_headers, flask_app):
    alert_id_1 = _insert_test_alert("Motor-PLT-03", severity="Degrading")
    alert_id_2 = _insert_test_alert("Motor-PLT-03", severity="Degrading")

    resp = client.post(
        "/alerts/batch/ack",
        headers=api_headers,
        json={"alert_ids": [alert_id_1, alert_id_2]},
    )
    assert resp.status_code == 200
    assert resp.get_json()["acknowledged_count"] == 2


def test_batch_acknowledge_rejects_non_integer_ids(client, api_headers):
    resp = client.post(
        "/alerts/batch/ack",
        headers=api_headers,
        json={"alert_ids": ["not-an-id"]},
    )
    assert resp.status_code == 400
