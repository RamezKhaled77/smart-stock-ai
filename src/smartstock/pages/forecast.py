"""Forecast page (DEC-060, simplified).

Shows a demand forecast for a selected linked product. The page is
read-only: it generates predictions for display only and does not change
inventory, sales, or restocking data.
"""

import pandas as pd
import streamlit as st

from smartstock.database.connection import DatabaseError
from smartstock.i18n import t
from smartstock.ml import model_artifacts
from smartstock.ml.inference import DEFAULT_HORIZON_DAYS, SUPPORTED_HORIZONS
from smartstock.pages.ui import (
    empty_state,
    page_header,
    pill,
    section,
    show_flash,
    strong,
)
from smartstock.services import (
    evaluation_service,
    forecast_service,
    product_service,
)

HORIZON_LABELS = {
    7: "forecast.horizon_7",
    14: "forecast.horizon_14",
    30: "forecast.horizon_30",
}

MODEL_LABELS = {
    "random_forest": "forecast.model_rf",
    "moving_average_7": "forecast.model_ma7",
}


def render() -> None:
    """Render the Forecast page."""
    page_header("query_stats", t("forecast.title"), t("forecast.description"))
    show_flash()

    try:
        products = product_service.list_products()  # active only
    except DatabaseError as error:
        st.error(t("forecast.load_products_error", error=error))
        _render_model_info()
        _render_evaluation()
        return

    if not products:
        empty_state(
            t("forecast.empty_title"),
            t("forecast.empty_message"),
            icon="inventory_2",
        )
        _render_model_info()
        _render_evaluation()
        return

    options = {
        f"{product['name']} ({product['sku']})": product for product in products
    }
    selection = st.selectbox(
        t("forecast.filter_product"), list(options), key="forecast_product"
    )
    horizon = st.radio(
        t("forecast.horizon_label"),
        list(SUPPORTED_HORIZONS),
        format_func=lambda days: t(HORIZON_LABELS[days]),
        index=SUPPORTED_HORIZONS.index(DEFAULT_HORIZON_DAYS),
        horizontal=True,
        key="forecast_horizon",
    )

    product = options[selection]
    _render_link_status(product)

    col1, col2 = st.columns(2)
    generate = col1.button(
        t("forecast.button_generate"),
        key="forecast_generate",
        type="primary",
        icon=":material/rocket_launch:",
    )
    backtest = col2.button(
        t("forecast.backtest_generate"),
        key="forecast_backtest",
        icon=":material/ssid_chart:",
    )

    if generate:
        _render_forecast(product["id"], horizon)
    if backtest:
        _render_backtest(product["id"], horizon)

    _render_model_info()
    _render_evaluation()


def _model_label(code: str) -> str:
    return t(MODEL_LABELS[code]) if code in MODEL_LABELS else code


def _render_link_status(product: dict) -> None:
    linked = product.get("dataset_item_id")
    if linked is None:
        st.info(
            t("forecast.no_link_info", name=product["name"]),
            icon=":material/link_off:",
        )
    else:
        st.markdown(
            f":material/link: {t('forecast.linked_label')}: {strong(str(linked))}",
            unsafe_allow_html=True,
        )


def _render_model_info() -> None:
    """Simple model metadata (no heavy model loading)."""
    section("psychology", t("forecast.section_insights"))
    try:
        summary = evaluation_service.get_evaluation_summary()
    except model_artifacts.ArtifactError as error:
        st.info(t("forecast.importance_unavailable"), icon=":material/psychology:")
        st.caption(str(error))
        return

    st.caption(t("forecast.insights_caption"))
    cols = st.columns(4)
    cols[0].metric(t("forecast.insights_model"), str(summary.get("model_name", "—")))
    cols[1].metric(t("forecast.insights_version"), str(summary.get("model_version", "—")))
    cols[2].metric(t("forecast.insights_trained"), str(summary.get("trained_at", "—")))
    cols[3].metric(
        t("forecast.insights_training_rows"),
        f"{summary.get('training_row_count', 0):,}",
    )
    features = summary.get("feature_names", [])
    if features:
        st.caption(f"{t('forecast.insights_features')}: {', '.join(features)}")


def _render_evaluation() -> None:
    """Stored training-time evaluation metrics (DEC-062)."""
    section("monitoring", t("forecast.section_accuracy"))
    try:
        summary = evaluation_service.get_evaluation_summary()
    except model_artifacts.ArtifactError as error:
        st.info(t("forecast.eval_not_available"), icon=":material/speed:")
        st.caption(str(error))
        return

    st.caption(t("forecast.eval_caption"))
    windows = summary["windows"]
    if windows:
        columns = st.columns(len(windows))
        for index, window in enumerate(windows):
            columns[index].metric(
                window["label"],
                f"MAE {window['mae']}",
                help=t(
                    "forecast.eval_window_help",
                    rmse=window["rmse"],
                    predictions=window["predictions"],
                ),
                icon=":material/monitoring:",
                border=True,
            )
    if summary["baselines"]:
        baselines_text = "; ".join(
            f"{row['label']} {row['mae']}" for row in summary["baselines"]
        )
        st.caption(t("forecast.eval_baselines", baselines=baselines_text))
    st.caption(
        t(
            "forecast.eval_model_caption",
            name=summary["model_name"],
            version=summary["model_version"],
            trained_at=summary["trained_at"],
        )
    )


