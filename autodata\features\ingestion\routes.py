"""Ingestion HTTP Blueprint: /api/state, /api/upload, /api/switch-sheet."""

from __future__ import annotations

from typing import Any, Callable

from flask import Blueprint, Response, jsonify, request

from autodata.shared import get_workspace_id

from .service import IngestionService


def create_blueprint(service: IngestionService, summarize: Callable[[str], dict[str, Any]]) -> Blueprint:
    bp = Blueprint("ingestion", __name__)

    @bp.route("/api/state", methods=["GET"])
    def api_state() -> Response:
        return jsonify(summarize(get_workspace_id()))

    @bp.route("/api/upload", methods=["POST"])
    def api_upload() -> tuple[Response, int] | Response:
        file = request.files.get("file")
        if file is None or not file.filename:
            return jsonify({"error": "No file selected."}), 400
        try:
            wid = get_workspace_id()
            sheet_name = request.form.get("sheet_name") or None
            service.load_upload(wid, file.read(), file.filename, sheet_name=sheet_name)
            return jsonify({"message": f"Loaded {file.filename}", "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/switch-sheet", methods=["POST"])
    def api_switch_sheet() -> tuple[Response, int] | Response:
        payload = request.get_json(silent=True) or {}
        sheet_name = payload.get("sheet_name")
        try:
            wid = get_workspace_id()
            service.switch_sheet(wid, sheet_name)
            return jsonify({"message": f"Switched to sheet '{sheet_name}'", "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    return bp
