"""Cleaning HTTP Blueprint: /api/undo, /api/reset, /api/clean/*."""

from __future__ import annotations

from typing import Any, Callable

from flask import Blueprint, Response, jsonify, request

from autodata.shared import WorkspaceStore, get_workspace_id, require_dataset_response

from .service import CleaningService


def create_blueprint(
    store: WorkspaceStore,
    service: CleaningService,
    summarize: Callable[[str], dict[str, Any]],
) -> Blueprint:
    bp = Blueprint("cleaning", __name__)

    @bp.route("/api/undo", methods=["POST"])
    def api_undo() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        try:
            service.undo(wid)
            return jsonify({"message": "Reverted last cleaning step.", "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/reset", methods=["POST"])
    def api_reset() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        try:
            service.reset_raw(wid)
            return jsonify({"message": "Dataset restored to raw upload.", "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/clean/log", methods=["GET"])
    def api_clean_log() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        return jsonify(service.get_log_view(wid))

    @bp.route("/api/clean/markers", methods=["POST"])
    def api_clean_markers() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        try:
            tokens = [str(t).strip() for t in (p.get("tokens") or []) if str(t).strip()]
            entry = service.apply_markers(wid, tokens, p.get("columns"), bool(p.get("convert_empty_strings", True)))
            return jsonify({"message": entry["details"], "entry": entry, "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/clean/text", methods=["POST"])
    def api_clean_text() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        try:
            entry = service.apply_text(wid, p.get("columns") or [], bool(p.get("trim_whitespace", True)), p.get("case_mode", "canonical"))
            return jsonify({"message": entry["details"], "entry": entry, "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/clean/types/preview", methods=["POST"])
    def api_clean_types_preview() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        return jsonify(service.preview_types(wid, p.get("columns") or [], p.get("target_type", "numeric"), bool(p.get("strip_decorations", True))))

    @bp.route("/api/clean/types/apply", methods=["POST"])
    def api_clean_types_apply() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        try:
            entry = service.apply_types(wid, p.get("columns") or [], p.get("target_type", "numeric"), bool(p.get("strip_decorations", True)))
            return jsonify({"message": entry["details"], "entry": entry, "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/clean/duplicates/preview", methods=["POST"])
    def api_clean_dups_preview() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        try:
            return jsonify(service.preview_duplicates(wid, request.get_json(silent=True) or {}))
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/clean/duplicates/remove", methods=["POST"])
    def api_clean_dups_remove() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        try:
            entry = service.remove_duplicates(wid, request.get_json(silent=True) or {})
            return jsonify({"message": entry["details"], "entry": entry, "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/clean/missing", methods=["POST"])
    def api_clean_missing() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        try:
            entry = service.apply_missing(wid, request.get_json(silent=True) or {})
            return jsonify({"message": entry["details"], "entry": entry, "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/clean/outliers/preview", methods=["POST"])
    def api_clean_outliers_preview() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        return jsonify(service.preview_outliers(wid, p.get("columns") or [], float(p.get("multiplier", 1.5))))

    @bp.route("/api/clean/outliers/apply", methods=["POST"])
    def api_clean_outliers_apply() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        try:
            entry = service.apply_outliers(wid, p.get("columns") or [], p.get("action", "flag"), float(p.get("multiplier", 1.5)))
            return jsonify({"message": entry["details"], "entry": entry, "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/clean/range", methods=["POST"])
    def api_clean_range() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        try:
            cols = p.get("columns")
            if not cols and p.get("column"):
                cols = [p.get("column")]
            cols = [str(c) for c in (cols or []) if c]
            mn = float(p["min_val"]) if p.get("min_val") not in (None, "") else None
            mx = float(p["max_val"]) if p.get("max_val") not in (None, "") else None
            entry = service.apply_range(wid, cols, mn, mx, p.get("action", "remove"))
            return jsonify({"message": entry["details"], "entry": entry, "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/clean/negatives", methods=["POST"])
    def api_clean_negatives() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        try:
            cols = [str(c) for c in (p.get("columns") or []) if c]
            entry = service.apply_negatives(wid, cols, p.get("action", "set_nan"))
            return jsonify({"message": entry["details"], "entry": entry, "state": summarize(wid)})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    return bp
