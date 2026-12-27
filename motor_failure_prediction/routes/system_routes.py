"""
System routes for metadata and API documentation.
Serves the hand-maintained OpenAPI spec (openapi.yaml) for frontend/API
tooling and interactive docs (Swagger UI, Postman, etc).
"""

import os

import yaml
from flask import Blueprint, jsonify, send_file

from config import APP_ENV, now_iso
from models.database import db_manager
from models.ml_model import ml_manager
from services.bootstrap_service import seed_demo_showcase_data
from routes.decorators import api_key_required


system_bp = Blueprint('system', __name__)

_OPENAPI_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'openapi.yaml')
_openapi_spec_cache = None


def _load_openapi_spec():
    """Parse openapi.yaml once per process; the file doesn't change at runtime."""
    global _openapi_spec_cache
    if _openapi_spec_cache is None:
        with open(_OPENAPI_PATH, 'r') as f:
            _openapi_spec_cache = yaml.safe_load(f)
    return _openapi_spec_cache


@system_bp.route('/health', methods=['GET'])
def health_check():
    """Liveness probe endpoint."""
    return jsonify({'status': 'ok', 'env': APP_ENV}), 200


@system_bp.route('/ready', methods=['GET'])
def readiness_check():
    """Readiness probe endpoint with dependency checks."""
    db_ok = True
    db_error = None
    try:
        db_manager.execute_query("SELECT 1", fetch_one=True)
    except Exception as exc:
        db_ok = False
        db_error = str(exc)

    runtime_state = ml_manager.get_runtime_state()
    ml_ok = runtime_state['ready']

    ready = db_ok and ml_ok
    if db_ok and runtime_state['trained_model_loaded']:
        status = 'ready'
    elif db_ok and ml_ok:
        status = 'degraded'
    else:
        status = 'unavailable'

    status_code = 200 if ready else 503
    payload = {
        'status': status,
        'checks': {
            'database': {'ok': db_ok, 'error': db_error},
            'model': {
                'ok': ml_ok,
                'trained_model_loaded': runtime_state['trained_model_loaded'],
                'fallback_active': runtime_state['fallback_active'],
                'mode': runtime_state['mode'],
                'fallback_reason': runtime_state['fallback_reason'],
            },
        },
    }
    return jsonify(payload), status_code


@system_bp.route('/openapi.json', methods=['GET'])
def openapi_spec():
    """Serve the OpenAPI 3.0 spec (openapi.yaml) as JSON."""
    return jsonify(_load_openapi_spec())


@system_bp.route('/openapi.yaml', methods=['GET'])
def openapi_spec_yaml():
    """Serve the raw OpenAPI YAML file, for direct import into Swagger UI/Postman."""
    return send_file(_OPENAPI_PATH, mimetype='text/yaml')


@system_bp.route('/dev/seed-demo-data', methods=['POST'])
@api_key_required
def seed_demo_data():
    """Seed demo motors/readings/alerts for development previews."""
    if APP_ENV == 'production':
        return jsonify({'error': 'Not available in production'}), 403

    try:
        summary = seed_demo_showcase_data()

        return jsonify(
            {
                'message': 'Demo data seeded successfully',
                'users_inserted': summary['users_inserted'],
                'motors_upserted': summary['motors_updated'],
                'sensor_readings_inserted': summary['sensor_readings_inserted'],
                'alerts_inserted': summary['alerts_inserted'],
                'timestamp': now_iso(),
            }
        )
    except Exception as exc:
        return jsonify({'error': f'Failed to seed demo data: {exc}'}), 500
