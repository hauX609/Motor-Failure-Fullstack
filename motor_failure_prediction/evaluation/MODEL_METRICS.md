# Model Performance

Evaluated on the official held-out NASA C-MAPSS test splits
(`test_FD001-4.txt` + `RUL_FD001-4.txt`) — 707 engines, none seen during
training. Produced by `evaluate_model.py`, which mirrors the exact
preprocessing used in production (`services/prediction_service.py`): same
scaler, same 24 feature columns, same fixed 50-cycle window.

Two sets of regression numbers are reported, because they answer different
questions:
- **Real-world / production numbers** (`metrics.json`): uncapped RUL, i.e.
  what the deployed model actually predicts, with no ceiling applied.
- **Benchmark-protocol numbers** (`metrics_benchmark_protocol.json`): RUL
  clipped at 125 cycles for both prediction and ground truth before scoring
  — the convention nearly every published C-MAPSS paper uses, so this is
  the one to compare against the literature.

## Headline numbers (current model, benchmark protocol)

| Metric | Value |
|---|---|
| Classification accuracy | 88.3% |
| Classification macro F1 | 0.85 |
| Critical-class recall | 90.2% (92/102 true failures caught) |
| Degrading-class recall | 85.9% |
| RUL RMSE (capped @125) | 16.2 cycles |
| RUL R² (capped @125) | 0.85 |
| RUL RMSE (uncapped, real-world) | 27.2 cycles |
| RUL R² (uncapped, real-world) | 0.72 |

## How we got here — three iterations

### v1 — as shipped (buggy pipeline, never evaluated)
The original training script (`data.py`, since replaced) had two
correctness bugs never caught because the project had no held-out
evaluation at all: it only looked at Keras's internal `validation_split`
number.
1. **Cross-subset engine-ID collision** — NASA's four subsets each
   restart engine numbering at 1; concatenating them and grouping by raw
   `engine_id` merged unrelated engines into one training example,
   corrupting RUL labels and building LSTM windows that jumped between
   unrelated engines.
2. **Train/validation leakage** — `validation_split` slices overlapping
   windows from the same engines into both sets, so the validation metric
   never measured generalization to unseen engines.
3. **Unweighted class imbalance** — `Optimal` cycles outnumber `Critical`
   ones ~11:1 with no correction.

### v2 — fixed the pipeline bugs (unique engine keys, grouped split, class weights)
Same architecture, same hyperparameters, isolating the fix to data
handling. Results on the held-out test set jumped from 71.3% to 89.7%
accuracy and, more importantly, **Critical-class recall went from 2.9%
(3/102) to 89.2% (91/102)** — the v1 model was essentially blind to the
one thing predictive maintenance exists to catch.

### v3 — current: added RUL capping at 125 cycles
Capping the regression target (standard C-MAPSS practice — sensor data
can't distinguish 300 cycles of remaining life from 400, so the target
is capped instead of asking the model to learn an unlearnable range)
removed a specific failure mode: a handful of catastrophic late
predictions on FD003 were previously inflating its NASA PHM score to
564,196 for that subset alone. Capping also substantially improved RMSE
across the board and made our numbers directly comparable to published
results for the first time.

| Metric | v1 (buggy) | v2 (leakage fixed) | v3 (+ RUL capped) |
|---|---|---|---|
| Accuracy | 71.3% | 89.7% | 88.3% |
| Macro F1 | 0.39 | 0.84 | 0.85 |
| Critical recall | 2.9% | 89.2% | 90.2% |
| Degrading recall | 19.5% | 73.4% | 85.9% |
| RUL RMSE (uncapped) | 86.9 | 28.7 | 27.2 |
| RUL R² (uncapped) | −1.89 | 0.69 | 0.72 |
| RUL RMSE (capped @125, benchmark protocol) | n/a | n/a | 16.2 |

(v2's accuracy is nominally higher than v3's, but v3 is more balanced
across classes — Degrading recall improved from 73.4% to 85.9% — and its
RUL regression is substantially better on every measure, including far
fewer catastrophic outliers.)

Raw numbers for all three stages: [`metrics_baseline_before_fix.json`](metrics_baseline_before_fix.json)
(v1), `model_backup_v2_leakage_fixed_uncapped/metrics_v2.json` (v2),
[`metrics.json`](metrics.json) and [`metrics_benchmark_protocol.json`](metrics_benchmark_protocol.json)
(v3, current).

## Benchmark comparison (v3, capped protocol vs. published results)

RMSE in cycles, lower is better:

| Subset | This model | Classic 2017 LSTM¹ | Classic 2016 CNN² | 2026 SOTA survey³ |
|---|---|---|---|---|
| FD001 | 13.8 | 16.1 | 18.4 | 11.0 |
| FD002 | 16.6 | 24.5 | 30.3 | 13.3 |
| FD003 | 15.9 | 16.2 | 19.8 | 11.1 |
| FD004 | 16.8 | 28.2 | 29.2 | 18.3 |

This model now **beats the classic 2016–2017 LSTM/CNN baselines on all
four subsets**, and on FD004 it beats even the 2026 survey's
state-of-the-art number (16.8 vs 18.3). It's still behind modern
attention/physics-informed architectures on FD001–FD003. Fair
comparison requires the same capped-RUL protocol on both sides, which
is why the capped numbers (not the uncapped production numbers) are
used for this table.

¹ Zheng et al. 2017 vanilla LSTM, as cited in arXiv:2603.00745.
² 2016 CNN baseline, as cited in arXiv:2603.00745 / arXiv:2007.09868.
³ Deep Time-Series Models for C-MAPSS Aero-Engine RUL Prediction survey, 2026 (ACM DL 3838323.3838355).

## Per-subset (v3, capped protocol)

| Subset | Accuracy | RUL RMSE | RUL MAE | PHM score (total) |
|---|---|---|---|---|
| FD001 (1 condition, 1 fault mode) | 92.0% | 13.8 | 10.3 | 273 |
| FD002 (6 conditions, 1 fault mode) | 85.7% | 16.6 | 12.6 | 994 |
| FD003 (1 condition, 2 fault modes) | 86.0% | 15.9 | 11.5 | 974 |
| FD004 (6 conditions, 2 fault modes) | 90.3% | 16.8 | 12.5 | 1,299 |

## Methodology notes / known limitations

- **RUL status thresholds** (`Critical` ≤ 15 cycles, `Degrading` ≤ 50,
  else `Optimal`) are a manual, undocumented choice carried over from
  the original script, not derived from any safety analysis. Treat
  them as a modeling convenience, not a maintenance recommendation.
- **Short test trajectories are padded**, not dropped: an engine with
  fewer than 50 recorded cycles has its earliest row repeated to fill
  the window, matching what the production API would effectively see
  for a newly onboarded motor with limited history.
- **Capping changes production behavior, not just the metric**: the
  model's predicted RUL will never exceed ~125 cycles now, even for a
  freshly healthy motor. That's the intended trade-off (the model
  isn't being asked to guess an unlearnable exact number for "plenty of
  life left" engines), but it means the dashboard should treat any
  prediction near the cap as "healthy, no near-term concern" rather
  than a precise cycle count.
- **The NASA PHM08 asymmetric score** grows exponentially with large
  late-prediction errors, so a handful of outliers can dominate the
  total (this is exactly what capping fixed for FD003). RMSE and R² are
  more robust single numbers for this project's purposes; the PHM score
  is kept for comparability with published results.
- This is an **offline benchmark evaluation**, not a live production
  validation — it says the model generalizes to unseen *simulated*
  engines in this dataset, not that it is validated against real motor
  telemetry.
