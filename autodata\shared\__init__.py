"""Shared kernel exports (contracts, events, store, config, serialization)."""

from .config import AppConfig
from .contracts import ChartArtifact, CleaningState, PreprocessingState, UndoSnapshot, VisualizationState
from .events import DatasetLoaded, DatasetMutated, DatasetReset, EventBus, SheetSwitched
from .serialization import df_to_payload, json_safe, require_dataset_response
from .store import InMemoryWorkspaceStore, WorkspaceRecord, WorkspaceStore
from .web import get_workspace_id

__all__ = [
    "AppConfig",
    "ChartArtifact",
    "CleaningState",
    "DatasetLoaded",
    "DatasetMutated",
    "DatasetReset",
    "EventBus",
    "InMemoryWorkspaceStore",
    "PreprocessingState",
    "SheetSwitched",
    "UndoSnapshot",
    "VisualizationState",
    "WorkspaceRecord",
    "WorkspaceStore",
    "df_to_payload",
    "get_workspace_id",
    "json_safe",
    "require_dataset_response",
]
