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

The backend image bakes in the trained model files (`.keras`/`.pkl`) for a
self-contained demo -- these specific files are a deliberate exception to
the general `*.pkl`/`*.keras` gitignore rule (see `.gitignore`), so a fresh
`git clone` has them. If they're ever removed, the app automatically falls
back to its documented heuristic prediction path (the same one the test
suite runs against) rather than failing; run `train_model.py` first (see
below) to regenerate them. `.env`/`.env.*` are never baked into either image
(see `.dockerignore` in each service) — real secrets go in at runtime via
`docker run --env-file` or compose's `environment:`. The frontend's
`VITE_*` variables are build args, not runtime env vars, since Vite
inlines them into the static bundle at build time.

## Deployment

Free-tier split deployment: **backend on Render** (needs a long-running
process, not a good fit for serverless), **frontend on Vercel** (built for
static Vite/React apps). Render's free tier has no persistent disk, so the
SQLite database resets on each redeploy (not on every request) -- an
accepted trade-off for a demo rather than a reason to migrate to Postgres.

### 1. Email (Brevo), for real OTP delivery
Production disables `DEV_OTP_IN_RESPONSE` automatically (see `config.py`),
so without real email, login is broken, not insecure -- SMTP must be set
up first:
1. Create a free account at [brevo.com](https://www.brevo.com) (300
   emails/day free, no custom domain required).
2. Verify a sender email address (Brevo walks you through this).
3. Under SMTP & API settings, generate SMTP credentials. Keep the host,
   login, and generated SMTP key for step 2 below -- **use port `2525`,
   not the `587` Brevo shows by default**. Render's free tier blocks
   outbound SMTP on 587 (confirmed: connections time out); 2525 is
   Brevo's documented alternate port for hosts that block the standard
   one, and needs no code change, just the different port number.

### 2. Backend on Render
1. New → Blueprint → connect this GitHub repo. Render reads `render.yaml`
   from the repo root and provisions `motor-failure-backend` automatically
   (Docker runtime, free plan, `/health` health check).
2. Render will prompt for the `sync: false` values in `render.yaml` at
   creation: `CORS_ALLOWED_ORIGINS` (put a placeholder like
   `https://placeholder.vercel.app` for now -- updated in step 4),
   `SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL` (from
   step 1). `MOTOR_API_KEY` is auto-generated by Render; never type a
   value in for it.
3. Deploy, then note the assigned URL (`https://motor-failure-backend-xxxx.onrender.com`).
   The free plan spins the service down after ~15 minutes idle -- the
   first request after that takes a few seconds to wake it back up.

### 3. Frontend on Vercel
1. New Project → import this GitHub repo. Vercel detects both apps in the
   monorepo and offers to import each standalone -- click **Import single
   project** on the `motor_failure` (Vite) one, **not** `motor_failure_prediction`
   (Flask isn't a fit for Vercel's serverless model; that's what Render is
   for). This sets the project's root directory to `motor_failure/`, where
   Vercel auto-detects the Vite preset and reads `motor_failure/vercel.json`
   for the SPA fallback rewrite (so client-side routes like `/dashboard`
   don't 404 on refresh).
2. Add these Environment Variables before the first deploy, since Vite
   inlines `VITE_*` values into the bundle at build time, not at runtime:
   - `VITE_API_BASE_URL` = the Render URL from step 2
   - `VITE_APP_ENV` = `production`
   - `VITE_USE_MOCK_DATA` = `false`
   - `VITE_ALLOW_MOCK_IN_PROD` = `false`
3. Deploy, then note the assigned URL (`https://your-project.vercel.app`).

### 4. Close the loop: update backend CORS
Go back to the Render service's Environment settings and set
`CORS_ALLOWED_ORIGINS` to the real Vercel URL from step 3 (no trailing
slash). Saving it triggers an automatic redeploy. Until this step, the
frontend can load but API requests will fail CORS.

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
