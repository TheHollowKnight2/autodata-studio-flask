"""Profiling HTTP Blueprint: /api/dashboard."""

from __future__ import annotations

from flask import Blueprint, Response, jsonify, request

from autodata.shared import WorkspaceStore, get_workspace_id, require_dataset_response

from .service import ProfilingService


def create_blueprint(store: WorkspaceStore, service: ProfilingService) -> Blueprint:
    bp = Blueprint("profiling", __name__)

    @bp.route("/api/dashboard", methods=["GET"])
    def api_dashboard() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        sparsity_pct = float(request.args.get("sparsity", 70))
        iqr_mult = float(request.args.get("iqr", 1.5))
        return jsonify(service.build_dashboard(wid, sparsity_pct=sparsity_pct, iqr_mult=iqr_mult))

    return bp
