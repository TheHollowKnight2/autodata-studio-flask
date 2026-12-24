"""Typed domain contracts shared across features."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ChartArtifact:
    id: str
    chart_type: str
    title: str
    png_bytes: bytes
    html_bytes: bytes = b""

    def to_summary(self) -> dict[str, str]:
        return {"id": self.id, "type": self.chart_type, "title": self.title}


@dataclass
class UndoSnapshot:
    df: Any  # pd.DataFrame copy
    log_len: int


@dataclass
class CleaningState:
    log: list[dict[str, Any]] = field(default_factory=list)
    undo_stack: list[UndoSnapshot] = field(default_factory=list)


@dataclass
class VisualizationState:
    last_chart: ChartArtifact | None = None
    saved_charts: dict[str, ChartArtifact] = field(default_factory=dict)


@dataclass
class PreprocessingState:
    preprocessed_df: Any | None = None  # pd.DataFrame
    report: dict[str, Any] | None = None
