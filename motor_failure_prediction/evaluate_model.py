"""
Held-out evaluation of the trained motor_model_multi.keras model on the
official NASA C-MAPSS test splits (test_FD00X.txt + RUL_FD00X.txt).

The training script (data.py) only ever used an internal validation_split
on the training trajectories, so the model has never been scored against
the benchmark's actual held-out test set. This script does that and writes
a metrics report.

Usage:
    python3 evaluate_model.py --data-dir /path/to/CMAPSSData
    CMAPSS_DATA_DIR=/path/to/CMAPSSData python3 evaluate_model.py

Preprocessing mirrors services/prediction_service.py exactly (same
feature_scaler, same feature column order, same fixed window length),
so these numbers reflect what the deployed model actually does.
"""

import argparse
import json
import os
import sys

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    mean_absolute_error,
    mean_squared_error,
    precision_recall_fscore_support,
    r2_score,
)
from tensorflow.keras.models import load_model

SEQUENCE_LENGTH = 50
RUL_CRITICAL_THRESHOLD = 15
RUL_DEGRADING_THRESHOLD = 50
STATUS_MAP = {0: "Optimal", 1: "Degrading", 2: "Critical"}
SUBSETS = ["FD001", "FD002", "FD003", "FD004"]

COLUMNS = (
    ["engine_id", "cycle", "setting1", "setting2", "setting3"]
    + [f"s{i}" for i in range(1, 22)]
)


def status_from_rul(rul: float) -> str:
    if rul <= RUL_CRITICAL_THRESHOLD:
        return "Critical"
    if rul <= RUL_DEGRADING_THRESHOLD:
        return "Degrading"
    return "Optimal"


def nasa_phm_score(d: np.ndarray) -> float:
    """Official asymmetric PHM08/C-MAPSS score (lower is better).

    s = exp(-d/13) - 1 for d < 0 (early prediction)
    s = exp(d/10) - 1  for d >= 0 (late prediction)
    where d = predicted_RUL - true_RUL. Late predictions are penalized
    harder, matching the original challenge definition.
    """
    scores = np.where(d < 0, np.exp(-d / 13.0) - 1.0, np.exp(d / 10.0) - 1.0)
    return float(np.sum(scores))


def build_test_windows(test_df: pd.DataFrame, feature_cols, feature_scaler):
    """For each engine, take its last SEQUENCE_LENGTH cycles (scaled),
    padding the front by repeating the earliest row if an engine has
    fewer than SEQUENCE_LENGTH cycles of history."""
    windows = []
    engine_ids = sorted(test_df["engine_id"].unique())
    for engine_id in engine_ids:
        engine_df = test_df[test_df["engine_id"] == engine_id].sort_values("cycle")
        scaled = feature_scaler.transform(engine_df[feature_cols])
        if len(scaled) >= SEQUENCE_LENGTH:
            window = scaled[-SEQUENCE_LENGTH:]
        else:
            pad_rows = SEQUENCE_LENGTH - len(scaled)
            padding = np.repeat(scaled[:1], pad_rows, axis=0)
            window = np.vstack([padding, scaled])
        windows.append(window)
    return np.array(windows), engine_ids


