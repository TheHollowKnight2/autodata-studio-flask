"""Visualization service: 7 Plotly + Matplotlib chart builders & private chart artifact store.

Subscribes to DatasetLoaded / SheetSwitched on the EventBus to clear stale charts automatically.
"""

from __future__ import annotations

import json
import secrets
from typing import Any

from autodata.shared import ChartArtifact, DatasetLoaded, EventBus, SheetSwitched, VisualizationState, WorkspaceStore
from modules import type_detector, visualizer

NAMESPACE = "visualization"


class VisualizationService:
    def __init__(self, store: WorkspaceStore, bus: EventBus) -> None:
        self._store = store
        bus.subscribe(DatasetLoaded, lambda ev: self.clear_charts(ev.workspace_id))
        bus.subscribe(SheetSwitched, lambda ev: self.clear_charts(ev.workspace_id))

    def _state(self, workspace_id: str) -> VisualizationState:
        return self._store.get_namespace(workspace_id, NAMESPACE, VisualizationState)

    def clear_charts(self, workspace_id: str) -> None:
        self._store.clear_namespace(workspace_id, NAMESPACE)

    def list_saved_summaries(self, workspace_id: str) -> list[dict[str, str]]:
        return [art.to_summary() for art in self._state(workspace_id).saved_charts.values()]

    def get_saved_dict_for_export(self, workspace_id: str) -> dict[str, dict[str, Any]]:
        """Expose exporter-compatible dict view without leaking internal ChartArtifact mutations."""
        return {
            cid: {"id": art.id, "type": art.chart_type, "title": art.title, "png_bytes": art.png_bytes}
            for cid, art in self._state(workspace_id).saved_charts.items()
        }

    def render(self, workspace_id: str, p: dict[str, Any]) -> dict[str, Any]:
        df = self._store.get(workspace_id).cleaned_df
        ctype = p.get("chart_type", "Histogram")
        if ctype == "Histogram":
            fig, png, meta = visualizer.build_histogram(df, p["num_col"], bins=int(p.get("bins", 30)), color_col=p.get("color_col") or None)
        elif ctype == "Bar Chart":
            fig, png, meta = visualizer.build_bar_chart(
                df,
                p["cat_col"],
                metric_col=p.get("metric_col") or None,
                agg_func=p.get("agg_func", "count"),
                top_n=int(p.get("top_n", 15)),
                split_delimited=bool(p.get("split_delimited", False)),
                delimiter=p.get("delimiter") or ";",
            )
        elif ctype == "Pie Chart":
            fig, png, meta = visualizer.build_pie_chart(
                df, p["cat_col"], metric_col=p.get("metric_col") or None, agg_func=p.get("agg_func", "count"), top_n=int(p.get("top_n", 8))
            )
        elif ctype == "Box Plot":
            fig, png, meta = visualizer.build_box_plot(df, p["num_col"], group_col=p.get("group_col") or None)
        elif ctype == "Scatter Plot":
            fig, png, meta = visualizer.build_scatter_plot(
                df, p["x_col"], p["y_col"], color_col=p.get("color_col") or None, size_col=p.get("size_col") or None
            )
        elif ctype == "Line Chart":
            fig, png, meta = visualizer.build_line_chart(
                df, p["x_col"], p["y_col"], agg_func=p.get("agg_func", "mean"), color_col=p.get("color_col") or None
            )
        elif ctype == "Correlation Heatmap":
            num_cols = p.get("numeric_cols") or type_detector.get_numeric_and_categorical_columns(df)[0]
            fig, png, meta = visualizer.build_correlation_heatmap(df, num_cols, method=p.get("method", "pearson"))
        else:
            raise ValueError(f"Unknown chart type: {ctype}")

        html_bytes = visualizer.figure_to_html_bytes(fig)
        with self._store.lock():
            vs = self._state(workspace_id)
            vs.last_chart = ChartArtifact(
                id="last",
                chart_type=meta.get("type", ctype),
                title=meta.get("title", ctype),
                png_bytes=png,
                html_bytes=html_bytes,
            )
        return {"meta": meta, "plotly": json.loads(fig.to_json())}

    def save_last(self, workspace_id: str) -> ChartArtifact:
        with self._store.lock():
            vs = self._state(workspace_id)
            if not vs.last_chart:
                raise ValueError("Render a chart first before saving.")
            last = vs.last_chart
            stem = visualizer.sanitize_filename(last.title)
            cid = f"{stem}_{len(vs.saved_charts) + 1}_{secrets.token_hex(2)}"
            art = ChartArtifact(id=cid, chart_type=last.chart_type, title=last.title, png_bytes=last.png_bytes, html_bytes=last.html_bytes)
            vs.saved_charts[cid] = art
            return art

    def delete_saved(self, workspace_id: str, chart_id: str) -> None:
        with self._store.lock():
            self._state(workspace_id).saved_charts.pop(chart_id, None)

    def get_last(self, workspace_id: str) -> ChartArtifact | None:
        return self._state(workspace_id).last_chart

    def get_saved(self, workspace_id: str, chart_id: str) -> ChartArtifact | None:
        return self._state(workspace_id).saved_charts.get(chart_id)

    def safe_filename(self, title: str, ext: str) -> str:
        return f"{visualizer.sanitize_filename(title)}.{ext}"
