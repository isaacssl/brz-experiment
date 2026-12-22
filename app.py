"""
Local web app for the Braze Canvas cost scan.

    streamlit run app.py      (or double-click run_app.bat)

All Braze logic lives in scan_canvas.py; this file is only the interface.
"""

from __future__ import annotations

# First: it enables truststore, which must happen before requests is imported.
import scan_canvas as sc

import os
from datetime import date, timedelta

import altair as alt
import pandas as pd
import requests
import streamlit as st
from dotenv import find_dotenv, load_dotenv

TOP = 10


def credentials() -> tuple[str, str]:
    """Like sc.load_credentials(), but asks for a missing key on the page instead of the terminal."""
    load_dotenv(find_dotenv(usecwd=True))
    endpoint = os.environ.get("BRAZE_REST_ENDPOINT", sc.DEFAULT_REST_ENDPOINT)
    api_key = os.environ.get("BRAZE_API_KEY", "")
    if not api_key:
        api_key = st.text_input(
            "Braze API key", type="password", help="Set BRAZE_API_KEY in .env to skip this. Kept in memory only."
        )
    st.caption(f"Endpoint: {endpoint}")
    return endpoint, api_key.strip()


def run_scan(endpoint: str, api_key: str, first: date, last: date, include_archived: bool) -> None:
    start = sc.parse_day(first.isoformat())
    end = sc.parse_day(last.isoformat()).replace(hour=23, minute=59, second=59)
    client = sc.BrazeClient(endpoint, api_key)
    bar = st.progress(0.0, "Listing canvases...")
    try:
        canvases = sc.list_canvases(client, include_archived)
    except (requests.RequestException, RuntimeError) as e:
        bar.empty()
        st.error(f"Could not list the canvases: {e}")
        return

    def on_progress(i: int, total: int, canvas: sc.Canvas) -> None:
        bar.progress((i - 1) / total, f"[{i}/{total}] {canvas.name}")

    results, errors = sc.scan_canvases(client, canvases, sc.split_period(start, end), on_progress)
    bar.empty()
    st.session_state.scan = {"results": results, "errors": errors, "first": first, "last": last}


def cost_inputs(channels: list[str]) -> dict[str, float]:
    st.subheader("Cost per message")
    st.caption("Changing a cost recalculates right away, without calling Braze again.")
    columns = st.columns(4)
    return {
        channel: columns[i % 4].number_input(
            channel,
            min_value=0.0,
            value=float(sc.COST_PER_CHANNEL.get(channel, sc.DEFAULT_COST)),
            step=0.01,
            format="%.4f",
            key=f"cost_{channel}",
        )
        for i, channel in enumerate(channels)
    }


def results_table(results: list[sc.CanvasResult], costs: dict[str, float]) -> pd.DataFrame:
    rows = [
        {
            "canvas_id": r.canvas.id,
            "canvas_name": r.canvas.name,
            "total_messages": r.total_messages,
            "per_channel": "; ".join(f"{c}={q}" for c, q in sorted(r.messages_per_channel.items())),
            "cost": round(sc.compute_cost(r.messages_per_channel, costs), 2),
        }
        for r in results
    ]
    return pd.DataFrame(rows).sort_values("cost", ascending=False, ignore_index=True)


def cost_chart(table: pd.DataFrame) -> alt.Chart:
    blue = "#338ced" if st.context.theme.type == "dark" else "#257de0"
    return (
        alt.Chart(table.head(TOP))
        .mark_bar(color=blue, size=18, cornerRadiusEnd=4)
        .encode(
            x=alt.X("cost:Q", title="Estimated cost", axis=alt.Axis(tickCount=5)),
            # Keyed by id: two canvases can share a name.
            y=alt.Y(
                "canvas_id:N",
                title=None,
                sort=None,
                axis=alt.Axis(labelExpr=label_expr(table.head(TOP)), labelLimit=260),
            ),
            tooltip=[
                alt.Tooltip("canvas_name:N", title="Canvas"),
                alt.Tooltip("cost:Q", title="Cost", format=",.2f"),
                alt.Tooltip("total_messages:Q", title="Messages", format=","),
            ],
        )
        .properties(height=alt.Step(32))
    )


def label_expr(rows: pd.DataFrame) -> str:
    names = rows.set_index("canvas_id")["canvas_name"].to_json(force_ascii=False)
    return f"({names})[datum.value]"


def show_results(scan: dict) -> None:
    results, errors = scan["results"], scan["errors"]
    st.header(f"{scan['first']} to {scan['last']}")
    if errors:
        st.warning(f"{len(errors)} canvases failed, so the totals below are incomplete.")
        with st.expander("Errors"):
            st.dataframe([{"canvas": c.name, "error": e} for c, e in errors], hide_index=True)
    if not results:
        st.info("No results to show.")
        return

    summary = st.container()
    costs = cost_inputs(sorted({c for r in results for c in r.messages_per_channel}))
    table = results_table(results, costs)

    with summary:
        a, b, c = st.columns(3)
        a.metric("Estimated total cost", f"{table['cost'].sum():,.2f}")
        b.metric("Messages", f"{table['total_messages'].sum():,}")
        c.metric("Canvases analyzed", f"{len(table):,}")

    if table["cost"].sum() > 0:
        st.subheader(f"Top {TOP} by cost")
        st.altair_chart(cost_chart(table), width="stretch")

    st.subheader("All canvases")
    st.dataframe(
        table,
        hide_index=True,
        width="stretch",
        column_config={
            "canvas_id": None,
            "canvas_name": "Canvas",
            "total_messages": st.column_config.NumberColumn("Messages", format="localized"),
            "per_channel": "Per channel",
            "cost": st.column_config.NumberColumn("Cost", format="%.2f"),
        },
    )
    st.download_button(
        "Download CSV",
        table.to_csv(index=False).encode("utf-8-sig"),  # BOM so Excel reads accents
        f"canvas_costs_{scan['first']}_{scan['last']}.csv",
        "text/csv",
    )


def page() -> None:
    st.set_page_config(page_title="Braze Canvas costs", layout="wide")
    st.title("Braze Canvas costs")

    last_month_end = date.today().replace(day=1) - timedelta(days=1)
    with st.form("scan_form"):
        endpoint, api_key = credentials()
        a, b = st.columns(2)
        first = a.date_input("First day (UTC)", last_month_end.replace(day=1))
        last = b.date_input("Last day (UTC, inclusive)", last_month_end)
        include_archived = st.checkbox("Include archived canvases")
        submitted = st.form_submit_button("Scan", type="primary")
        st.caption("One request per canvas for every 13 days. Changing anything on the page stops a running scan.")

    if submitted:
        st.session_state.pop("scan", None)
        if not api_key:
            st.error("Enter the Braze API key.")
        elif first > last:
            st.error("The first day must not be after the last day.")
        else:
            run_scan(endpoint, api_key, first, last, include_archived)

    if "scan" in st.session_state:
        show_results(st.session_state.scan)


page()
