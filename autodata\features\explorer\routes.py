"""Explorer HTTP Blueprint: /api/explorer, /api/explorer/filter, /download."""

from __future__ import annotations

import io

from flask import Blueprint, Response, jsonify, request, send_file

from autodata.shared import WorkspaceStore, get_workspace_id, require_dataset_response

from .service import ExplorerService


def create_blueprint(store: WorkspaceStore, service: ExplorerService) -> Blueprint:
    bp = Blueprint("explorer", __name__)

    @bp.route("/api/explorer", methods=["GET"])
    def api_explorer() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        n = int(request.args.get("n", 10))
        return jsonify(service.get_explorer_view(wid, n=n))

    @bp.route("/api/explorer/filter", methods=["POST"])
    def api_explorer_filter() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        payload = request.get_json(silent=True) or {}
        try:
            return jsonify(service.filter_preview(wid, payload.get("filters") or {}))
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/explorer/filter/download", methods=["POST"])
    def api_explorer_filter_download() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        payload = request.get_json(silent=True) or {}
        try:
            data = service.filter_csv_bytes(wid, payload.get("filters") or {})
            return send_file(io.BytesIO(data), mimetype="text/csv", as_attachment=True, download_name="filtered_dataset.csv")
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    return bp
