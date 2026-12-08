"""Analytics page: charts over pipeline runs and stored content."""
from __future__ import annotations

import plotly.express as px
import streamlit as st

from core_kit.exporters import export_csv
from core_kit.settings import Settings
from core_kit.sqlite_store import SQLiteStore
from modules.analytics.metrics import runs_dataframe, table_counts


def render(store: SQLiteStore, settings: Settings) -> None:
    """Render analytics."""
    st.title("📈 Analytics")

    counts = table_counts(store)
    st.plotly_chart(
        px.bar(x=list(counts), y=list(counts.values()), labels={"x": "Table", "y": "Rows"},
               title="Stored records"),
    )

    runs = runs_dataframe(store)
    if runs.empty:
        st.info("No agent runs yet. Run the Research Factory to populate analytics.")
        return

    c1, c2 = st.columns(2)
    per_day = runs.groupby("day").size().reset_index(name="runs")
    c1.plotly_chart(px.line(per_day, x="day", y="runs", markers=True, title="Runs per day"))
    by_status = runs.groupby("status").size().reset_index(name="runs")
    c2.plotly_chart(px.pie(by_status, names="status", values="runs", title="Run outcomes"))

    st.subheader("Run history")
    st.dataframe(runs.drop(columns=["day"]), hide_index=True)
    if st.button("Export runs to CSV"):
        st.success(f"Saved to {export_csv(runs, 'agent_runs')}")
