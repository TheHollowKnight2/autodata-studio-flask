"""EDA HTTP Blueprint: /api/eda/*."""

from __future__ import annotations

from flask import Blueprint, Response, jsonify, request

from autodata.shared import WorkspaceStore, get_workspace_id, require_dataset_response

from .service import EdaService


def create_blueprint(store: WorkspaceStore, service: EdaService) -> Blueprint:
    bp = Blueprint("eda", __name__)

    @bp.route("/api/eda/descriptive", methods=["GET"])
    def api_eda_descriptive() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        return jsonify(service.descriptive(wid))

    @bp.route("/api/eda/frequency", methods=["POST"])
    def api_eda_frequency() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        try:
            return jsonify(
                service.frequency(
                    wid, p.get("column", ""), bool(p.get("split_delimited", False)), p.get("delimiter") or ";", int(p.get("top_n", 50))
                )
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/eda/groupby", methods=["POST"])
    def api_eda_groupby() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        try:
            return jsonify(
                service.groupby(
                    wid, p.get("group_cols") or [], p.get("target_cols") or [], p.get("agg_funcs") or [], int(p.get("min_group_size", 1))
                )
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/eda/correlations", methods=["GET"])
    def api_eda_correlations() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        return jsonify(service.correlations(wid, method=request.args.get("method", "pearson")))

    @bp.route("/api/eda/relationship", methods=["POST"])
    def api_eda_relationship() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        p = request.get_json(silent=True) or {}
        try:
            return jsonify(service.relationship(wid, p.get("col_x", ""), p.get("col_y", "")))
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    return bp
