"""Reporting HTTP Blueprint: /api/export/*."""

from __future__ import annotations

import io

from flask import Blueprint, Response, jsonify, request, send_file

from autodata.shared import WorkspaceStore, get_workspace_id, require_dataset_response

from .service import ReportingService


def create_blueprint(store: WorkspaceStore, service: ReportingService) -> Blueprint:
    bp = Blueprint("reporting", __name__)

    @bp.route("/api/export/cleaned/csv", methods=["GET"])
    def export_cleaned_csv() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        return send_file(io.BytesIO(service.cleaned_csv(wid)), mimetype="text/csv", as_attachment=True, download_name=f"{service.dataset_stem(wid)}_cleaned.csv")

    @bp.route("/api/export/cleaned/xlsx", methods=["GET"])
    def export_cleaned_xlsx() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        try:
            return send_file(
                io.BytesIO(service.cleaned_xlsx(wid)),
                mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                as_attachment=True,
                download_name=f"{service.dataset_stem(wid)}_cleaned.xlsx",
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/export/preprocessed/csv", methods=["GET"])
    def export_prep_csv() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        try:
            return send_file(io.BytesIO(service.preprocessed_csv(wid)), mimetype="text/csv", as_attachment=True, download_name=f"{service.dataset_stem(wid)}_preprocessed.csv")
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/export/preprocessed/xlsx", methods=["GET"])
    def export_prep_xlsx() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        try:
            return send_file(
                io.BytesIO(service.preprocessed_xlsx(wid)),
                mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                as_attachment=True,
                download_name=f"{service.dataset_stem(wid)}_preprocessed.xlsx",
            )
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @bp.route("/api/export/report/pdf", methods=["GET"])
    def export_report_pdf() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        try:
            return send_file(io.BytesIO(service.pdf_report(wid)), mimetype="application/pdf", as_attachment=True, download_name=f"{service.dataset_stem(wid)}_report.pdf")
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @bp.route("/api/export/report/html", methods=["GET"])
    def export_report_html() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        try:
            return send_file(io.BytesIO(service.html_report(wid)), mimetype="text/html", as_attachment=True, download_name=f"{service.dataset_stem(wid)}_report.html")
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @bp.route("/api/export/report/md", methods=["GET"])
    def export_report_md() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        err = require_dataset_response(store.get(wid).cleaned_df)
        if err:
            return err
        try:
            md_text = service.markdown_report(wid)
            if request.args.get("preview") == "1":
                return jsonify({"markdown": md_text})
            return send_file(io.BytesIO(md_text.encode("utf-8")), mimetype="text/markdown", as_attachment=True, download_name=f"{service.dataset_stem(wid)}_report.md")
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    @bp.route("/api/export/charts/zip", methods=["GET"])
    def export_charts_zip() -> tuple[Response, int] | Response:
        wid = get_workspace_id()
        try:
            return send_file(io.BytesIO(service.charts_zip(wid)), mimetype="application/zip", as_attachment=True, download_name=f"{service.dataset_stem(wid)}_charts.zip")
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    return bp
