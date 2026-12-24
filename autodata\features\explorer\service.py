"""Explorer service: schema overview, head/tail preview, summaries & filtering."""

from __future__ import annotations

from typing import Any, Callable

import pandas as pd

from autodata.shared import WorkspaceStore, df_to_payload, json_safe
from modules import eda, exporter, type_detector

from .filters import apply_filters, build_filter_metadata


class ExplorerService:
    def __init__(self, store: WorkspaceStore, memory_reader: Callable[[pd.DataFrame], str]) -> None:
        self._store = store
        self._memory_reader = memory_reader

    def get_explorer_view(self, workspace_id: str, n: int = 10) -> dict[str, Any]:
        ws = self._store.get(workspace_id)
        df = ws.cleaned_df
        n = max(1, min(100, int(n)))
        schema = type_detector.analyze_schema(df, ws.missing_tokens)
        num_cols, cat_cols = type_detector.get_numeric_and_categorical_columns(df)
        desc_df = eda.compute_descriptive_stats(df, num_cols) if num_cols else pd.DataFrame()
        cat_desc = (
            df[cat_cols].astype("object").describe().T.reset_index().rename(columns={"index": "Column"})
            if cat_cols
            else pd.DataFrame()
        )
        return json_safe(
            {
                "rows": int(df.shape[0]),
                "cols": int(df.shape[1]),
                "memory_readable": self._memory_reader(df),
                "meta": ws.dataset_meta or {},
                "overview": df_to_payload(schema["overview_df"], max_rows=300),
                "numeric_cols": num_cols,
                "categorical_cols": cat_cols,
                "head": df_to_payload(df.head(n), max_rows=n),
                "tail": df_to_payload(df.tail(n), max_rows=n),
                "descriptive": df_to_payload(desc_df, max_rows=200),
                "categorical_summary": df_to_payload(cat_desc, max_rows=200),
                "filter_meta": build_filter_metadata(df),
            }
        )

    def filter_preview(self, workspace_id: str, filters: dict[str, Any]) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        filtered = apply_filters(df, filters)
        return json_safe(
            {
                "matched_rows": int(len(filtered)),
                "total_rows": int(len(df)),
                "pct": round(len(filtered) / max(len(df), 1) * 100.0, 2),
                "preview": df_to_payload(filtered, max_rows=150),
            }
        )

    def filter_csv_bytes(self, workspace_id: str, filters: dict[str, Any]) -> bytes:
        df = self._store.get(workspace_id).cleaned_df
        return exporter.dataframe_to_csv_bytes(apply_filters(df, filters))
