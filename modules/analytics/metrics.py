"""Metric queries used by the analytics page."""
from __future__ import annotations

import pandas as pd

from core_kit.sqlite_store import SQLiteStore


def runs_dataframe(store: SQLiteStore) -> pd.DataFrame:
    """All agent runs with a parsed start date and duration in seconds."""
    df = store.query_df(
        "SELECT id, pipeline, topic, model, status, started_at, finished_at FROM agent_runs"
    )
    if df.empty:
        return df
    df["started_at"] = pd.to_datetime(df["started_at"], errors="coerce", format="mixed")
    df["finished_at"] = pd.to_datetime(df["finished_at"], errors="coerce", format="mixed")
    df["duration_s"] = (df["finished_at"] - df["started_at"]).dt.total_seconds()
    df["day"] = df["started_at"].dt.date
    return df


def table_counts(store: SQLiteStore) -> dict[str, int]:
    """Row counts for the main tables."""
    tables = ["projects", "agent_runs", "reports", "documents", "mcp_servers", "media_items", "generated_images"]
    return {table: store.count(table) for table in tables}
