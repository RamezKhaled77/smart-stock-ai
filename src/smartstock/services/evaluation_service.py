"""Application service for model evaluation and insight display.

Read-only. Metadata is always cheap to load; the full model is loaded
only when feature importances are explicitly requested (it is a large
joblib artifact).
"""

from pathlib import Path

import config
from smartstock.i18n import t
from smartstock.ml import model_artifacts
from smartstock.ml.features import FEATURE_COLUMNS

ARTIFACTS_DIR = Path(config.MODELS_DIR) / "artifacts"

# Maps stored metadata keys to i18n keys; the display label is
# translated at read time so the active session language decides the
# wording (v1.1, DEC-066 amendment). An unknown key falls through to
# the raw key, exactly like the previous English-only behavior.
WINDOW_LABELS = {
    "validation_window": "svc.evaluation.window_validation",
    "test_window": "svc.evaluation.window_test",
}

BASELINE_LABELS = {
    "naive_validation": "svc.evaluation.baseline_naive",
    "moving_average_7_validation": "svc.evaluation.baseline_ma7",
}


def get_evaluation_summary(
    artifacts_dir: Path | None = None,
) -> dict:
    """Stored evaluation metrics for display.

    Args:
        artifacts_dir: Artifact directory; defaults to this module's
            ``ARTIFACTS_DIR`` (patchable in tests).

    Returns:
        Dictionary with ``model_name``, ``model_version``,
        ``trained_at``, ``windows`` (list of ``{"label", "mae", "rmse",
        "predictions"}``, validation first), ``baselines`` (list of
        ``{"label", "mae"}``), ``dataset_reference``,
        ``feature_names``, and ``training_row_count``.

    Raises:
        ArtifactError: If the metadata is missing or unreadable.
    """
    if artifacts_dir is None:
        artifacts_dir = ARTIFACTS_DIR
    metadata = model_artifacts.load_model_metadata(artifacts_dir)
    evaluation = metadata["evaluation_metrics"]

    windows = []
    for key in ("validation_window", "test_window"):
        window = evaluation.get(key)
        if not window:
            continue
        windows.append(
            {
                "label": t(WINDOW_LABELS.get(key, key)),
                "mae": window.get("mae"),
                "rmse": window.get("rmse"),
                "predictions": window.get("predictions"),
            }
        )

    baselines = []
    reference = evaluation.get("baselines_for_reference", {})
    for key, label in BASELINE_LABELS.items():
        if key in reference:
            baselines.append({"label": t(label), "mae": reference[key]})

    training = metadata.get("training_configuration", {})
    return {
        "model_name": metadata["model_name"],
        "model_version": metadata["model_version"],
        "trained_at": metadata["training_timestamp_utc"],
        "windows": windows,
        "baselines": baselines,
        "dataset_reference": metadata["dataset_reference"],
        "feature_names": metadata.get("feature_names", list(FEATURE_COLUMNS)),
        "training_row_count": training.get("training_row_count"),
        "training_window": training.get("training_window"),
    }


def get_model_insights(
    artifacts_dir: Path | None = None,
) -> dict:
    """Model metadata plus global feature importances.

    Loads the full model artifact so it can read
    ``feature_importances_`` (Random Forest). The caller should cache the
    result when used in a UI render path because loading the joblib model
    is expensive.

    Returns:
        Summary dict (same base keys as :func:`get_evaluation_summary`)
        plus ``feature_importances``: a list of
        ``{"feature", "importance"}`` sorted descending, or an empty list
        when the model does not expose importances.
    """
    if artifacts_dir is None:
        artifacts_dir = ARTIFACTS_DIR
    summary = get_evaluation_summary(artifacts_dir)
    model, metadata = model_artifacts.load_model_artifact(artifacts_dir)
    names = metadata.get("feature_names", list(FEATURE_COLUMNS))
    raw = getattr(model, "feature_importances_", None)
    importances = []
    if raw is not None:
        pairs = sorted(
            zip(names, [float(value) for value in raw]),
            key=lambda item: item[1],
            reverse=True,
        )
        importances = [
            {"feature": feature, "importance": importance}
            for feature, importance in pairs
        ]
    summary["feature_importances"] = importances
    return summary