def evaluate_subset(data_dir: str, subset: str, model, feature_scaler, rul_scaler, feature_cols, rul_cap=None):
    test_path = os.path.join(data_dir, f"test_{subset}.txt")
    rul_path = os.path.join(data_dir, f"RUL_{subset}.txt")

    test_df = pd.read_csv(test_path, sep=r"\s+", header=None, names=COLUMNS)
    true_rul_at_cutoff = pd.read_csv(rul_path, header=None).iloc[:, 0].values

    X, engine_ids = build_test_windows(test_df, feature_cols, feature_scaler)

    class_probs, reg_scaled = model.predict(X, verbose=0)
    predicted_class_idx = np.argmax(class_probs, axis=1)
    predicted_status = [STATUS_MAP[i] for i in predicted_class_idx]

    predicted_rul = rul_scaler.inverse_transform(reg_scaled).flatten()
    predicted_rul = np.clip(predicted_rul, 0, None)

    true_rul = true_rul_at_cutoff[np.array(engine_ids) - 1]
    # Classification uses the true (uncapped) RUL -- capping only affects
    # the regression metrics below, to match the standard benchmark protocol.
    true_status = [status_from_rul(r) for r in true_rul]

    labels = ["Optimal", "Degrading", "Critical"]
    acc = accuracy_score(true_status, predicted_status)
    precision, recall, f1, support = precision_recall_fscore_support(
        true_status, predicted_status, labels=labels, zero_division=0
    )
    cm = confusion_matrix(true_status, predicted_status, labels=labels)

    true_rul_for_reg = np.clip(true_rul, None, rul_cap) if rul_cap else true_rul
    predicted_rul_for_reg = np.clip(predicted_rul, None, rul_cap) if rul_cap else predicted_rul

    d = predicted_rul_for_reg - true_rul_for_reg
    rmse = float(np.sqrt(mean_squared_error(true_rul_for_reg, predicted_rul_for_reg)))
    mae = float(mean_absolute_error(true_rul_for_reg, predicted_rul_for_reg))
    r2 = float(r2_score(true_rul_for_reg, predicted_rul_for_reg))
    phm_score = nasa_phm_score(d)
    correlation = float(np.corrcoef(true_rul_for_reg, predicted_rul_for_reg)[0, 1])

    metrics = {
        "subset": subset,
        "n_engines": len(engine_ids),
        "classification": {
            "accuracy": acc,
            "per_class": {
                label: {
                    "precision": float(precision[i]),
                    "recall": float(recall[i]),
                    "f1": float(f1[i]),
                    "support": int(support[i]),
                }
                for i, label in enumerate(labels)
            },
            "macro_f1": float(np.mean(f1)),
            "confusion_matrix": {"labels": labels, "matrix": cm.tolist()},
        },
        "regression": {
            "rmse_cycles": rmse,
            "mae_cycles": mae,
            "r2": r2,
            "pearson_correlation": correlation,
            "nasa_phm_score": phm_score,
            "nasa_phm_score_per_engine": phm_score / len(engine_ids),
        },
    }
    return metrics, true_status, predicted_status, true_rul_for_reg, predicted_rul_for_reg


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-dir",
        default=os.environ.get("CMAPSS_DATA_DIR"),
        help="Path to the folder containing test_FD00X.txt and RUL_FD00X.txt",
    )
    parser.add_argument(
        "--output",
        default=os.path.join(os.path.dirname(__file__), "evaluation", "metrics.json"),
        help="Where to write the JSON metrics report",
    )
    parser.add_argument(
        "--rul-cap",
        type=float,
        default=None,
        help="Clip both true and predicted RUL at this ceiling before computing "
             "regression metrics, matching the standard C-MAPSS benchmark protocol "
             "(most papers cap at 125). Leave unset for uncapped, real-world metrics.",
    )
    args = parser.parse_args()

    if not args.data_dir or not os.path.isdir(args.data_dir):
        print(
            "Error: pass --data-dir /path/to/CMAPSSData or set CMAPSS_DATA_DIR.\n"
            "The folder must contain test_FD001.txt..test_FD004.txt and RUL_FD001.txt..RUL_FD004.txt.",
            file=sys.stderr,
        )
        sys.exit(1)

    backend_dir = os.path.dirname(os.path.abspath(__file__))
    model = load_model(os.path.join(backend_dir, "motor_model_multi.keras"), compile=False)
    feature_scaler = joblib.load(os.path.join(backend_dir, "scaler.pkl"))
    rul_scaler = joblib.load(os.path.join(backend_dir, "rul_scaler.pkl"))
    feature_cols = joblib.load(os.path.join(backend_dir, "feature_columns.pkl"))

    if args.rul_cap:
        print(f"Regression metrics computed with RUL capped at {args.rul_cap} cycles (benchmark protocol).\n")
    else:
        print("Regression metrics computed on uncapped RUL.\n")

    results = {"subsets": {}, "rul_cap": args.rul_cap}
    all_true_status, all_pred_status = [], []
    all_true_rul, all_pred_rul = [], []

    for subset in SUBSETS:
        test_path = os.path.join(args.data_dir, f"test_{subset}.txt")
        if not os.path.exists(test_path):
            print(f"Skipping {subset}: {test_path} not found", file=sys.stderr)
            continue
        print(f"Evaluating {subset}...")
        subset_result, true_status, predicted_status, true_rul, predicted_rul = evaluate_subset(
            args.data_dir, subset, model, feature_scaler, rul_scaler, feature_cols, args.rul_cap
        )
        results["subsets"][subset] = subset_result

        all_true_status.extend(true_status)
        all_pred_status.extend(predicted_status)
        all_true_rul.extend(true_rul.tolist())
        all_pred_rul.extend(predicted_rul.tolist())

    labels = ["Optimal", "Degrading", "Critical"]
    all_true_rul = np.array(all_true_rul)
    all_pred_rul = np.array(all_pred_rul)
    d = all_pred_rul - all_true_rul

    overall = {
        "n_engines": len(all_true_rul),
        "classification": {
            "accuracy": accuracy_score(all_true_status, all_pred_status),
            "macro_f1": float(
                np.mean(
                    precision_recall_fscore_support(
                        all_true_status, all_pred_status, labels=labels, zero_division=0
                    )[2]
                )
            ),
            "classification_report": classification_report(
                all_true_status, all_pred_status, labels=labels, zero_division=0, output_dict=True
            ),
            "confusion_matrix": {
                "labels": labels,
                "matrix": confusion_matrix(all_true_status, all_pred_status, labels=labels).tolist(),
            },
        },
        "regression": {
            "rmse_cycles": float(np.sqrt(mean_squared_error(all_true_rul, all_pred_rul))),
            "mae_cycles": float(mean_absolute_error(all_true_rul, all_pred_rul)),
            "r2": float(r2_score(all_true_rul, all_pred_rul)),
            "pearson_correlation": float(np.corrcoef(all_true_rul, all_pred_rul)[0, 1]),
            "nasa_phm_score": nasa_phm_score(d),
            "nasa_phm_score_per_engine": nasa_phm_score(d) / len(all_true_rul),
        },
    }
    results["overall"] = overall

    os.makedirs(os.path.dirname(args.output), exist_ok=True)
    with open(args.output, "w") as f:
        json.dump(results, f, indent=2)

    print(f"\nWrote metrics to {args.output}\n")
    print("=== Overall (all 4 subsets pooled, n={} engines) ===".format(overall["n_engines"]))
    print(f"Classification accuracy: {overall['classification']['accuracy']:.4f}")
    print(f"Classification macro F1: {overall['classification']['macro_f1']:.4f}")
    print(f"RUL RMSE: {overall['regression']['rmse_cycles']:.2f} cycles")
    print(f"RUL MAE:  {overall['regression']['mae_cycles']:.2f} cycles")
    print(f"RUL R^2:  {overall['regression']['r2']:.4f}")
    print(f"NASA PHM score (total / per-engine): {overall['regression']['nasa_phm_score']:.1f} / "
          f"{overall['regression']['nasa_phm_score_per_engine']:.2f}")
    print("\nPer-subset:")
    for subset, r in results["subsets"].items():
        print(f"  {subset}: acc={r['classification']['accuracy']:.4f}  "
              f"RMSE={r['regression']['rmse_cycles']:.2f}  "
              f"MAE={r['regression']['mae_cycles']:.2f}  "
              f"PHM/engine={r['regression']['nasa_phm_score_per_engine']:.2f}")


if __name__ == "__main__":
    main()
