"""Integration tests for /health, /ready, and /openapi.json."""

from openapi_spec_validator import validate


def test_health_check_returns_ok(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "ok"


def test_readiness_check_reports_database_and_model_state(client):
    resp = client.get("/ready")
    body = resp.get_json()
    # No trained model artifacts exist in the throwaway test environment, so
    # the app is expected to be in its documented heuristic fallback mode --
    # that still counts as "ready to serve", just not "ready" in the fully
    # trained sense, which is exactly what /ready should report.
    assert resp.status_code in (200, 503)
    assert body["checks"]["database"]["ok"] is True
    assert body["checks"]["model"]["fallback_active"] is True


def test_openapi_spec_lists_core_paths(client):
    resp = client.get("/openapi.json")
    assert resp.status_code == 200
    spec = resp.get_json()
    assert spec["openapi"].startswith("3.")
    for path in ("/health", "/motors", "/alerts", "/auth/login"):
        assert path in spec["paths"]


def test_openapi_spec_is_a_valid_document(client):
    # Catches YAML authoring mistakes (e.g. an unquoted comma inside a flow
    # mapping silently turning one key into two) that a path-listing check
    # like test_openapi_spec_lists_core_paths can't see, since those still
    # produce valid-looking JSON with the path present.
    spec = client.get("/openapi.json").get_json()
    validate(spec)


def test_openapi_spec_has_real_request_response_schemas(client):
    spec = client.get("/openapi.json").get_json()
    create_motor = spec["paths"]["/motors"]["post"]
    request_schema = create_motor["requestBody"]["content"]["application/json"]["schema"]
    request_schema_name = request_schema["$ref"].rsplit("/", 1)[-1]
    assert "motor_id" in spec["components"]["schemas"][request_schema_name]["properties"]

    response_schema = create_motor["responses"]["201"]["content"]["application/json"]["schema"]
    assert "properties" in response_schema


def test_openapi_yaml_route_serves_the_raw_file(client):
    resp = client.get("/openapi.yaml")
    assert resp.status_code == 200
    assert b"openapi: 3.0.3" in resp.data
