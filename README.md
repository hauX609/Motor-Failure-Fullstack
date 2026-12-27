# Motor Failure Fullstack

End-to-end motor health monitoring and failure prediction platform.

This monorepo contains:
- `motor_failure/` - React + Vite frontend dashboard
- `motor_failure_prediction/` - Flask backend, prediction services, alerts, and simulator

## Features
- Live fleet dashboard (status distribution, alerts trend, latest alerts)
- Motor lifecycle management (add, deactivate/reactivate, detail pages)
- Prediction endpoints with status + RUL outputs
- Alerting pipeline with severity and acknowledge flows
- Production profiles with safety guards and environment-based behavior

## Model Performance
Multi-output LSTM (status classification + RUL regression), evaluated on
NASA C-MAPSS's official held-out test split (707 unseen engines, all four
FD001-FD004 subsets). RUL RMSE below uses the standard benchmark protocol
(RUL capped at 125 cycles) so it's directly comparable to published results:

| Metric | Value |
|---|---|
| Classification accuracy | 88.3% |
| Critical-failure recall | 90.2% (92 of 102 true failures caught) |
| RUL RMSE (benchmark protocol) | 16.2 cycles |
| RUL R² (benchmark protocol) | 0.85 |

This beats classic 2016-2017 LSTM/CNN baselines on all four C-MAPSS
subsets. Full methodology, the literature comparison table, and the
three-iteration story behind it (a train/validation-leakage fix, class
weighting, then RUL capping):
[`motor_failure_prediction/evaluation/MODEL_METRICS.md`](motor_failure_prediction/evaluation/MODEL_METRICS.md).

## Repository Structure
```text
motor_failure_fullstack/
├── motor_failure/                 # Frontend app (React + TypeScript + Vite)
└── motor_failure_prediction/      # Backend API (Flask + SQLite + ML assets)
```

## Prerequisites
- Node.js 18+
- npm 9+
- Python 3.10+
- pip

## Quick Start (Development)

### 1. Backend
```bash
cd motor_failure_prediction
cp .env.example .env.development
pip install -r requirements.txt
./run_dev.sh
```

### 2. Frontend
In a second terminal:
```bash
cd motor_failure
cp .env.example .env.development
npm install
npm run dev
```

Frontend: `http://localhost:8080` (or your configured Vite port)  
Backend: `http://localhost:5001`

## Production Profile

### Backend
```bash
cd motor_failure_prediction
# Create .env.production with real secrets and CORS values
./run_prod.sh
```

### Frontend
```bash
cd motor_failure
# Create .env.production with real API base URL
npm run build
npm run preview
```

## Docker

```bash
docker compose up --build
```

Frontend: `http://localhost:8080` · Backend: `http://localhost:5001`

If present in the build context, the backend image bakes in the trained
model files (`.keras`/`.pkl`) for a self-contained demo -- but those files
are gitignored (see `.gitignore`), so a fresh `git clone` won't have them.
Without them the app automatically falls back to its documented heuristic
prediction path (the same one the test suite runs against) rather than
failing; run `train_model.py` first (see below) to get real LSTM
predictions instead. `.env`/`.env.*` are never baked into either image
(see `.dockerignore` in each service) — real secrets go in at runtime via
`docker run --env-file` or compose's `environment:`. The frontend's
`VITE_*` variables are build args, not runtime env vars, since Vite
inlines them into the static bundle at build time.

## API Documentation

The full request/response schema for every endpoint lives in
[`motor_failure_prediction/openapi.yaml`](motor_failure_prediction/openapi.yaml)
(OpenAPI 3.0.3). The running backend serves it two ways, always in sync with
the file since both are generated from it:
- `GET /openapi.json` — JSON, for frontend tooling / codegen
- `GET /openapi.yaml` — the raw file, to paste into Swagger UI or import into Postman

## Environment Files
- Frontend template: `motor_failure/.env.example`
- Backend template: `motor_failure_prediction/.env.example`

Never commit real secrets (`MOTOR_API_KEY`, SMTP credentials, etc).

## Testing and Quality

Frontend tests (49 tests covering auth, API error handling, data
normalization, and the mock/live runtime switch) and build:
```bash
cd motor_failure
npm install
npm run lint
npm test
npm run build
```

Backend syntax check:
```bash
cd motor_failure_prediction
python3 -m py_compile app.py
```

Backend tests (54 tests across auth, motors, alerts, system routes, and
validators; no live server or trained model required -- the app runs
against a throwaway SQLite DB and falls back to heuristic predictions):
```bash
cd motor_failure_prediction
pip install -r requirements-dev.txt
pytest
```

Both run automatically on every push/PR: `.github/workflows/ci.yml`.

Retrain the model and re-run the held-out evaluation (requires the NASA
C-MAPSS dataset, not included in this repo):
```bash
cd motor_failure_prediction
python3 train_model.py --data-dir /path/to/CMAPSSData
python3 evaluate_model.py --data-dir /path/to/CMAPSSData
```

## License
MIT License. See `LICENSE`.

## Contributing
See `CONTRIBUTING.md` for branch and PR guidelines.

## Repository Standards
- Security policy: `SECURITY.md`
- Issue templates: `.github/ISSUE_TEMPLATE/`
- PR template: `.github/pull_request_template.md`
- Release process: `RELEASE_CHECKLIST.md`
