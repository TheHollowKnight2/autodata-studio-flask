"""Ingestion service: loads datasets into WorkspaceStore and emits domain events."""

from __future__ import annotations

from typing import Any

from autodata.shared import DatasetLoaded, EventBus, SheetSwitched, WorkspaceStore
from modules import type_detector

from . import loader


class IngestionService:
    def __init__(self, store: WorkspaceStore, bus: EventBus) -> None:
        self._store = store
        self._bus = bus

    def load_upload(self, workspace_id: str, raw_bytes: bytes, filename: str, sheet_name: str | None = None) -> dict[str, Any]:
        raw_df, raw_insp_df, meta = loader.load_dataset(raw_bytes, filename, sheet_name=sheet_name)
        with self._store.lock():
            ws = self._store.ensure(workspace_id)
            ws.raw_df = raw_df.copy()
            ws.raw_inspection_df = raw_insp_df.copy()
            ws.cleaned_df = raw_df.copy()
            ws.dataset_meta = meta
            ws.raw_bytes = raw_bytes
            ws.raw_filename = filename
            ws.selected_sheet = meta.get("sheet_name")
            ws.missing_tokens = list(type_detector.DEFAULT_MISSING_MARKERS)

        # Notify interested features (cleaning, visualization, preprocessing) without importing them
        self._bus.publish(DatasetLoaded(workspace_id=workspace_id, filename=filename, rows=int(raw_df.shape[0]), cols=int(raw_df.shape[1])))
        return meta

    def switch_sheet(self, workspace_id: str, sheet_name: str) -> dict[str, Any]:
        ws = self._store.get(workspace_id)
        if ws.raw_bytes is None or not ws.raw_filename:
            raise ValueError("No Excel workbook loaded.")
        raw_df, raw_insp_df, meta = loader.load_dataset(ws.raw_bytes, ws.raw_filename, sheet_name=sheet_name)
        with self._store.lock():
            ws.raw_df = raw_df.copy()
            ws.raw_inspection_df = raw_insp_df.copy()
            ws.cleaned_df = raw_df.copy()
            ws.dataset_meta = meta
            ws.selected_sheet = meta.get("sheet_name")

        self._bus.publish(SheetSwitched(workspace_id=workspace_id, sheet_name=str(meta.get("sheet_name") or sheet_name)))
        return meta

    def memory_usage_readable(self, df: Any) -> str:
        _, readable = loader.get_memory_usage_readable(df)
        return readable