def _render_forecast(product_id: int, horizon: int) -> None:
    """Generate and display one forecast."""
    try:
        result = forecast_service.get_forecast(product_id, horizon)
    except forecast_service.ProductNotLinkError as error:
        st.info(str(error), icon=":material/link_off:")
        return
    except model_artifacts.ArtifactError as error:
        st.warning(t("forecast.artifact_warning"), icon=":material/pending:")
        st.caption(str(error))
        return
    except forecast_service.ForecastError as error:
        st.info(t("forecast.error_not_available", error=error), icon=":material/info:")
        return
    except (DatabaseError, ValueError) as error:
        st.error(t("forecast.error_generation_failed", error=error))
        return

    section(
        "insights",
        t(
            "forecast.section_result",
            name=result["product"]["name"],
            sku=result["product"]["sku"],
        ),
    )
    st.markdown(
        f'{pill(t("forecast.pill_estimate"), "caution")} {t("forecast.pill_note")}',
        unsafe_allow_html=True,
    )
    st.caption(t("forecast.method_caption", method=_model_label(result["model_used"])))

    rows = result["rows"]
    total = sum(row["predicted_demand"] for row in rows)
    c1, c2, c3 = st.columns(3)
    c1.metric(t("forecast.metric_total", days=result["horizon_days"]), f"{total:.1f}")
    c2.metric(t("forecast.metric_avg_per_day"), f"{total / len(rows):.1f}")
    c3.metric(t("forecast.metric_dataset_item"), result["dataset_item_id"])

    date_label = t("forecast.column_date")
    demand_label = t("forecast.column_predicted")
    table = pd.DataFrame(
        [{date_label: r["forecast_date"], demand_label: r["predicted_demand"]} for r in rows]
    )
    st.dataframe(table, hide_index=True, width="stretch")
    st.caption(t("forecast.rounding_caption"))

    # Simple explainability
    recent = result.get("recent", {})
    observed_days = recent.get("observed_days", 0)
    if result["model_used"] == "random_forest":
        st.info(t("forecast.explain_path_model", days=observed_days), icon=":material/model_training:")
        st.caption(
            t(
                "forecast.explain_recent",
                lag1=recent.get("lag1", "—"),
                lag7=recent.get("lag7", "—"),
                mean7=recent.get("mean7", "—"),
                mean30=recent.get("mean30", "—"),
            )
        )
    else:
        st.info(t("forecast.explain_path_fallback", days=observed_days), icon=":material/insights:")
        st.caption(t("forecast.explain_recent_fallback"))


def _render_backtest(product_id: int, horizon: int) -> None:
    """Display-only actual-vs-predicted backtest (DEC-067, amends DEC-062)."""
    section("ssid_chart", t("forecast.section_backtest"))
    st.caption(t("forecast.backtest_caption"))
    try:
        result = forecast_service.get_backtest(product_id, horizon)
    except forecast_service.ProductNotLinkError as error:
        st.info(str(error), icon=":material/link_off:")
        return
    except model_artifacts.ArtifactError as error:
        st.warning(t("forecast.artifact_warning"), icon=":material/pending:")
        st.caption(str(error))
        return
    except forecast_service.ForecastError as error:
        st.info(t("forecast.backtest_unavailable", error=error), icon=":material/info:")
        return
    except (DatabaseError, ValueError) as error:
        st.error(t("forecast.error_generation_failed", error=error))
        return

    st.caption(t("forecast.backtest_method", method=_model_label(result["model_used"])))
    cols = st.columns(3)
    cols[0].metric(t("forecast.backtest_window"), f"{result['window_start']} → {result['window_end']}")
    cols[1].metric(t("forecast.backtest_mae"), f"{result['mae']:.3f}")
    cols[2].metric(t("forecast.backtest_rmse"), f"{result['rmse']:.3f}")

    chart_df = (
        pd.DataFrame(result["rows"])
        .set_index("date")[["actual", "predicted"]]
        .rename(
            columns={
                "actual": t("forecast.backtest_actual"),
                "predicted": t("forecast.backtest_predicted"),
            }
        )
    )
    st.line_chart(chart_df, width="stretch")

    table = pd.DataFrame(
        [
            {
                t("forecast.column_date"): row["date"],
                t("forecast.backtest_actual"): row["actual"],
                t("forecast.backtest_predicted"): row["predicted"],
                t("forecast.backtest_error"): row["error"],
            }
            for row in result["rows"]
        ]
    )
    st.dataframe(table, hide_index=True, width="stretch")
