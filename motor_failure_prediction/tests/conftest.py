"""
Shared pytest fixtures for the backend test suite.

The app under test is a module-level singleton (app.py does
`app = create_app()` at import time, and create_app() eagerly loads the
ML model and the database connection manager), so tests can't just spin
up a fresh app per test the way a typical Flask factory setup would.
Instead this fixture:

1. Builds a throwaway working directory and chdirs into it, *before*
   importing anything from the backend, so every relative path the app
   uses (motors.db, motor_model_multi.keras, scaler.pkl, ...) resolves
   inside it instead of touching the real project files.
2. Sets the environment variables the app reads at import time
   (APP_ENV, MOTOR_API_KEY, ...), so production-only checks are skipped
   and auth has a known, non-empty API key to test against.
3. Runs database_setup.create_database() to build the schema (and seed
   sample motors) in that throwaway directory.
4. Imports app.py exactly once per test session. Since the real trained
   model files won't exist in the throwaway directory, ml_manager falls
   back to its heuristic prediction mode automatically -- this is the
   same fallback path production uses if the model fails to load, so
   exercising it here is a reasonable proxy and needs no real model file.
"""

import os
import sys

import pytest

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

TEST_API_KEY = "test-api-key-for-ci-0123456789"


@pytest.fixture(scope="session")
def flask_app(tmp_path_factory):
    work_dir = tmp_path_factory.mktemp("backend_test_run")
    original_cwd = os.getcwd()
    os.chdir(work_dir)

    os.environ["APP_ENV"] = "development"
    os.environ["MOTOR_API_KEY"] = TEST_API_KEY
    os.environ["CORS_ALLOWED_ORIGINS"] = "*"
    os.environ["ALERT_EMAIL_ENABLED"] = "false"
    os.environ["DEV_OTP_IN_RESPONSE"] = "true"
    os.environ["BASELINE_DATA_ENABLED"] = "false"
    os.environ["LOG_TO_STDOUT"] = "false"
    os.environ["SMTP_HOST"] = ""
    os.environ["SMTP_USER"] = ""
    os.environ["SMTP_PASSWORD"] = ""

    import database_setup
    assert database_setup.create_database(), "failed to set up the test database"

    import app as app_module

    yield app_module.app

    os.chdir(original_cwd)


@pytest.fixture()
def client(flask_app):
    return flask_app.test_client()


@pytest.fixture()
def api_headers():
    return {"X-API-Key": TEST_API_KEY, "Content-Type": "application/json"}
