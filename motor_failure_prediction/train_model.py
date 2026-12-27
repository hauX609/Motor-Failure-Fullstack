"""
Trains the multi-output (status classification + RUL regression) LSTM on the
NASA C-MAPSS dataset and saves the artifacts served in production.

Fixes two correctness bugs found in the original training script (formerly
data.py) by evaluate_model.py's held-out evaluation:

1. Cross-subset engine_id collisions. FD001-FD004 each number engines
   starting at 1, so concatenating the four subsets and grouping by the raw
   engine_id merged unrelated engines from different subsets into one
   "unit" (wrong RUL labels, and sequences built from frames that jump
   between unrelated engines). Fixed by tagging every engine with its
   subset before grouping.
2. Train/validation leakage. Keras's validation_split slices the last 20%
   of the sequence array; since sequences from the same engine overlap
   heavily, validation windows were highly correlated with training
   windows from the same engines, so validation metrics didn't reflect
   performance on unseen engines. Fixed with a per-engine (group) split.

Also adds per-sample class weighting for the classification head, since
"Optimal" cycles vastly outnumber "Critical" ones and the unweighted model
learned to just predict "Optimal".

Usage:
    python3 train_model.py --data-dir /path/to/CMAPSSData
    CMAPSS_DATA_DIR=/path/to/CMAPSSData python3 train_model.py
"""

import argparse
import os

import joblib
import numpy as np
import pandas as pd
from sklearn.preprocessing import MinMaxScaler
from sklearn.utils.class_weight import compute_class_weight
from tensorflow.keras.layers import LSTM, Dense, Dropout, Input
from tensorflow.keras.models import Model
from tensorflow.keras.utils import to_categorical

SEQUENCE_LENGTH = 50
RUL_THRESHOLD_CRITICAL = 15
RUL_THRESHOLD_DEGRADING = 50
STATUS_MAP = {"Optimal": 0, "Degrading": 1, "Critical": 2}
TRAINING_FILES = ["train_FD001.txt", "train_FD002.txt", "train_FD003.txt", "train_FD004.txt"]
COLUMNS = ["engine_id", "cycle", "setting1", "setting2", "setting3"] + [f"s{i}" for i in range(1, 22)]


def create_label(rul: float) -> str:
    if rul <= RUL_THRESHOLD_CRITICAL:
        return "Critical"
    if rul <= RUL_THRESHOLD_DEGRADING:
        return "Degrading"
    return "Optimal"


def load_training_data(data_dir: str) -> pd.DataFrame:
    frames = []
    for file_name in TRAINING_FILES:
        subset = file_name.replace("train_", "").replace(".txt", "")
        df = pd.read_csv(os.path.join(data_dir, file_name), sep=r"\s+", header=None, names=COLUMNS)
        # Each subset numbers engines starting at 1, so a raw engine_id is
        # only unique within its own subset. Build a globally unique key.
        df["unit_id"] = subset + "_" + df["engine_id"].astype(str)
        frames.append(df)
    df_train = pd.concat(frames, ignore_index=True)
    print(f"\nAll data loaded. Shape: {df_train.shape}")
    return df_train


def build_sequences(df: pd.DataFrame, cols_to_scale):
    """Build fixed-length sliding windows per unit_id (never crossing
    engine/subset boundaries), returning sequences alongside the unit_id
    each one belongs to so a group-aware split can be done afterward."""
    sequences, labels_class, labels_reg, unit_ids = [], [], [], []
    for unit_id in df["unit_id"].unique():
        engine_df = df[df["unit_id"] == unit_id]
        values = engine_df[cols_to_scale].values
        status_codes = engine_df["status_code"].values
        rul_scaled = engine_df["RUL_scaled"].values
        for i in range(len(engine_df) - SEQUENCE_LENGTH):
            sequences.append(values[i:i + SEQUENCE_LENGTH])
            labels_class.append(status_codes[i + SEQUENCE_LENGTH])
            labels_reg.append(rul_scaled[i + SEQUENCE_LENGTH])
            unit_ids.append(unit_id)
    return (
        np.array(sequences),
        np.array(labels_class),
        np.array(labels_reg),
        np.array(unit_ids),
    )


