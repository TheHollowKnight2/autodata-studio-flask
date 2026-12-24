"""Cleaning service: reversible operations with private undo stack & event publishing.

Note: CleaningService NEVER imports or mutates preprocessing or visualization state.
It publishes DatasetMutated / DatasetReset on the EventBus so other features react independently.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from autodata.shared import (
    CleaningState,
    DatasetLoaded,
    DatasetMutated,
    DatasetReset,
    EventBus,
    SheetSwitched,
    UndoSnapshot,
    WorkspaceStore,
    df_to_payload,
    json_safe,
)
from modules import cleaner, type_detector

NAMESPACE = "cleaning"
DEFAULT_DUP_SUFFIX = r"(_DUP|-DUP|_DUPLICATE|-DUPLICATE|_COPY|-COPY)$"


class CleaningService:
    def __init__(self, store: WorkspaceStore, bus: EventBus, max_undo_snapshots: int = 15) -> None:
        self._store = store
        self._bus = bus
        self._max_undo = max_undo_snapshots

        # React to dataset replacement without coupling ingestion -> cleaning
        bus.subscribe(DatasetLoaded, lambda ev: self.clear_history(ev.workspace_id))
        bus.subscribe(SheetSwitched, lambda ev: self.clear_history(ev.workspace_id))

    def _state(self, workspace_id: str) -> CleaningState:
        return self._store.get_namespace(workspace_id, NAMESPACE, CleaningState)

    def clear_history(self, workspace_id: str) -> None:
        self._store.clear_namespace(workspace_id, NAMESPACE)

    def get_step_count(self, workspace_id: str) -> int:
        return len(self._state(workspace_id).log)

    def get_undo_count(self, workspace_id: str) -> int:
        return len(self._state(workspace_id).undo_stack)

    def get_log_entries(self, workspace_id: str) -> list[dict[str, Any]]:
        return list(self._state(workspace_id).log)

    def _commit(self, workspace_id: str, new_df: Any, log_entry: dict[str, Any], reason: str) -> None:
        with self._store.lock():
            ws = self._store.get(workspace_id)
            cs = self._state(workspace_id)
            cs.undo_stack.append(UndoSnapshot(df=ws.cleaned_df.copy(), log_len=len(cs.log)))
            if len(cs.undo_stack) > self._max_undo:
                cs.undo_stack.pop(0)
            ws.cleaned_df = new_df
            cs.log.append(log_entry)
        self._bus.publish(DatasetMutated(workspace_id=workspace_id, reason=reason))

    def undo(self, workspace_id: str) -> None:
        with self._store.lock():
            ws = self._store.get(workspace_id)
            cs = self._state(workspace_id)
            if not cs.undo_stack:
                raise ValueError("Nothing to undo.")
            snap = cs.undo_stack.pop()
            ws.cleaned_df = snap.df
            cs.log = cs.log[: snap.log_len]
        self._bus.publish(DatasetMutated(workspace_id=workspace_id, reason="undo"))

    def reset_raw(self, workspace_id: str) -> None:
        with self._store.lock():
            ws = self._store.get(workspace_id)
            if ws.raw_df is None:
                raise ValueError("No dataset loaded.")
            ws.cleaned_df = ws.raw_df.copy()
            self.clear_history(workspace_id)
        self._bus.publish(DatasetReset(workspace_id=workspace_id))

    def get_log_view(self, workspace_id: str) -> dict[str, Any]:
        ws = self._store.get(workspace_id)
        df = ws.cleaned_df
        raw_df = ws.raw_df
        cs = self._state(workspace_id)
        miss_counts = df.isna().sum()
        cols_with_na = miss_counts[miss_counts > 0].sort_values(ascending=False)
        missing_summary = [
            {
                "column": str(col),
                "missing_count": int(cnt),
                "missing_pct": round(float(cnt) / max(len(df), 1) * 100.0, 2),
                "dtype": str(df[col].dtype),
            }
            for col, cnt in cols_with_na.items()
        ]
        num_cols, _ = type_detector.get_numeric_and_categorical_columns(df)
        negative_summary = []
        for col in num_cols:
            s_num = pd.to_numeric(df[col], errors="coerce").dropna()
            neg = s_num[s_num < 0]
            if len(neg) > 0:
                negative_summary.append(
                    {
                        "column": str(col),
                        "negative_count": int(len(neg)),
                        "negative_pct": round(float(len(neg)) / max(len(s_num), 1) * 100.0, 2),
                        "min_value": round(float(neg.min()), 4),
                        "samples": ", ".join(f"{v:.4g}" for v in neg.drop_duplicates().head(5).tolist()),
                    }
                )
        negative_summary.sort(key=lambda r: r["negative_count"], reverse=True)
        return json_safe(
            {
                "raw_rows": int(raw_df.shape[0]),
                "raw_cols": int(raw_df.shape[1]),
                "cur_rows": int(df.shape[0]),
                "cur_cols": int(df.shape[1]),
                "raw_na_pct": round(float(raw_df.isna().sum().sum() / max(raw_df.size, 1) * 100.0), 2),
                "cur_na_pct": round(float(df.isna().sum().sum() / max(df.size, 1) * 100.0), 2),
                "cur_na_cells": int(df.isna().sum().sum()),
                "cur_duplicates": int(df.duplicated().sum()),
                "undo_count": len(cs.undo_stack),
                "missing_summary": missing_summary,
                "negative_summary": negative_summary,
                "log": list(cs.log),
            }
        )

    def apply_markers(self, workspace_id: str, tokens: list[str], cols: list[str] | None, conv_empty: bool) -> dict[str, Any]:
        ws = self._store.get(workspace_id)
        df = ws.cleaned_df
        target_cols = cols or [c for c in df.columns if type_detector.is_text_like_series(df[c])]
        ws.missing_tokens = tokens
        new_df, entry = cleaner.standardize_missing_markers(df, target_cols, tokens, convert_empty_strings=conv_empty)
        self._commit(workspace_id, new_df, entry, "markers")
        return entry

    def apply_text(self, workspace_id: str, cols: list[str], trim_ws: bool, case_mode: str) -> dict[str, Any]:
        if not cols:
            raise ValueError("Select at least one text column.")
        df = self._store.get(workspace_id).cleaned_df
        new_df, entry = cleaner.normalize_text_columns(df, cols, trim_whitespace=trim_ws, case_mode=case_mode)
        self._commit(workspace_id, new_df, entry, "text")
        return entry

    def preview_types(self, workspace_id: str, cols: list[str], target_type: str, strip_dec: bool) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        rows = []
        for c in cols:
            if c in df.columns:
                info = cleaner.preview_type_conversion(df, c, target_type, strip_decorations=strip_dec)
                rows.append({"column": c, "current_dtype": str(df[c].dtype), **info})
        return json_safe({"preview": rows})

    def apply_types(self, workspace_id: str, cols: list[str], target_type: str, strip_dec: bool) -> dict[str, Any]:
        if not cols:
            raise ValueError("Select at least one column to convert.")
        df = self._store.get(workspace_id).cleaned_df
        new_df, entry = cleaner.convert_column_types(df, cols, target_type=target_type, strip_decorations=strip_dec)
        self._commit(workspace_id, new_df, entry, "types")
        return entry

    def preview_duplicates(self, workspace_id: str, p: dict[str, Any]) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        mode = p.get("mode", "exact")
        subset_cols = p.get("subset_cols") or []
        warnings = cleaner.subset_missingness_warning(df, subset_cols) if mode == "subset" else []
        prev = cleaner.detect_duplicates_preview(
            df,
            mode=mode,
            id_col=p.get("id_col"),
            strip_suffix=bool(p.get("strip_suffix", False)),
            suffix_regex=p.get("suffix_regex") or DEFAULT_DUP_SUFFIX,
            subset_cols=subset_cols,
            keep=p.get("keep", "first"),
        )
        return json_safe(
            {
                "duplicate_count": prev["duplicate_count"],
                "label": prev["label"],
                "warnings": warnings,
                "sample": df_to_payload(prev["sample_df"], max_rows=15),
            }
        )

    def remove_duplicates(self, workspace_id: str, p: dict[str, Any]) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        new_df, entry = cleaner.remove_duplicates(
            df,
            mode=p.get("mode", "exact"),
            id_col=p.get("id_col"),
            strip_suffix=bool(p.get("strip_suffix", False)),
            suffix_regex=p.get("suffix_regex") or DEFAULT_DUP_SUFFIX,
            subset_cols=p.get("subset_cols") or [],
            keep=p.get("keep", "first"),
        )
        self._commit(workspace_id, new_df, entry, "duplicates")
        return entry

    def apply_missing(self, workspace_id: str, p: dict[str, Any]) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        new_df, entry = cleaner.handle_missing_values(
            df,
            strategy=p.get("strategy", "drop_rows_threshold"),
            columns=p.get("columns") or list(df.columns),
            threshold_pct=float(p.get("threshold_pct", 70)),
            custom_value=p.get("custom_value"),
        )
        self._commit(workspace_id, new_df, entry, "missing")
        return entry

    def preview_outliers(self, workspace_id: str, cols: list[str], mult: float) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        rows = []
        for c in cols:
            if c in df.columns:
                info = cleaner.compute_iqr_stats(df, c, multiplier=mult)
                if info["valid"]:
                    rows.append(
                        {
                            "column": c,
                            "q1": round(info["q1"], 4),
                            "q3": round(info["q3"], 4),
                            "iqr": round(info["iqr"], 4),
                            "lower": round(info["lower"], 4),
                            "upper": round(info["upper"], 4),
                            "outlier_count": info["outlier_count"],
                            "outlier_pct": round(info["outlier_pct"], 2),
                            "sample_outliers": [round(float(v), 4) for v in info["sample_outliers"][:5]],
                        }
                    )
        return json_safe({"stats": rows})

    def apply_outliers(self, workspace_id: str, cols: list[str], action: str, mult: float) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        new_df, entry = cleaner.handle_outliers_iqr(df, cols, action=action, multiplier=mult)
        self._commit(workspace_id, new_df, entry, "outliers")
        return entry

    def apply_range(self, workspace_id: str, cols: list[str], min_val: float | None, max_val: float | None, action: str) -> dict[str, Any]:
        if not cols:
            raise ValueError("Select at least one numeric column.")
        df = self._store.get(workspace_id).cleaned_df
        if len(cols) == 1:
            new_df, entry = cleaner.apply_valid_range_filter(df, cols[0], min_val, max_val, action=action)
        else:
            new_df, entry = cleaner.apply_valid_range_filter_multi(df, cols, min_val, max_val, action=action)
        self._commit(workspace_id, new_df, entry, "range")
        return entry

    def apply_negatives(self, workspace_id: str, cols: list[str], action: str) -> dict[str, Any]:
        if not cols:
            raise ValueError("Select at least one numeric column.")
        df = self._store.get(workspace_id).cleaned_df
        new_df, entry = cleaner.handle_negative_values(df, cols, action=action)
        self._commit(workspace_id, new_df, entry, "negatives")
        return entry
