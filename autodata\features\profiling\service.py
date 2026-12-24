"""Profiling service: automated 0-100 data quality auditing & schema inspection."""

from __future__ import annotations

from typing import Any, Callable

import pandas as pd

from autodata.shared import WorkspaceStore, df_to_payload, json_safe
from modules import quality, type_detector


class ProfilingService:
    def __init__(self, store: WorkspaceStore, has_cleaning_steps: Callable[[str], bool]) -> None:
        self._store = store
        self._has_cleaning_steps = has_cleaning_steps

    def compute_quality_report(
        self,
        workspace_id: str,
        sparsity_threshold: float = 0.70,
        iqr_multiplier: float = 1.5,
    ) -> dict[str, Any]:
        ws = self._store.get(workspace_id)
        insp = ws.raw_inspection_df if not self._has_cleaning_steps(workspace_id) else None
        return quality.compute_data_quality_report(
            df=ws.cleaned_df,
            inspection_df=insp,
            missing_tokens=ws.missing_tokens,
            high_sparsity_threshold=sparsity_threshold,
            iqr_multiplier=iqr_multiplier,
        )

    def build_dashboard(self, workspace_id: str, sparsity_pct: float = 70.0, iqr_mult: float = 1.5) -> dict[str, Any]:
        ws = self._store.get(workspace_id)
        df = ws.cleaned_df
        report = self.compute_quality_report(workspace_id, sparsity_threshold=sparsity_pct / 100.0, iqr_multiplier=iqr_mult)
        num_cols, cat_cols = type_detector.get_numeric_and_categorical_columns(df)
        miss = report["missing"]
        sparse_sample = df.loc[report["high_sparsity_indices"]] if report["high_sparsity_count"] > 0 else pd.DataFrame()

        return json_safe(
            {
                "kpis": {
                    "rows": int(df.shape[0]),
                    "cols": int(df.shape[1]),
                    "raw_rows": int(ws.raw_df.shape[0]),
                    "raw_cols": int(ws.raw_df.shape[1]),
                    "missing_pct": round(float(miss["combined_missing_pct"]), 2),
                    "true_empty_cells": int(miss["true_empty_cells"]),
                    "placeholder_cells": int(miss["placeholder_cells"]),
                    "duplicate_rows": int(report["exact_duplicate_rows"]),
                    "id_alerts": int(len(report["id_duplicates_df"])),
                    "num_count": len(num_cols),
                    "cat_count": len(cat_cols),
                    "dt_count": len(report["schema"]["datetime_cols"]),
                    "quality_score": float(report["quality_score"]),
                },
                "score_breakdown": report["score_breakdown"],
                "issues_summary": report["issues_summary"],
                "placeholder_counts": miss["placeholder_counts"],
                "missing_per_column": df_to_payload(miss["per_column_df"], max_rows=100),
                "id_duplicates": df_to_payload(report["id_duplicates_df"], max_rows=50),
                "text_issues": df_to_payload(report["text_issues_df"], max_rows=100),
                "polluted_numeric": df_to_payload(report["polluted_numeric_df"], max_rows=100),
                "high_sparsity_count": int(report["high_sparsity_count"]),
                "high_sparsity_sample": df_to_payload(sparse_sample, max_rows=25),
                "multiselect": df_to_payload(report["multiselect_df"], max_rows=50),
                "outliers": df_to_payload(report["outliers_df"], max_rows=100),
                "negatives": df_to_payload(report["negatives_df"], max_rows=100),
                "negative_values_count": int(report["total_negatives"]),
            }
        )
