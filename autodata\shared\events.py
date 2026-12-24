"""Lightweight synchronous in-process EventBus for loose inter-feature coupling."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable, TypeVar

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Domain Events
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class DatasetLoaded:
    workspace_id: str
    filename: str
    rows: int
    cols: int


@dataclass(frozen=True)
class SheetSwitched:
    workspace_id: str
    sheet_name: str


@dataclass(frozen=True)
class DatasetMutated:
    workspace_id: str
    reason: str


@dataclass(frozen=True)
class DatasetReset:
    workspace_id: str


class EventBus:
    """Pub/Sub bus so features react to domain events without importing each other."""

    def __init__(self) -> None:
        self._handlers: dict[type[Any], list[Callable[[Any], None]]] = defaultdict(list)

    def subscribe(self, event_type: type[T], handler: Callable[[T], None]) -> None:
        self._handlers[event_type].append(handler)

    def publish(self, event: Any) -> None:
        for handler in list(self._handlers.get(type(event), ())):
            handler(event)
