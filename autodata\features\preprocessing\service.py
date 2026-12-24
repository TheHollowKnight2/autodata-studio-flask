"""Preprocessing service: non-destructive ML feature engineering.

Subscribes to DatasetLoaded, SheetSwitched, DatasetMutated, and DatasetReset on the EventBus
to invalidate its own cached output — without cleaning ever needing to know preprocessing exists!
"""

from __future__ import annotations

from typing import Any

from autodata.shared import (
    DatasetLoaded,
    DatasetMutated,
    DatasetReset,
    EventBus,
    PreprocessingState,
    SheetSwitched,
    WorkspaceStore,
    df_to_payload,
    json_safe,
)
from modules import preprocessor, type_detector

NAMESPACE = "preprocessing"


class PreprocessingService:
    def __init__(self, store: WorkspaceStore, bus: EventBus) -> None:
        self._store = store
        # True event-driven cache invalidation
        for event_cls in (DatasetLoaded, SheetSwitched, DatasetMutated, DatasetReset):
            bus.subscribe(event_cls, lambda ev: self.invalidate(ev.workspace_id))

    def _state(self, workspace_id: str) -> PreprocessingState:
        return self._store.get_namespace(workspace_id, NAMESPACE, PreprocessingState)

    def invalidate(self, workspace_id: str) -> None:
        self._store.clear_namespace(workspace_id, NAMESPACE)

    def has_output(self, workspace_id: str) -> bool:
        return self._state(workspace_id).preprocessed_df is not None

    def get_preprocessed_df(self, workspace_id: str) -> Any | None:
        return self._state(workspace_id).preprocessed_df

    def suggestions(self, workspace_id: str) -> dict[str, Any]:
        ws = self._store.get(workspace_id)
        df = ws.cleaned_df
        schema = type_detector.analyze_schema(df, ws.missing_tokens)
        suggested = preprocessor.suggest_exclusions(schema)
        card = {c: int(df[c].nunique(dropna=True)) for c in df.columns}
        return json_safe({"suggested_exclusions": suggested, "cardinality": card})

    def run(self, workspace_id: str, p: dict[str, Any]) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        res = preprocessor.run_preprocessing_pipeline(
            df=df,
            exclude_cols=p.get("exclude_cols") or [],
            missing_strategy=p.get("missing_strategy", "impute"),
            numeric_impute=p.get("numeric_impute", "median"),
            cat_impute=p.get("cat_impute", "mode"),
            label_encode_cols=p.get("label_encode_cols") or [],
            onehot_encode_cols=p.get("onehot_encode_cols") or [],
            drop_first=bool(p.get("drop_first", False)),
            standard_scale_cols=p.get("standard_scale_cols") or [],
            minmax_scale_cols=p.get("minmax_scale_cols") or [],
        )
        hc_warn = preprocessor.check_high_cardinality(df, p.get("onehot_encode_cols") or [], threshold=30)
        with self._store.lock():
            ps = self._state(workspace_id)
            ps.preprocessed_df = res["preprocessed_df"]
            ps.report = res
        return json_safe(
            {
                "message": "Preprocessing pipeline completed.",
                "shape_before": list(res["shape_before"]),
                "shape_after": list(res["shape_after"]),
                "pipeline_summary": res["pipeline_summary"],
                "missing_actions": res["missing_actions"],
                "scaling_warnings": res["scaling_warnings"],
                "high_cardinality_warnings": hc_warn,
                "label_mappings": res["label_mappings"],
                "before_preview": df_to_payload(df, max_rows=15),
                "after_preview": df_to_payload(res["preprocessed_df"], max_rows=15),
                "numeric_summary_before": df_to_payload(res["numeric_summary_before"], max_rows=50, include_index=True),
                "numeric_summary_after": df_to_payload(res["numeric_summary_after"], max_rows=50, include_index=True),
            }
        )
