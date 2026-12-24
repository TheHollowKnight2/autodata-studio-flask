"""Reporting service: builds CSV/XLSX/PDF/HTML/MD/ZIP exports via injected read providers."""

from __future__ import annotations

from typing import Any, Callable

import pandas as pd

from autodata.shared import WorkspaceStore
from modules import eda, exporter, type_detector, visualizer


class ReportingService:
    def __init__(
        self,
        store: WorkspaceStore,
        get_cleaning_log: Callable[[str], list[dict[str, Any]]],
        get_quality_report: Callable[[str], dict[str, Any]],
        get_saved_charts: Callable[[str], dict[str, dict[str, Any]]],
        get_preprocessed_df: Callable[[str], Any | None],
    ) -> None:
        self._store = store
        self._get_cleaning_log = get_cleaning_log
        self._get_quality_report = get_quality_report
        self._get_saved_charts = get_saved_charts
        self._get_preprocessed_df = get_preprocessed_df

    def dataset_stem(self, workspace_id: str) -> str:
        fname = (self._store.get(workspace_id).dataset_meta or {}).get("filename", "dataset")
        return visualizer.sanitize_filename(fname.rsplit(".", 1)[0])

    def _report_inputs(self, workspace_id: str):
        ws = self._store.get(workspace_id)
        df = ws.cleaned_df
        dataset_name = (ws.dataset_meta or {}).get("filename", "dataset")
        q_rep = self._get_quality_report(workspace_id)
        num_cols, _ = type_detector.get_numeric_and_categorical_columns(df)
        desc = eda.compute_descriptive_stats(df, num_cols) if num_cols else pd.DataFrame()
        _, top_corr = eda.compute_correlations(df, num_cols) if len(num_cols) >= 2 else (pd.DataFrame(), pd.DataFrame())
        return (
            dataset_name,
            df,
            ws.raw_df.shape,
            q_rep,
            self._get_cleaning_log(workspace_id),
            desc,
            top_corr,
            self._get_saved_charts(workspace_id),
        )

    def cleaned_csv(self, workspace_id: str) -> bytes:
        return exporter.dataframe_to_csv_bytes(self._store.get(workspace_id).cleaned_df)

    def cleaned_xlsx(self, workspace_id: str) -> bytes:
        log = self._get_cleaning_log(workspace_id)
        log_df = pd.DataFrame(log) if log else None
        return exporter.dataframe_to_excel_bytes(
            self._store.get(workspace_id).cleaned_df,
            sheet_name="Cleaned_Data",
            extra_sheets={"Cleaning_Log": log_df} if log_df is not None else None,
        )

    def preprocessed_csv(self, workspace_id: str) -> bytes:
        prep = self._get_preprocessed_df(workspace_id)
        if prep is None:
            raise ValueError("Run Data Preprocessing first.")
        return exporter.dataframe_to_csv_bytes(prep)

    def preprocessed_xlsx(self, workspace_id: str) -> bytes:
        prep = self._get_preprocessed_df(workspace_id)
        if prep is None:
            raise ValueError("Run Data Preprocessing first.")
        return exporter.dataframe_to_excel_bytes(prep, sheet_name="Preprocessed_Data")

    def pdf_report(self, workspace_id: str) -> bytes:
        return exporter.build_pdf_report(*self._report_inputs(workspace_id))

    def html_report(self, workspace_id: str) -> bytes:
        return exporter.build_html_report(*self._report_inputs(workspace_id))

    def markdown_report(self, workspace_id: str) -> str:
        return exporter.build_markdown_report(*self._report_inputs(workspace_id))

    def charts_zip(self, workspace_id: str) -> bytes:
        saved = self._get_saved_charts(workspace_id)
        if not saved:
            raise ValueError("No saved charts yet.")
        return exporter.build_charts_zip_bytes(saved)
