"""EDA service: descriptive stats, frequencies, group-by, correlations & relationships."""

from __future__ import annotations

from typing import Any

import pandas as pd

from autodata.shared import WorkspaceStore, df_to_payload, json_safe
from modules import eda, type_detector


class EdaService:
    def __init__(self, store: WorkspaceStore) -> None:
        self._store = store

    def descriptive(self, workspace_id: str) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        num_cols, _ = type_detector.get_numeric_and_categorical_columns(df)
        desc = eda.compute_descriptive_stats(df, num_cols) if num_cols else pd.DataFrame()
        return json_safe({"table": df_to_payload(desc, max_rows=200)})

    def frequency(self, workspace_id: str, column: str, split_delimited: bool, delimiter: str, top_n: int) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        res = eda.compute_frequency_distribution(
            df, column=column, split_delimited=split_delimited, delimiter=delimiter or ";", top_n=top_n
        )
        return json_safe({"meta": res["meta"], "table": df_to_payload(res["table"], max_rows=100)})

    def groupby(self, workspace_id: str, group_cols: list[str], target_cols: list[str], agg_funcs: list[str], min_group_size: int) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        grp_df = eda.compute_groupby_aggregation(
            df, group_cols=group_cols, target_cols=target_cols, agg_funcs=agg_funcs, min_group_size=min_group_size
        )
        return json_safe({"table": df_to_payload(grp_df, max_rows=200)})

    def correlations(self, workspace_id: str, method: str = "pearson") -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        num_cols, _ = type_detector.get_numeric_and_categorical_columns(df)
        corr_mat, top_pairs = eda.compute_correlations(df, num_cols, method=method)
        return json_safe(
            {
                "matrix": df_to_payload(corr_mat.round(3), max_rows=60, include_index=True) if not corr_mat.empty else df_to_payload(pd.DataFrame()),
                "top_pairs": df_to_payload(top_pairs, max_rows=30),
            }
        )

    def relationship(self, workspace_id: str, col_x: str, col_y: str) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        rel = eda.analyze_relationship(df, col_x, col_y)
        out: dict[str, Any] = {k: v for k, v in rel.items() if not isinstance(v, pd.DataFrame)}
        for df_key in ("summary_df", "counts_df", "row_pct_df", "col_pct_df"):
            if df_key in rel:
                out[df_key] = df_to_payload(rel[df_key], max_rows=60, include_index=(df_key != "summary_df"))
        return json_safe(out)
