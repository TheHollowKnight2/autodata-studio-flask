"""Preprocessing HTTP Blueprint: /api/preprocess/*."""

from __future__ import annotations

from typing import Any, Callable

from flask import Blueprint, Response, jsonify, request

from autodata.shared import WorkspaceStore, get_workspace_id, require_dataset_response

from .service import PreprocessingService


def create_blueprint(
    store: WorkspaceStore,
    service: PreprocessingService,
    summarize: Callable[[str], dict[str, Any]],
) -> Blueprint:
    bp = Blueprint("preprocessing", __name__)

    @bp.route("/api/preprocess/suggestions", methods=["GET"])
    def api_prep_suggestions() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        return jsonify(service.suggestions(wid))

    @bp.route("/api/preprocess/run", methods=["POST"])
    def api_prep_run() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        try:
            out = service.run(wid, request.get_json(silent=True) or {})
            out["state"] = summarize(wid)
            return jsonify(out)
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    return bp
