# Engineering Decisions & Interview Prep Log

A running log of why things were built the way they were — kept so the
reasoning behind a change is never lost once the code moves on, and so
every change can be defended in an interview, not just described.
A new dated entry is added here for every meaningful iteration on this
project. Earlier entries are never rewritten, only appended after.

## Project Context (baseline)
- **Problem**: predictive maintenance on NASA C-MAPSS turbofan
  degradation data — classify each engine's current health
  (Optimal / Degrading / Critical) and regress its Remaining Useful
  Life (RUL) in cycles.
- **Stack**: Flask + SQLite backend (REST API, alerting, auth), React +
  TypeScript frontend (fleet dashboard), a multi-output Keras LSTM
  model, SHAP for per-prediction explainability.
- **Why LSTM, not a plain classifier on the latest reading**: engine
  degradation is a trend over consecutive cycles, not a single
  snapshot — the same sensor reading can mean different things
  depending on the trajectory that led to it. An LSTM over a fixed
  50-cycle window lets the model use that trend instead of only the
  current instant.
- **Why one multi-output model instead of two separate models**: the
  classification and RUL-regression tasks share the same underlying
  signal (how degraded the engine is), so a shared LSTM encoder with
  two small output heads reuses that representation, costs one forward
  pass per prediction instead of two, and trains both objectives
  jointly.

---

## 2026-12-27 — Found and fixed training-pipeline bugs; established real held-out metrics

**Starting problem**: the project had zero reported model metrics —
no accuracy, no RMSE, nothing. The only "evaluation" that had ever run
was Keras's internal `validation_split` number printed during training
and never saved anywhere.

**What built first**: `evaluate_model.py` — scores any saved model
against NASA's *official* held-out test split (`test_FD00X.txt` +
`RUL_FD00X.txt`, 707 engines never touched during training), using the
exact preprocessing the live API already uses
(`services/prediction_service.py`'s scaler, feature order, and
50-cycle window), so the numbers reflect what's actually served.

**What that evaluation immediately exposed** (three separate bugs in
the original `data.py`, not one):
1. **Cross-subset engine-ID collision.** NASA's four subsets (FD001–
   FD004) each restart engine numbering at 1. The original script
   concatenated all four subsets and then grouped by raw `engine_id` —
   silently merging unrelated engines from different subsets into one
   training example. This corrupted RUL labels and built LSTM windows
   that jumped between physically unrelated engines mid-sequence.
2. **Train/validation leakage.** `validation_split=0.2` just slices the
   last 20% of the sequence array; since consecutive windows from the
   same engine overlap heavily, validation examples were highly
   correlated with training examples from the *same* engines. Training
   logs looked good; they weren't measuring generalization to unseen
   engines at all.
3. **Unweighted class imbalance.** `Optimal` cycles outnumber `Critical`
   ones roughly 11:1 with no correction, so the model's easiest path
   to low loss was to mostly predict `Optimal`.

**The result of those bugs, quantified**: 71.3% accuracy, but only
**2.9% recall on the `Critical` class** (it caught 3 of 102 actual
failing engines in the test set) and RUL R² of **−1.89** (worse than
predicting the mean RUL for every engine). High accuracy, near-total
miss rate on the one thing the system exists to catch.

**What we changed** (`train_model.py`, formerly `data.py`):
- Tag every engine with its subset before any grouping (`FD001_1` ≠
  `FD002_1`), fixing bug #1.
- Split by unique engine (group split), never by raw window, so no
  engine's cycles appear in both train and validation — fixing bug #2.
- Compute per-class sample weights (`sklearn.utils.class_weight`,
  `balanced`) and pass them to `model.fit` via the multi-output
  `sample_weight` dict — fixing bug #3.
- Retrained with the same architecture, same hyperparameters (10
  epochs, batch 64, same LSTM sizes) — isolating the fix to the data
  pipeline, not the model, so the before/after comparison is clean.

**Result, same held-out test split**:

| Metric | Before | After |
|---|---|---|
| Accuracy | 71.3% | 89.7% |
| Critical-class recall | 2.9% (3/102) | 89.2% (91/102) |
| Degrading-class recall | 19.5% | 73.4% |
| RUL RMSE | 86.9 cycles | 28.7 cycles |
| RUL R² | −1.89 | 0.69 |