def group_train_val_split(unit_ids: np.ndarray, val_fraction: float = 0.2, seed: int = 42):
    """Split by unique engine (unit_id), not by individual window, so no
    engine's cycles appear in both train and validation."""
    rng = np.random.default_rng(seed)
    unique_units = unit_ids.copy()
    unique_units = np.unique(unique_units)
    rng.shuffle(unique_units)
    n_val = max(1, int(len(unique_units) * val_fraction))
    val_units = set(unique_units[:n_val])
    is_val = np.array([u in val_units for u in unit_ids])
    return ~is_val, is_val


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default=os.environ.get("CMAPSS_DATA_DIR", "DataSet/CMAPSSData/"))
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument(
        "--rul-cap",
        type=float,
        default=125.0,
        help="Ceiling applied to the RUL regression target before scaling (standard "
             "C-MAPSS practice: sensor data can't distinguish an engine with 300 "
             "cycles left from one with 400, so the target is capped at a ceiling "
             "instead of asking the model to learn an unlearnable range). Pass 0 "
             "or a negative number to disable capping.",
    )
    args = parser.parse_args()

    df_train = load_training_data(args.data_dir)

    max_cycles = df_train.groupby("unit_id")["cycle"].max().reset_index()
    max_cycles.columns = ["unit_id", "max_cycle"]
    df_train = pd.merge(df_train, max_cycles, on="unit_id", how="left")
    df_train["RUL"] = df_train["max_cycle"] - df_train["cycle"]
    # Status labels use the true (uncapped) RUL -- the cap only affects the
    # regression target below, not the classification thresholds.
    df_train["status"] = df_train["RUL"].apply(create_label)
    df_train["status_code"] = df_train["status"].map(STATUS_MAP)

    if args.rul_cap and args.rul_cap > 0:
        print(f"\nCapping RUL regression target at {args.rul_cap} cycles.")
        df_train["RUL_for_scaling"] = df_train["RUL"].clip(upper=args.rul_cap)
    else:
        df_train["RUL_for_scaling"] = df_train["RUL"]

    cols_to_exclude = [
        "engine_id", "unit_id", "cycle", "max_cycle", "RUL", "RUL_for_scaling",
        "status", "status_code",
    ]
    cols_to_scale = [col for col in df_train.columns if col not in cols_to_exclude]
    print(f"Columns to be scaled: {cols_to_scale}")
    print("Status distribution (cycle-level):")
    print(df_train["status"].value_counts())

    feature_scaler = MinMaxScaler()
    df_train[cols_to_scale] = feature_scaler.fit_transform(df_train[cols_to_scale])

    rul_scaler = MinMaxScaler()
    df_train["RUL_scaled"] = rul_scaler.fit_transform(df_train[["RUL_for_scaling"]])

    X, y_class, y_reg, unit_ids = build_sequences(df_train, cols_to_scale)
    print(f"\nShape of X (sequences): {X.shape}")
    print(f"Shape of y_class (status labels): {y_class.shape}")
    print(f"Shape of y_reg (RUL labels): {y_reg.shape}")

    train_mask, val_mask = group_train_val_split(unit_ids)
    print(f"\nTrain windows: {train_mask.sum()} (from {len(set(unit_ids[train_mask]))} engines)")
    print(f"Val windows:   {val_mask.sum()} (from {len(set(unit_ids[val_mask]))} engines)")

    X_train, X_val = X[train_mask], X[val_mask]
    y_class_train, y_class_val = y_class[train_mask], y_class[val_mask]
    y_reg_train, y_reg_val = y_reg[train_mask], y_reg[val_mask]

    class_weights = compute_class_weight(
        class_weight="balanced", classes=np.array([0, 1, 2]), y=y_class_train
    )
    class_weight_map = {i: w for i, w in enumerate(class_weights)}
    print(f"\nClass weights (to counter Optimal-cycle dominance): {class_weight_map}")
    sample_weights_train = np.array([class_weight_map[label] for label in y_class_train])

    y_class_train_oh = to_categorical(y_class_train, num_classes=3)
    y_class_val_oh = to_categorical(y_class_val, num_classes=3)

    input_layer = Input(shape=(X.shape[1], X.shape[2]))
    shared_lstm = LSTM(units=100, return_sequences=True)(input_layer)
    shared_lstm = Dropout(0.2)(shared_lstm)
    shared_lstm = LSTM(units=50)(shared_lstm)
    shared_lstm = Dropout(0.2)(shared_lstm)

    class_head = Dense(10, activation="relu")(shared_lstm)
    class_output = Dense(3, activation="softmax", name="class_output")(class_head)

    reg_head = Dense(10, activation="relu")(shared_lstm)
    reg_output = Dense(1, activation="relu", name="reg_output")(reg_head)

    model = Model(inputs=input_layer, outputs=[class_output, reg_output])
    model.compile(
        optimizer="adam",
        loss={"class_output": "categorical_crossentropy", "reg_output": "mean_squared_error"},
        metrics={"class_output": "accuracy", "reg_output": "mae"},
    )
    model.summary()

    print("\nStarting multi-output model training (grouped split, class-weighted)...")
    model.fit(
        X_train,
        {"class_output": y_class_train_oh, "reg_output": y_reg_train},
        sample_weight={
            "class_output": sample_weights_train,
            "reg_output": np.ones(len(y_reg_train)),
        },
        validation_data=(
            X_val,
            {"class_output": y_class_val_oh, "reg_output": y_reg_val},
        ),
        epochs=args.epochs,
        batch_size=64,
    )
    print("Model training complete.")

    shap_background_sample = X_train[:100]
    joblib.dump(shap_background_sample, "shap_background.pkl")

    model.save("motor_model_multi.keras")
    joblib.dump(feature_scaler, "scaler.pkl")
    joblib.dump(rul_scaler, "rul_scaler.pkl")
    joblib.dump(cols_to_scale, "feature_columns.pkl")

    print("\nAll assets saved: motor_model_multi.keras, scaler.pkl, rul_scaler.pkl, "
          "feature_columns.pkl, shap_background.pkl")


if __name__ == "__main__":
    main()
