"""Visualization HTTP Blueprint: /api/viz/*."""

from __future__ import annotations

import io
from typing import Any, Callable

from flask import Blueprint, Response, jsonify, request, send_file

from autodata.shared import WorkspaceStore, get_workspace_id, require_dataset_response

from .service import VisualizationService


def create_blueprint(
    store: WorkspaceStore,
    service: VisualizationService,
    summarize: Callable[[str], dict[str, Any]],
) -> Blueprint:
    bp = Blueprint("visualization", __name__)

    @bp.route("/api/viz/render", methods=["POST"])
    def api_viz_render() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        try:
            return jsonify(service.render(wid, request.get_json(silent=True) or {}))
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/viz/save", methods=["POST"])
    def api_viz_save() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        try:
            art = service.save_last(wid)
            return jsonify({"message": f"Saved '{art.title}' to report.", "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/viz/saved/<chart_id>", methods=["DELETE"])
    def api_viz_delete(chart_id: str) -> Response:
        wid = get_workspace_id()
        service.delete_saved(wid, chart_id)
        return jsonify({"message": "Chart removed.", "state": summarize(wid)})

    @bp.route("/api/viz/last/png", methods=["GET"])
    def api_viz_last_png() -> tuple[Response, int] | Response:
        last = service.get_last(get_workspace_id())
        if not last:
            return jsonify({"error": "No chart rendered yet."}), 400
        return send_file(io.BytesIO(last.png_bytes), mimetype="image/png", as_attachment=True, download_name=service.safe_filename(last.title, "png"))

    @bp.route("/api/viz/last/html", methods=["GET"])
    def api_viz_last_html() -> tuple[Response, int] | Response:
        last = service.get_last(get_workspace_id())
        if not last:
            return jsonify({"error": "No chart rendered yet."}), 400
        return send_file(io.BytesIO(last.html_bytes), mimetype="text/html", as_attachment=True, download_name=service.safe_filename(last.title, "html"))

    @bp.route("/api/viz/saved/<chart_id>/png", methods=["GET"])
    def api_viz_saved_png(chart_id: str) -> tuple[Response, int] | Response:
        chart = service.get_saved(get_workspace_id(), chart_id)
        if not chart:
            return jsonify({"error": "Saved chart not found."}), 404
        as_att = request.args.get("download", "0") == "1"
        return send_file(io.BytesIO(chart.png_bytes), mimetype="image/png", as_attachment=as_att, download_name=service.safe_filename(chart.title, "png"))

    return bp