Full numbers: `motor_failure_prediction/evaluation/MODEL_METRICS.md`.

**How to explain this in an interview** (the actual narrative, not just
the numbers):
> "The project had a model but no real evaluation. I built a held-out
> test harness against the official benchmark split and found the
> deployed model had 71% accuracy but only caught 3% of real failures —
> it had learned to just predict the majority class. I traced it to
> two bugs: engine IDs collided across the dataset's four subsets
> during preprocessing, corrupting labels, and the validation split
> leaked overlapping windows from the same engines, so the leaderboard
> metric during training never measured true generalization. I fixed
> both, added class weighting for the 11:1 imbalance, retrained with
> the same architecture to isolate the fix, and recall on the critical
> class went from 3% to 89%."

This demonstrates: reading someone else's ML pipeline critically
instead of trusting it, recognizing data leakage, knowing *why*
accuracy is the wrong headline metric on imbalanced classes (and
choosing per-class recall + RMSE + R² instead), and building a
reusable evaluation harness rather than a one-off check.

**Trade-offs made / deliberately left alone** (so follow-up questions
have honest answers, not surprises):
- **Didn't cap RUL at a ceiling** (e.g. 125 cycles, a common C-MAPSS
  trick — degradation often isn't visible in the data until later, so
  capping the regression target makes it more learnable). Left for a
  future iteration; this pass fixed correctness bugs in the existing
  pipeline, not the feature/target engineering.
- **Didn't touch model architecture or hyperparameters.** Same LSTM
  sizes, same epoch count, same optimizer — the improvement is
  entirely attributable to the pipeline fix, which is the honest claim
  to make and the reason the comparison is credible.
- **The NASA PHM08 asymmetric score is reported but de-emphasized.** It
  grows exponentially with large late-prediction errors, so a handful
  of outliers (visible in FD003) dominate the total and make it noisy
  as a headline number. RMSE/MAE/R² are more robust for explaining
  performance; the PHM score is kept because it's the metric the
  original competition and most published papers use, for comparability.
- **Status thresholds (`Critical` ≤15 cycles, `Degrading` ≤50) are
  unvalidated.** They were inherited as-is from the original script —
  a modeling convenience, not a safety-derived cutoff. Worth flagging
  if asked "how were these chosen."

---

## 2026-12-27 — Compared against published C-MAPSS benchmarks; capped the RUL target

**Starting problem**: after fixing the pipeline bugs above, I wanted to
know how the model actually stacks up against published results on this
benchmark, not just against its own buggy predecessor.

**What the literature comparison surfaced**: our RMSE (23–32 cycles
across subsets) was worse than even classic 2016–2017 LSTM/CNN papers
(16–30 range) on two of four subsets, and nowhere close to modern
(2024–2026) results (11–18 range). But the comparison wasn't quite
apples-to-apples: nearly every published paper **caps the RUL target at
125 cycles** before computing RMSE, because sensor data genuinely can't
distinguish an engine with 300 cycles of life left from one with 400 —
there's no signal there, so papers stop asking the model to predict it.
Our training script asked the model to learn that unlearnable range
anyway, which both inflated RMSE and (more importantly) was very likely
the cause of a specific failure we'd seen: FD003's NASA PHM score was
564,196 — wildly out of line with its own RMSE and with every other
subset — consistent with a handful of catastrophic predictions in the
high-RUL range getting exponentially punished by the scoring formula.

**What we changed**: added an optional RUL cap (default 125 cycles,
the standard convention) to `train_model.py`, applied only to the
regression target — classification labels still use the true,
uncapped RUL, since the cap (125) sits well above both classification
thresholds (15, 50) and doesn't change those labels. Retrained with
the same architecture and epoch count as before, isolating this change
from the earlier leakage/imbalance fix. Also added `--rul-cap` to
`evaluate_model.py` so both a "benchmark protocol" (capped, literature-
comparable) and a "real-world" (uncapped, matches actual production
output) set of numbers can be reported side by side — they answer
different questions and neither is more "true" than the other.

