"""Forecast page (Forecast-page task, DEC-060).

Selects an operational product, links it to its dataset item's
imported history, and shows demand forecasts for chosen horizons
(7/14/30 days, DEC-026). Predictions come from the inference module
through the forecast service — this page is rendering and input
collection, read-only like every other page (prediction-logic §12).

Feature 1 (explainability + model insights): shows global model
insights and a plain-language explanation of the generated forecast.
Feature 2 (comparison + batch summary): compares horizons and generates
a read-only batch summary across linked active products.
"""

from pathlib import Path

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


@st.cache_data(show_spinner=False)
def _cached_model_insights(artifacts_dir: str) -> dict:
    """Cache expensive model-insight loading by artifact directory."""
    return evaluation_service.get_model_insights(Path(artifacts_dir))


def render() -> None:
    """Render the Forecast page."""
    page_header(
        "query_stats",
        t("forecast.title"),
        t("forecast.description"),
    )
    show_flash()

    try:
        products = product_service.list_products()  # active only
    except DatabaseError as error:
        st.error(t("forecast.load_products_error", error=error))
        _render_model_insights()
        _render_evaluation()
        return

    if not products:
        empty_state(
            t("forecast.empty_title"),
            t("forecast.empty_message"),
            icon="inventory_2",
        )
        _render_model_insights()
        _render_evaluation()
        return

    options = {
        f"{product['name']} ({product['sku']})": product
        for product in products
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

    actions = st.columns(4)
    generate = actions[0].button(
        t("forecast.button_generate"),
        key="forecast_generate",
        type="primary",
        icon=":material/rocket_launch:",
    )
    compare = actions[1].button(
        t("forecast.compare_generate"),
        key="forecast_compare",
        icon=":material/compare_arrows:",
    )
    backtest = actions[2].button(
        t("forecast.backtest_generate"),
        key="forecast_backtest",
        icon=":material/ssid_chart:",
    )
    batch_horizon = st.selectbox(
        t("forecast.batch_horizon_label"),
        list(SUPPORTED_HORIZONS),
        format_func=lambda days: t(HORIZON_LABELS[days]),
        index=SUPPORTED_HORIZONS.index(DEFAULT_HORIZON_DAYS),
        key="forecast_batch_horizon",
    )
    batch = actions[3].button(
        t("forecast.batch_generate"),
        key="forecast_batch",
        icon=":material/playlist_add_check:",
    )

    if generate:
        _render_forecast(product["id"], horizon)
    if compare:
        _render_comparison(product["id"])
    if backtest:
        _render_backtest(product["id"], horizon)
    if batch:
        _render_batch_summary(products, batch_horizon)

    _render_model_insights()
    _render_evaluation()


def _render_model_insights() -> None:
    """Model metadata and global feature importances (Feature 1)."""
    section("psychology", t("forecast.section_insights"))
    try:
        insights = _cached_model_insights(
            str(evaluation_service.ARTIFACTS_DIR)
        )
    except model_artifacts.ArtifactError as error:
        st.info(t("forecast.importance_unavailable"), icon=":material/psychology:")
        st.caption(str(error))
        return

    st.caption(t("forecast.insights_caption"))
    cols = st.columns(4)
    cols[0].metric(
        t("forecast.insights_model"),
        str(insights.get("model_name", "—")),
        icon=":material/model_training:",
        border=True,
    )
    cols[1].metric(
        t("forecast.insights_version"),
        str(insights.get("model_version", "—")),
        icon=":material/tag:",
        border=True,
    )
    cols[2].metric(
        t("forecast.insights_training_rows"),
        f"{insights.get('training_row_count', 0):,}",
        icon=":material/table_rows:",
        border=True,
    )
    cols[3].metric(
        t("forecast.insights_features"),
        str(len(insights.get("feature_names", []))),
        icon=":material/tune:",
        border=True,
    )

    st.caption(
        t(
            "forecast.eval_model_caption",
            name=insights["model_name"],
            version=insights["model_version"],
            trained_at=insights["trained_at"],
        )
    )

    importances = insights.get("feature_importances", [])
    if not importances:
        st.info(t("forecast.importance_unavailable"), icon=":material/insights:")
        return

    st.markdown(f"**{t('forecast.importance_title')}**")
    imp_df = pd.DataFrame(
        [
            {
                t("forecast.importance_feature"): row["feature"],
                t("forecast.importance_value"): round(
                    row["importance"] * 100, 2
                ),
            }
            for row in importances
        ]
    )
    st.dataframe(
        imp_df,
        hide_index=True,
        width="stretch",
        column_config={
            t("forecast.importance_value"): st.column_config.NumberColumn(
                t("forecast.importance_value"), format="%.2f%%"
            )
        },
    )
    st.caption(t("forecast.importance_note"))


def _render_evaluation() -> None:
    """TASK-042: stored, training-time evaluation metrics."""
    section("monitoring", t("forecast.section_accuracy"))
    try:
        summary = evaluation_service.get_evaluation_summary()
    except model_artifacts.ArtifactError as error:
        st.info(
            t("forecast.eval_not_available"),
            icon=":material/speed:",
        )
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
            f"{row['label']} {row['mae']}"
            for row in summary["baselines"]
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


def _render_link_status(product: dict) -> None:
    """Show whether the selected product can be forecast at all."""
    linked = product.get("dataset_item_id")
    if linked is None:
        st.info(
            t("forecast.no_link_info", name=product["name"]),
            icon=":material/link_off:",
        )
    else:
        st.markdown(
            f":material/link: {t('forecast.linked_label')}: "
            f"{strong(str(linked))}",
            unsafe_allow_html=True,
        )


def _model_label(code: str) -> str:
    return t(MODEL_LABELS[code]) if code in MODEL_LABELS else code


def _render_forecast(product_id: int, horizon: int) -> None:
    """Generate and display the forecast (service handles all errors)."""
    try:
        result = forecast_service.get_forecast(product_id, horizon)
    except forecast_service.ProductNotLinkError as error:
        st.info(str(error), icon=":material/link_off:")
        return
    except model_artifacts.ArtifactError as error:
        st.warning(
            t("forecast.artifact_warning"),
            icon=":material/pending:",
        )
        st.caption(str(error))
        return
    except forecast_service.ForecastError as error:
        st.info(
            t("forecast.error_not_available", error=error),
            icon=":material/info:",
        )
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
        f'{pill(t("forecast.pill_estimate"), "caution")} '
        + t("forecast.pill_note"),
        unsafe_allow_html=True,
    )
    method_label = _model_label(result["model_used"])
    st.caption(t("forecast.method_caption", method=method_label))

    rows = result["rows"]
    total = sum(row["predicted_demand"] for row in rows)
    columns = st.columns(3)
    columns[0].metric(
        t("forecast.metric_total", days=result["horizon_days"]),
        f"{total:.1f}",
        icon=":material/trending_up:",
        border=True,
    )
    columns[1].metric(
        t("forecast.metric_avg_per_day"),
        f"{total / len(rows):.1f}",
        icon=":material/calendar_month:",
        border=True,
    )
    columns[2].metric(
        t("forecast.metric_dataset_item"),
        result["dataset_item_id"],
        icon=":material/dataset:",
        border=True,
    )

    date_label = t("forecast.column_date")
    demand_label = t("forecast.column_predicted")
    table = pd.DataFrame(
        [
            {
                date_label: row["forecast_date"],
                demand_label: row["predicted_demand"],
            }
            for row in rows
        ]
    )
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            demand_label: st.column_config.NumberColumn(
                demand_label, format="%.1f",
            ),
        },
    )
    st.caption(t("forecast.rounding_caption"))
    _render_explainability(result)


