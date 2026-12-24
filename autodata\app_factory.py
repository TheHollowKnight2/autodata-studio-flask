"""Composition Root: wires WorkspaceStore, EventBus, and all 8 vertical feature slices."""

from __future__ import annotations

import os
import sys
from typing import Any

from flask import Flask, render_template

# Ensure modules/ resolves whether running nested (dataclean/flask_modular) or standalone at repo root
MODULAR_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PARENT_ROOT = os.path.abspath(os.path.join(MODULAR_ROOT, ".."))
for _candidate in (MODULAR_ROOT, PARENT_ROOT):
    if os.path.isdir(os.path.join(_candidate, "modules")) and _candidate not in sys.path:
        sys.path.insert(0, _candidate)

from autodata.features import (
    cleaning,
    eda,
    explorer,
    ingestion,
    preprocessing,
    profiling,
    reporting,
    visualization,
)
from autodata.shared import (
    AppConfig,
    EventBus,
    InMemoryWorkspaceStore,
    WorkspaceStore,
    get_workspace_id,
    json_safe,
)
from modules import type_detector


def create_app(config: AppConfig | None = None, store: WorkspaceStore | None = None) -> Flask:
    """Application factory creating a fully wired, testable Modular Monolith Flask app."""
    cfg = config or AppConfig()
    ws_store: WorkspaceStore = store or InMemoryWorkspaceStore()
    bus = EventBus()

    app = Flask(
        __name__,
        template_folder=os.path.join(MODULAR_ROOT, "templates"),
        static_folder=os.path.join(MODULAR_ROOT, "static"),
    )
    app.secret_key = cfg.secret_key
    app.config["MAX_CONTENT_LENGTH"] = cfg.max_upload_bytes

    # Instantiate independent vertical feature services
    ingestion_svc = ingestion.IngestionService(ws_store, bus)
    cleaning_svc = cleaning.CleaningService(ws_store, bus, max_undo_snapshots=cfg.max_undo_snapshots)
    profiling_svc = profiling.ProfilingService(
        ws_store, has_cleaning_steps=lambda wid: cleaning_svc.get_step_count(wid) > 0
    )
    explorer_svc = explorer.ExplorerService(ws_store, memory_reader=ingestion_svc.memory_usage_readable)
    eda_svc = eda.EdaService(ws_store)
    viz_svc = visualization.VisualizationService(ws_store, bus)
    prep_svc = preprocessing.PreprocessingService(ws_store, bus)
    report_svc = reporting.ReportingService(
        ws_store,
        get_cleaning_log=cleaning_svc.get_log_entries,
        get_quality_report=profiling_svc.compute_quality_report,
        get_saved_charts=viz_svc.get_saved_dict_for_export,
        get_preprocessed_df=prep_svc.get_preprocessed_df,
    )

    def summarize(workspace_id: str) -> dict[str, Any]:
        ws = ws_store.get(workspace_id)
        df = ws.cleaned_df
        if df is None:
            return {"has_dataset": False}
        schema = type_detector.analyze_schema(df, ws.missing_tokens)
        num_cols, cat_cols = type_detector.get_numeric_and_categorical_columns(df)
        return json_safe(
            {
                "has_dataset": True,
                "meta": ws.dataset_meta or {},
                "rows": int(df.shape[0]),
                "cols": int(df.shape[1]),
                "raw_rows": int(ws.raw_df.shape[0]),
                "raw_cols": int(ws.raw_df.shape[1]),
                "columns": list(df.columns),
                "numeric_cols": num_cols,
                "categorical_cols": cat_cols,
                "text_cols": [c for c in df.columns if type_detector.is_text_like_series(df[c])],
                "datetime_cols": schema["datetime_cols"],
                "id_cols": schema["id_cols"],
                "multiselect_cols": schema["multiselect_cols"],
                "multiselect_delims": {
                    c: schema["profile_map"][c]["info"].get("delimiter", ";")
                    for c in schema["multiselect_cols"]
                },
                "numeric_as_text_cols": schema["numeric_as_text_cols"],
                "missing_tokens": ws.missing_tokens,
                "cleaning_steps": cleaning_svc.get_step_count(workspace_id),
                "undo_count": cleaning_svc.get_undo_count(workspace_id),
                "has_preprocessed": prep_svc.has_output(workspace_id),
                "saved_charts": viz_svc.list_saved_summaries(workspace_id),
            }
        )

    # Register all 8 feature Blueprints
    app.register_blueprint(ingestion.create_blueprint(ingestion_svc, summarize))
    app.register_blueprint(profiling.create_blueprint(ws_store, profiling_svc))
    app.register_blueprint(explorer.create_blueprint(ws_store, explorer_svc))
    app.register_blueprint(cleaning.create_blueprint(ws_store, cleaning_svc, summarize))
    app.register_blueprint(eda.create_blueprint(ws_store, eda_svc))
    app.register_blueprint(visualization.create_blueprint(ws_store, viz_svc, summarize))
    app.register_blueprint(preprocessing.create_blueprint(ws_store, prep_svc, summarize))
    app.register_blueprint(reporting.create_blueprint(ws_store, report_svc))

    # Expose handles for inspection/testing without global singletons
    app.extensions["autodata"] = {
        "config": cfg,
        "store": ws_store,
        "bus": bus,
        "services": {
            "ingestion": ingestion_svc,
            "profiling": profiling_svc,
            "explorer": explorer_svc,
            "cleaning": cleaning_svc,
            "eda": eda_svc,
            "visualization": viz_svc,
            "preprocessing": prep_svc,
            "reporting": report_svc,
        },
    }

    @app.route("/")
    def index() -> str:
        ws_store.ensure(get_workspace_id())
        return render_template("index.html")

    @app.route("/favicon.ico")
    def favicon() -> tuple[str, int]:
        return "", 204

    return app