**Result**: RMSE (benchmark protocol) dropped to 13.8 / 16.6 / 15.9 /
16.8 across FD001–FD004 — beating the classic LSTM/CNN baselines on
*all four* subsets, and beating even the 2026 survey's SOTA number on
FD004 (16.8 vs 18.3). FD003's PHM score blowup disappeared as
predicted. Classification also became more balanced: Degrading recall
rose from 73.4% to 85.9%, Critical recall held at ~90%. Full numbers
and the benchmark table: `motor_failure_prediction/evaluation/MODEL_METRICS.md`.

**How to explain this in an interview**:
> "I didn't just want a model that beat its own buggy predecessor — I
> wanted to know where it actually stood against published results on
> this exact benchmark. The comparison showed our RMSE was worse than
> even decade-old LSTM baselines on two subsets, but I noticed almost
> every paper caps the RUL target at 125 cycles, because the sensor
> data can't distinguish 300 cycles of remaining life from 400 — there's
> no learnable signal there. We weren't capping it, so the model was
> being judged (and trained) on an unlearnable range, and that was also
> the direct cause of a specific anomaly I'd flagged earlier: one
> subset's competition score was 500x higher than the others for no
> architectural reason. Adding the cap fixed both — RMSE improved
> enough to beat classic published baselines on every subset, and the
> score anomaly disappeared."