def _render_explainability(result: dict) -> None:
    """Plain-language explanation for a generated forecast (Feature 1)."""
    section("lightbulb", t("forecast.section_explain"))
    st.caption(t("forecast.explain_caption"))
    recent = result.get("recent", {})
    observed_days = recent.get("observed_days", 0)
    if result["model_used"] == "random_forest":
        st.info(
            t("forecast.explain_path_model", days=observed_days),
            icon=":material/model_training:",
        )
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
        st.info(
            t("forecast.explain_path_fallback", days=observed_days),
            icon=":material/insights:",
        )
        st.caption(t("forecast.explain_recent_fallback"))


def _render_comparison(product_id: int) -> None:
    """Compare 7/14/30-day horizons for one product (Feature 2)."""
    section("compare_arrows", t("forecast.section_compare"))
    st.caption(t("forecast.compare_caption"))
    rows = []
    for horizon in SUPPORTED_HORIZONS:
        try:
            result = forecast_service.get_forecast(product_id, horizon)
            total = sum(row["predicted_demand"] for row in result["rows"])
            rows.append(
                {
                    t("forecast.compare_horizon"): t(HORIZON_LABELS[horizon]),
                    t("forecast.compare_total"): round(total, 1),
                    t("forecast.compare_avg"): round(total / horizon, 2),
                    t("forecast.compare_method"): _model_label(
                        result["model_used"]
                    ),
                }
            )
        except Exception as error:  # noqa: BLE001 - show per-horizon status
            rows.append(
                {
                    t("forecast.compare_horizon"): t(HORIZON_LABELS[horizon]),
                    t("forecast.compare_total"): None,
                    t("forecast.compare_avg"): None,
                    t("forecast.compare_method"): str(error),
                }
            )
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def _render_batch_summary(products: list[dict], horizon: int) -> None:
    """Batch forecast for all linked active products (Feature 2)."""
    section("playlist_add_check", t("forecast.section_batch"))
    st.caption(t("forecast.batch_caption"))
    rows = []
    try:
        for product in products:
            if product.get("dataset_item_id") is None:
                continue
            entry = {
                t("forecast.batch_product"): product["name"],
                t("forecast.batch_sku"): product["sku"],
            }
            try:
                result = forecast_service.get_forecast(
                    product["id"], horizon
                )
                total = sum(
                    row["predicted_demand"] for row in result["rows"]
                )
                entry[t("forecast.batch_total")] = round(total, 1)
                entry[t("forecast.batch_avg")] = round(total / horizon, 2)
                entry[t("forecast.batch_method")] = _model_label(
                    result["model_used"]
                )
                entry[t("forecast.batch_status")] = t("forecast.batch_ok")
            except Exception as error:  # noqa: BLE001 - batch should continue
                entry[t("forecast.batch_total")] = None
                entry[t("forecast.batch_avg")] = None
                entry[t("forecast.batch_method")] = "—"
                entry[t("forecast.batch_status")] = str(error)
            rows.append(entry)
    except Exception as error:  # noqa: BLE001
        st.error(t("forecast.batch_error", error=error))
        return

    if not rows:
        st.info(t("forecast.batch_empty"), icon=":material/info:")
        return

    table = pd.DataFrame(rows)
    total_label = t("forecast.batch_total")
    if total_label in table.columns:
        table = table.sort_values(
            by=total_label, ascending=False, na_position="last"
        )
    st.dataframe(table, hide_index=True, width="stretch")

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
        st.info(
            t("forecast.backtest_unavailable", error=error),
            icon=":material/info:",
        )
        return
    except (DatabaseError, ValueError) as error:
        st.error(t("forecast.error_generation_failed", error=error))
        return

    st.caption(t("forecast.backtest_method", method=_model_label(result["model_used"])))
    cols = st.columns(3)
    cols[0].metric(
        t("forecast.backtest_window"),
        f"{result['window_start']} → {result['window_end']}",
        icon=":material/date_range:",
        border=True,
    )
    cols[1].metric(
        t("forecast.backtest_mae"),
        f"{result['mae']:.3f}",
        icon=":material/straighten:",
        border=True,
    )
    cols[2].metric(
        t("forecast.backtest_rmse"),
        f"{result['rmse']:.3f}",
        icon=":material/square_foot:",
        border=True,
    )

    chart_df = pd.DataFrame(result["rows"]).set_index("date")[
        ["actual", "predicted"]
    ].rename(
        columns={
            "actual": t("forecast.backtest_actual"),
            "predicted": t("forecast.backtest_predicted"),
        }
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
