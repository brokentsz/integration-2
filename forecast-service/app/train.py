"""Train the model, evaluate it honestly and persist the artifact.

Evaluation protocol
-------------------
1. **In-sample** metrics (model scored on its own training data) are kept
   only for comparison with the original implementation. They are optimistic.
2. **Hold-out** metrics: 80/20 train/test split; the model is fitted on the
   80 % part and scored on the unseen 20 %.
3. **5-fold cross-validation**: mean +- std of R2 and MAE over the folds,
   a more stable estimate than a single split.

The artifact that is persisted is refitted on *all* data (standard practice
once the evaluation is done: the final model should see every example).
"""

from pathlib import Path

import joblib
import numpy as np
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import KFold, cross_validate, train_test_split

from .model import (
    CAT,
    NUM,
    TARGET,
    build_pipeline,
    load_training_data,
    train_model,
)

ARTIFACTS = Path(__file__).resolve().parent.parent / "artifacts"

TEST_SIZE = 0.2
N_SPLITS = 5
SEED = 42


def evaluate(df) -> dict[str, float]:
    """Return in-sample, hold-out and cross-validated metrics."""
    X, y = df[NUM + CAT], df[TARGET]

    # --- in-sample (baseline, optimistic) ---------------------------------
    full_model = train_model(df)
    pred_full = full_model.predict(X)
    in_r2 = r2_score(y, pred_full)
    in_mae = mean_absolute_error(y, pred_full)

    # --- hold-out ----------------------------------------------------------
    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=TEST_SIZE, random_state=SEED
    )
    holdout_model = build_pipeline().fit(X_tr, y_tr)
    ho_r2_train = r2_score(y_tr, holdout_model.predict(X_tr))
    ho_r2 = r2_score(y_te, holdout_model.predict(X_te))
    ho_mae = mean_absolute_error(y_te, holdout_model.predict(X_te))

    # --- cross-validation --------------------------------------------------
    cv = cross_validate(
        build_pipeline(),
        X,
        y,
        cv=KFold(n_splits=N_SPLITS, shuffle=True, random_state=SEED),
        scoring={"r2": "r2", "mae": "neg_mean_absolute_error"},
    )

    return {
        "n_rows": len(df),
        "in_r2": in_r2,
        "in_mae": in_mae,
        "ho_r2_train": ho_r2_train,
        "ho_r2": ho_r2,
        "ho_mae": ho_mae,
        "cv_r2_mean": float(np.mean(cv["test_r2"])),
        "cv_r2_std": float(np.std(cv["test_r2"])),
        "cv_mae_mean": float(-np.mean(cv["test_mae"])),
        "cv_mae_std": float(np.std(cv["test_mae"])),
    }


def report(m: dict[str, float]) -> None:
    print(f"[train] rows: {m['n_rows']}")
    print(
        f"[train] in-sample (optimistic): "
        f"R2={m['in_r2']:.4f}, MAE={m['in_mae']:.0f} USD"
    )
    print(
        f"[train] hold-out {int((1 - TEST_SIZE) * 100)}/"
        f"{int(TEST_SIZE * 100)}: "
        f"R2={m['ho_r2']:.4f} (train R2={m['ho_r2_train']:.4f}), "
        f"MAE={m['ho_mae']:.0f} USD"
    )
    print(
        f"[train] {N_SPLITS}-fold CV: "
        f"R2={m['cv_r2_mean']:.4f} +- {m['cv_r2_std']:.4f}, "
        f"MAE={m['cv_mae_mean']:.0f} +- {m['cv_mae_std']:.0f} USD"
    )
    gap = m["in_r2"] - m["cv_r2_mean"]
    print(
        f"[train] R2 gap in-sample vs CV: {gap:+.4f}, "
        f"MAE change: {m['cv_mae_mean'] - m['in_mae']:+.0f} USD"
    )


def main() -> None:
    """Evaluate on unseen data, refit on all data, persist the artifact."""
    df = load_training_data()

    report(evaluate(df))

    model = train_model(df)  # final model: fitted on all data

    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    artifact_path = ARTIFACTS / "model.pkl"
    joblib.dump(model, artifact_path)

    print(f"[train] artifact persisted: {artifact_path}")


if __name__ == "__main__":
    main()