This demonstrates: benchmarking against external literature instead of
only against your own history, recognizing when a metric discrepancy
has a protocol explanation rather than a model-quality explanation, and
tracing a specific anomalous number (FD003's score) back to a root
cause instead of writing it off as noise.

**Trade-offs made / deliberately left alone**:
- **The model will never predict more than ~125 cycles of remaining
  life now**, even for a freshly healthy motor — a direct consequence
  of capping the training target, not a bug. For a maintenance
  dashboard this is the right trade-off (the system doesn't need to
  distinguish "plenty of life left" from "even more life left"), but
  it's a product behavior change worth stating explicitly if asked,
  not something to discover by surprise.
- **125 was used as given by convention, not tuned.** It's the value
  essentially every C-MAPSS paper uses, which is also exactly why it
  was chosen — it makes the comparison meaningful. Picking a different
  cap to chase a better number would have undermined the comparison's
  whole point.
- **Didn't change the architecture, hyperparameters, or the earlier
  leakage/class-weighting fix** — this iteration isolates one variable
  (the RUL target definition) so the before/after comparison stays
  attributable to a single, explainable cause.

---

## 2026-12-27 — Backend hygiene: removed a hardcoded secret, added a real test suite, and CI; the tests immediately found two real bugs

**Starting problem**: a backend code review (same "read it critically,
don't trust it" instinct that led to the ML pipeline fixes) found a
security smell and a total absence of automated backend testing:
`test.py` had `API_KEY = os.getenv("MOTOR_API_KEY",
"8da8847a3160d7e48e66efc235b65ba3ef9688b8325e09b172291fb68040008c")` — a
hardcoded fallback shaped exactly like a real generated secret,
committed to git — plus a leftover dead line that set `API_KEY` twice.
Separately, `test.py` was a manual smoke-test script that needs a live
server and has no assertions framework; there was no CI at all (only
issue/PR templates existed, nothing actually ran on push).

**What we did**:
1. Removed the hardcoded fallback from `test.py` and the duplicate
   line; it now fails fast with a clear message if `MOTOR_API_KEY`
   isn't set, instead of silently defaulting to a secret-shaped string.
2. Built a real pytest suite (`motor_failure_prediction/tests/`, 54
   tests) covering validators (pure unit tests), health/readiness/
   OpenAPI endpoints, the full register → login → OTP → bearer-token →
   `/auth/me` flow, motor CRUD (including auth-required and
   duplicate/not-found cases), and alert listing/acknowledgment. It
   needs no live server and no trained model file: it chdirs into a
   throwaway directory, builds a fresh SQLite schema there with
   `database_setup.py`, and relies on the app's own documented
   heuristic-fallback path (the same one production uses if the model
   fails to load) when `motor_model_multi.keras` isn't present.
3. Added `.github/workflows/ci.yml` running backend pytest and a
   frontend build+vitest job on every push/PR to `main`.

**What writing the tests immediately surfaced** — this is the backend
equivalent of what `evaluate_model.py` did for the ML side: building a
rigorous harness instead of trusting the code as written turned up two
real bugs in the first run, both the same root pattern (a specific
exception type silently converted into a generic one before the code
that's supposed to special-case it ever sees it):
- `models/database.py`'s `get_connection()` caught `sqlite3.DatabaseError`
  — which `sqlite3.IntegrityError` is a subclass of — and converted
  *any* database error, including constraint violations, into the
  app's generic `DatabaseError`. This meant `motor_service.create_motor()`'s
  `except sqlite3.IntegrityError: raise ConflictError(...)` could never
  fire: creating a motor with a duplicate ID always returned 500
  instead of the intended 409. Fixed by re-raising `sqlite3.IntegrityError`
  unchanged at the connection and query layers, so only genuine
  unexpected database failures get wrapped into the generic error.
- `services/alert_service.py`'s `acknowledge_alert()` raised
  `NotFoundError("Alert not found")` for a missing alert, but its own
  `except Exception` catch-all didn't list `NotFoundError` alongside
  `ValidationError`, so it got silently re-wrapped into `DatabaseError`
  too — acknowledging a nonexistent alert returned 500 instead of 404.
  Fixed by adding `NotFoundError` to the re-raised types.

Both were confirmed with a real test that failed before the fix and
passed after (`test_create_motor_rejects_duplicate_id`,
`test_acknowledge_nonexistent_alert_is_404`) — not just inferred from
reading the code.

**How to explain this in an interview**:
> "I wanted backend test coverage, not just more ML metrics, so I wrote
> an integration test suite against the real Flask app and a throwaway
> SQLite database. Two tests failed on the first run: creating a motor
> with a duplicate ID returned 500 instead of 409, and acknowledging a
> nonexistent alert returned 500 instead of 404. I traced both to the
> same root cause — a low-level database wrapper was catching a broad
> exception class and converting it to a generic error type before the
> specific handler that was supposed to catch it ever got a chance. I
> fixed it at the database layer instead of patching each symptom, and
> wrote the two failing tests as permanent regression tests."

This demonstrates: the same "verify, don't trust" instinct across a
different part of the stack, root-causing a bug instead of patching
its symptom, and recognizing that silently broad `except Exception`
clauses are a code smell worth grep-ing for across a whole codebase,
not just where a bug happened to be noticed.

**Trade-offs made / deliberately left alone**:
- **Didn't audit every service file for the same exception-swallowing
  pattern.** A codebase-wide grep (`services/prediction_service.py` in
  particular has a `ValueError` that isn't explicitly re-raised) found
  one more candidate, but `prediction_service.py` deliberately returns
  a structured `{'success': False, 'error': ...}` dict from its
  catch-all rather than raising an HTTP error, which may be intentional
  design, not a bug — left as something to verify before touching it,
  rather than assuming it's broken.
- **Didn't containerize or deploy yet** — CI now runs tests and a
  build on every push, which is the prerequisite for a Docker/deploy
  step to be trustworthy; those are the next items, not this one.
- **Test isolation is per-engine/user-uniqueness, not per-test DB
  resets.** The Flask app is a process-wide singleton (`app.py` creates
  it at import time), so tests share one throwaway SQLite file for the
  whole session rather than getting a fresh DB each test. Tests avoid
  collisions by generating unique motor IDs/usernames per test instead
  of wiping tables between tests — a pragmatic choice given the app's
  existing module-level singleton design, not a refactor of that
  design.

---

## 2026-12-27 — Fixed the two bugs the test suite found; containerized both services

**What we did**:
1. Fixed both bugs the new pytest suite surfaced (see the previous
   entry). Root cause for the motor one went one layer deeper than it
   first looked: `models/database.py`'s `get_connection()` catches
   `sqlite3.DatabaseError`, and `sqlite3.IntegrityError` is a subclass
   of it — so *every* caller's attempt to catch `IntegrityError`
   specifically (to turn a constraint violation into a 409) was
   silently defeated before the exception ever left the database
   layer. Fixed by re-raising `IntegrityError` unchanged at the
   connection and query/update layers, so only genuinely unexpected
   database failures still get wrapped into the generic error. Added
   `NotFoundError` to the re-raised types in `alert_service.acknowledge_alert()`
   for the second bug. Reran the suite: 54/54 passing.
2. Added `Dockerfile` + `.dockerignore` + `docker-entrypoint.sh` for
   the backend, `Dockerfile` + `.dockerignore` + `nginx.conf` for the
   frontend, and a root `docker-compose.yml` wiring both together.

**Why containerize now and not earlier**: CI (added last iteration)
proves the code works in a clean environment; a container proves it
*runs* the same way everywhere, which is the actual prerequisite for
deploying it anywhere that isn't this laptop — and it's a concrete,
checkable artifact for a resume line ("containerized and deployed"),
not just a claim.

**Decisions and why**:
- **Model files (`*.keras`/`*.pkl`) are baked into the backend image**,
  even though they're gitignored. For a single-service portfolio demo,
  a self-contained image that works the moment it's pulled is more
  valuable than the "pull weights from a model registry at startup"
  pattern a larger team would use — that pattern exists to let a model
  update without a full image rebuild, which isn't a problem this
  project has yet.
- **`.env`/`.env.*` are explicitly `.dockerignore`d on both services.**
  Baking a real secret into an image layer means it's recoverable from
  that layer forever, even if a later layer overwrites the file —
  `docker history`/`docker save` can still extract it. Real config
  goes in at `docker run --env-file` / compose's `environment:` instead.
- **No volume for `motors.db`.** `database_setup.py` already runs
  `CREATE TABLE IF NOT EXISTS` idempotently on every start (that's
  what `run_prod.sh` already relied on outside Docker), so each
  `docker compose up` gets a clean, reseeded demo database rather than
  silently accumulating state — simpler than wiring up a volume for a
  guarantee (persistence) nothing in this project currently needs.
- **Frontend `VITE_*` vars are build args, not runtime env vars** —
  Vite inlines them into the JS bundle at build time, so there's no
  way to change the API URL for an already-built image without
  rebuilding it. Worth knowing cold in an interview: it's a common
  gotcha for anyone who's only containerized a backend before.
**Build-verified, not just written**: once Docker was available, both
images were actually built and run with `docker compose up`, not just
reviewed as text. `docker/compose build` succeeded for both services;
`docker compose ps` showed both containers healthy; `/ready` on the
running backend container reported `trained_model_loaded: true,
fallback_active: false` — confirming the real LSTM (not the heuristic
fallback) loaded inside the container, not just that the process
started; `GET /motors` with the compose-configured API key returned
the 9 seeded sample motors; the frontend container served `200` at
`/`. This distinction (a Dockerfile that *looks* right vs. one that was
actually run) matters enough to call out explicitly rather than let a
first-draft "I didn't build-test this" note go stale once it no longer
applied.

**How to explain this in an interview**:
> "After CI was green, I containerized both services so the deployment
> story isn't 'it works on my machine.' The one non-obvious decision
> was keeping Vite's env vars as build args instead of runtime env
> vars, since Vite inlines them into the static bundle at build time —
> if you set them at container start instead, like a typical backend,
> they silently don't take effect. I also didn't just write the
> Dockerfiles and assume — once Docker was available I actually built
> both images and brought the stack up with compose, and checked the
> backend's `/ready` endpoint to confirm the real trained model loaded
> inside the container rather than silently falling back to the
> heuristic predictor."

---

## 2026-12-27 — Replaced the stub OpenAPI spec with a real one (request/response schemas, not just path summaries)

**Starting problem**: `/openapi.json` existed, but every path entry was just
`{'summary': '...'}` with no `requestBody` or `responses` schema — it told you
an endpoint existed, not what to send it or what you'd get back. Not
meaningfully different from an endpoint list.

**What we did**: wrote `motor_failure_prediction/openapi.yaml` as a real,
hand-authored OpenAPI 3.0.3 document — 31 paths, 21 reusable
`components/schemas`, every request body and response fully typed, by
reading every route handler and the service method behind it (not
guessing from naming). The Flask route now parses and serves that file
(`/openapi.json` as JSON, `/openapi.yaml` raw) instead of holding a second,
separately-maintained copy as an inline Python dict — one source of truth
instead of two things that can drift apart.

**What went wrong while writing it, twice** — both caught before shipping,
not after:
1. `yaml.safe_load` failed to parse the file at all on the first pass: a
   `description: 's1'..'s21', ...` line used two adjacent quoted strings,
   which isn't valid YAML scalar syntax.
2. After fixing that, the file parsed as *valid YAML* but was not a valid
   *OpenAPI document* — `openapi-spec-validator` caught a flow-mapping
   description containing an unquoted comma (`{ description: No motors
   found, or none have enough data }`), which YAML silently parsed as two
   separate keys instead of one string, dropping half the sentence into a
   phantom key with a `null` value. The file still "looked right" and
   `yaml.safe_load` accepted it — only a real OpenAPI schema validator
   caught that the resulting document was structurally wrong.

Both are now locked in as regression tests
(`test_openapi_spec_is_a_valid_document`,
`test_openapi_spec_has_real_request_response_schemas`) rather than things
a human has to remember to re-check by eye next time the file is edited.

**How to explain this in an interview**:
> "The existing OpenAPI endpoint just listed paths with no schemas, so I
> wrote a real spec by reading every route and its service layer, not
> just the endpoint names. While authoring it I hit a subtle YAML trap
> twice: once a flat syntax error, but the second time the file was
> *valid YAML* that silently meant something different than I'd written —
> an unquoted comma inside a flow-style mapping turned one description
> into two keys, one of which became `null`. Plain `yaml.safe_load`
> didn't catch it; only running it through an actual OpenAPI schema
> validator did. That's now a permanent test, not a one-time manual
> check."

This demonstrates: not trusting "it parsed" as "it's correct" — a parser
and a schema validator check different things — and turning a bug found
once into a regression test instead of just fixing the one instance.

**Trade-offs made / deliberately left alone**:
- **`/insights/live/stream` (SSE) is documented, not truly OpenAPI-modeled.**
  OpenAPI 3.0 has no native way to describe a server-sent-events stream's
  per-event payload; the spec marks its response as `text/event-stream`
  and explains the frame shape in prose instead of forcing a schema onto
  something OpenAPI 3.0 wasn't built to describe.
- **Didn't add Swagger UI/Redoc as a served page.** The spec is reachable
  at `/openapi.yaml` and pastable into Swagger's online editor or
  Postman's importer; standing up an actual docs page in the Flask app is
  a small addition but a separate, optional one from "the schema itself
  is finally real."
- **Error response bodies reuse one shared `Error` schema everywhere**
  (`{error: string}`), rather than a distinct schema per endpoint's error
  cases, since that's what the actual code returns — inventing more
  specific per-endpoint error shapes would have made the spec describe an
  API that doesn't exist.

---

## 2026-12-27 — Frontend hygiene pass: the backend's same treatment applied to `motor_failure/` — real tests, a clean lint, a production-gated demo button, and dead dependencies cut from the `npm audit` surface

**Starting problem**: the backend had just been through a real audit
(hygiene, tests, CI, Docker, OpenAPI); the frontend (`motor_failure/`,
React + TS + Vite) had never had the same scrutiny. A delegated review
read the whole `src/` tree and ran `npm run build` / `npm run lint` /
`npm audit`, surfacing four high-severity findings and several medium
ones:
1. **The test suite was pure scaffolding.** `src/test/example.test.ts`
   contained only `expect(true).toBe(true)`; Playwright was configured
   with zero spec files. No coverage of auth, data normalization, or
   the mock/live API switch that the whole demo-mode story depends on.
2. **`npm run lint` failed**: 34 errors, 10 warnings — mostly
   `@typescript-eslint/no-explicit-any` on parsed API payloads and
   axios error objects, plus a couple of genuinely silent `catch {}`
   blocks and one `no-unused-expressions`.
3. **The "Seed Demo Data" button on the dashboard had no production
   gate** — it called a real mutation unconditionally whenever there
   were no alerts yet, in every build, including a production one.
4. **`npm audit`: 35 vulnerabilities, 4 critical** — most of them
   traced back to dependencies with zero live imports anywhere in
   `src/`.

**What we did, in the order fixed**:
1. **Extracted two triplicated (and in one case, worse than
   triplicated) blocks of parsing logic into shared modules** — this
   is the same "stop copy-pasting the same fragile logic into every
   page" pattern as the backend's exception-handling fix, just on the
   frontend:
   - `src/lib/normalize.ts`: `DashboardPage`, `MotorsPage`, and
     `AlertsPage` each independently re-implemented "backend status
     name → frontend status name" and "bare array vs. `{xxx: [...]}`"
     payload normalization. Consolidating them surfaced a real
     inconsistency: `DashboardPage`'s alert normalizer *kept* alerts
     with no usable id, `AlertsPage`'s *dropped* them. Resolved by
     taking the stricter (drop) behavior everywhere — an alert with no
     id can't be acknowledged through the UI regardless, so keeping it
     was never actually useful, just inconsistent.
   - `src/lib/api-error.ts`: found *while* fixing the `any`-typed catch
     blocks (not part of the original review) — the exact same
     `err.response?.data?.error || err.response?.data?.detail || ...`
     chain was hand-copied across 7 call sites in 6 page files
     (`Login`, `Register`, `ForgotPassword`, `ResetPassword`, `Admin`,
     `Otp` ×2). Extracted into `getApiErrorMessage` /
     `getApiErrorStatus` / `getApiErrorField`, using `axios.isAxiosError()`
     for real type narrowing instead of `catch (err: any)`. This is
     the same "duplicated logic = guaranteed divergence eventually"
     lesson from `normalize.ts`, caught before it diverged a second
     time.
2. **Fixed every lint error** (not just the easy ones): silent
   `catch {}` blocks in `useLiveStream.ts` and `AuthContext.tsx` now
   log via the existing `logger` module instead of swallowing errors;
   `any` in `AuthContext`, `mock-api.ts`, and `MotorDetailPage.tsx`
   replaced with real narrowed types (`unknown` + `Record<string,
   unknown>` casts, or the new `api-error.ts` helpers); a ternary used
   only for its side effect in `AlertsPage` rewritten as `if/else`;
   two shadcn `interface X extends Y {}` empty-interface patterns
   changed to `type X = Y`; `tailwind.config.ts`'s CJS `require()`
   replaced with a top-level `import`. Result: **0 errors, down from
   34** (the remaining 9 warnings are all the standard shadcn/context
   "fast refresh only works when a file only exports components"
   pattern — true of the project's pre-existing `ui/badge.tsx`,
   `ui/button.tsx`, etc. as well, not something this pass introduced,
   and not worth restructuring every context file to silence).
3. **Gated the "Seed Demo Data" button behind `!RUNTIME.isProductionLike`**
   so it can't render in a real production build, matching the same
   production/mock boundary `RUNTIME.enableMock` already enforced for
   the API layer.
4. **Pruned dead dependencies**: confirmed via grep that `zod`,
   `react-hook-form`, and `@hookform/resolvers` had zero imports
   anywhere outside the unused `src/components/ui/form.tsx` shadcn
   scaffold (no page in the app renders a React-Hook-Form-driven
   form), then deleted that file and `ui/chart.tsx` (also unused) and
   ran `npm uninstall`. Followed with `npm audit fix` (no `--force`)
   to apply the non-breaking patches this unlocked for `axios` and
   `postcss`/`browserslist` — both genuinely live, bundled
   dependencies, not dev tooling. **Result: 35 → 7 vulnerabilities (4
   critical → 2 critical).** The remaining 7 all require a major
   version bump (`react-router-dom` v6→v7, `vitest` v3→v5) that `npm
   audit fix --force` itself flags as breaking — deliberately left
   alone rather than force-upgrading the core router without a
   conscious, separate decision to do so.
5. **Added real tests** (49, replacing the one placeholder):
   - `src/lib/normalize.test.ts` (27 tests) and `src/lib/api-error.test.ts`
     (8 tests) — the two newly-extracted modules were pulled out
     specifically because duplicated logic is impossible to unit-test
     from three different page components at once; once centralized,
     testing them in isolation was straightforward.
   - `src/lib/runtime.test.ts` (8 tests) — exercises `RUNTIME.enableMock`
     across every combination of `PROD` / `VITE_APP_ENV` /
     `VITE_USE_MOCK_DATA` / `VITE_ALLOW_MOCK_IN_PROD` using
     `vi.stubEnv()` + `vi.resetModules()` + dynamic re-import (needed
     because `RUNTIME`'s flags are computed once at module load from
     `import.meta.env`, so each scenario needs its own fresh module
     instance). **This test immediately found a real, if minor, bug**:
     `validateFrontendConfig()`'s "VITE_API_BASE_URL is required in
     production" check was checking the *already-defaulted* value
     (`import.meta.env.VITE_API_BASE_URL || "http://localhost:5001"`),
     which can never be empty — so a production build with the env var
     simply unset would silently fall back to `localhost` instead of
     failing loudly at startup as the check's own error message
     promised. Fixed by validating the raw, pre-default value instead.
   - `src/context/AuthContext.test.tsx` (6 tests) — mocks `apiClient`
     to exercise session restore (valid token / expired token clears
     state), `login`, `verifyOtp`, and `logout`, including the case the
     silent-`catch{}` fix was specifically about: the server-side
     logout call failing must still clear local session state.

**How to explain this in an interview**:
> "After the backend hygiene pass, I ran the same exercise on the
> frontend: a real audit found zero meaningful test coverage, a
> failing lint, an unguarded demo-seed button, and a bloated dependency
> surface. While fixing the `any`-typed error handling I noticed the
> exact same error-parsing logic hand-copied across six different
> pages — the same divergence risk I'd just fixed for status
> normalization — so I extracted it into one typed helper using
> `axios.isAxiosError()`. Writing a real test for the runtime config
> module immediately found a genuine bug: the 'API base URL is
> required in production' check could never actually fire, because the
> value it checked had already been silently defaulted to localhost by
> the time the check ran. That's the same lesson as the backend
> bugs the pytest suite found — a test suite isn't just regression
> insurance, it's often the fastest way to find a bug that's been
> sitting in plain sight."

This demonstrates: applying the same rigor across both halves of a
full-stack project rather than treating "the backend is the real
engineering and the frontend is just UI"; spotting a duplicated-logic
anti-pattern a second time and fixing it proactively instead of
waiting to be told; and a concrete instance of "writing the test
found the bug," not just "I added tests" as a checkbox.

**Trade-offs made / deliberately left alone**:
- **Bearer token stays in `localStorage`, not an httpOnly cookie.**
  This is in principle XSS-exfiltratable, and was flagged by the
  review — but it matches the backend's own token design (a bearer
  token meant to be read and attached by client JS), there is no live
  XSS sink anywhere in the current `src/` (confirmed during the
  review), and switching to httpOnly cookies would require backend
  changes (CSRF protection, cookie-setting on login/OTP endpoints) out
  of scope for a frontend-only pass. Noted here as a known trade-off
  to raise proactively in a security-focused interview, not something
  silently left unexamined.
- **Didn't force-upgrade `react-router-dom` to v7 or `vitest` to v5**
  to clear the last 7 `npm audit` findings, even though
  `npm audit fix --force` offers to. Both are major version bumps on
  dependencies the whole app routes through or tests with; forcing
  them blind risked trading a disclosed, well-understood vulnerability
  for an unknown regression. A deliberate "not now" with a visible
  trade-off beats a silent `--force`.
- **`tsconfig.json`'s loose settings** (`noImplicitAny: false`,
  `noUnusedLocals: false`, `noUnusedParameters: false`,
  `strictNullChecks: false`) were noted but not tightened — turning on
  `strictNullChecks` in particular would likely surface a large number
  of pre-existing null-safety issues across ~30 page/component files,
  which is a real but much larger refactor than this hygiene pass was
  scoped for.
- **Didn't restructure context/provider files to silence the
  `react-refresh/only-export-components` warnings** (exporting a
  `useAuth()`/`useTheme()` hook alongside its provider component from
  the same file). This is the standard React context pattern and a
  pre-existing characteristic of the whole shadcn-based component
  library this project started from, not something introduced by this
  pass — fixing it would mean splitting every context file in two for
  a warning with no functional impact.
