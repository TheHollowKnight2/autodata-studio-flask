"""WorkspaceStore abstraction (Protocol) + thread-safe In-Memory implementation.

Features MUST depend on WorkspaceStore rather than mutating a global dict.
Replacing InMemoryWorkspaceStore with Redis or SQLite requires changing only app_factory.py.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, TypeVar

T = TypeVar("T")


@dataclass
class WorkspaceRecord:
    """Core dataset container + isolated per-feature state namespaces."""

    raw_df: Any | None = None
    raw_inspection_df: Any | None = None
    cleaned_df: Any | None = None
    dataset_meta: dict[str, Any] | None = None
    raw_bytes: bytes | None = None
    raw_filename: str | None = None
    selected_sheet: str | None = None
    missing_tokens: list[str] = field(default_factory=list)
    namespaces: dict[str, Any] = field(default_factory=dict)


class WorkspaceStore(Protocol):
    def ensure(self, workspace_id: str) -> WorkspaceRecord: ...
    def get(self, workspace_id: str) -> WorkspaceRecord: ...
    def lock(self) -> Any: ...
    def get_namespace(self, workspace_id: str, name: str, factory: Callable[[], T]) -> T: ...
    def clear_namespace(self, workspace_id: str, name: str) -> None: ...


class InMemoryWorkspaceStore:
    """Thread-safe in-memory WorkspaceStore backed by RLock."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._workspaces: dict[str, WorkspaceRecord] = {}

    def lock(self) -> threading.RLock:
        return self._lock

    def ensure(self, workspace_id: str) -> WorkspaceRecord:
        with self._lock:
            ws = self._workspaces.get(workspace_id)
            if ws is None:
                ws = WorkspaceRecord()
                self._workspaces[workspace_id] = ws
            return ws

    def get(self, workspace_id: str) -> WorkspaceRecord:
        return self.ensure(workspace_id)

    def get_namespace(self, workspace_id: str, name: str, factory: Callable[[], T]) -> T:
        with self._lock:
            ws = self.ensure(workspace_id)
            if name not in ws.namespaces:
                ws.namespaces[name] = factory()
            return ws.namespaces[name]

    def clear_namespace(self, workspace_id: str, name: str) -> None:
        with self._lock:
            ws = self.ensure(workspace_id)
            ws.namespaces.pop(name, None)
