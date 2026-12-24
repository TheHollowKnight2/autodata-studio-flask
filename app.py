"""AutoData Studio — Flask Edition.

Complete, 100% dataset-agnostic Automated Data Analysis & Visualization web platform
exposing REST APIs for all 7 sections while reusing the pure-Python core modules.
"""

from __future__ import annotations

import hashlib
import math
import os
import secrets
import sys
import threading
import uuid
from typing import Any

import numpy as np
import pandas as pd
from flask import Flask, Response, jsonify, render_template, request, send_file, session

import io

# Add parent project root so we can reuse all pure-Python analytics modules cleanly
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import loader_flask as loader
from modules import cleaner, eda, exporter, preprocessor, quality, type_detector, visualizer

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or secrets.token_hex(32)
app.config["MAX_CONTENT_LENGTH"] = 200 * 1024 * 1024  # 200 MB upload limit

# Thread-safe server-side session store keyed by signed-cookie UUID
_STORE_LOCK = threading.RLock()
_STORE: dict[str, dict[str, Any]] = {}
MAX_UNDO_SNAPSHOTS = 15


def _new_state() -> dict[str, Any]:
    return {
        "raw_df": None,
        "raw_inspection_df": None,
        "dataset_meta": None,
        "raw_bytes": None,
        "raw_filename": None,
        "selected_sheet": None,
        "cleaned_df": None,
        "preprocessed_df": None,
        "preprocess_report": None,
        "cleaning_log": [],
        "undo_stack": [],
        "saved_charts": {},
        "last_chart": None,
        "missing_tokens": list(type_detector.DEFAULT_MISSING_MARKERS),
    }


def get_state() -> dict[str, Any]:
    """Retrieve or initialize the server-side state bucket for the current browser session."""
    sid = session.get("sid")
    with _STORE_LOCK:
        if not sid or sid not in _STORE:
            sid = str(uuid.uuid4())
            session["sid"] = sid
            _STORE[sid] = _new_state()
        return _STORE[sid]


def require_dataset(state: dict[str, Any]) -> tuple[pd.DataFrame | None, tuple[Response, int] | None]:
    df = state.get("cleaned_df")
    if df is None:
        return None, (jsonify({"error": "No dataset loaded yet. Please upload a CSV or Excel file first."}), 400)
    return df, None


def json_safe(obj: Any) -> Any:
    """Recursively convert NumPy/Pandas/NaN/Inf values into strict JSON-safe primitives."""
    if obj is None:
        return None
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (float, np.floating)):
        v = float(obj)
        return None if (math.isnan(v) or math.isinf(v)) else round(v, 6)
    if isinstance(obj, pd.Timestamp):
        return None if pd.isna(obj) else obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(x) for x in obj]
    if pd.isna(obj):
        return None
    return obj


def df_to_payload(df: pd.DataFrame | None, max_rows: int = 200, include_index: bool = False) -> dict[str, Any]:
    """Convert a DataFrame into a lightweight JSON table payload."""
    if df is None or (df.empty and len(df.columns) == 0):
        return {"columns": [], "rows": [], "total_rows": 0, "truncated": False}
    work = df.reset_index() if include_index else df
    sub = work.head(max_rows)
    columns = [str(c) for c in sub.columns]
    rows: list[list[Any]] = []
    for row in sub.itertuples(index=False, name=None):
        rows.append([json_safe(v) for v in row])
    return {
        "columns": columns,
        "rows": rows,
        "total_rows": int(len(df)),
        "truncated": len(df) > max_rows,
    }


def _push_cleaning_step(state: dict[str, Any], new_df: pd.DataFrame, log_entry: dict[str, Any]) -> None:
    stack: list[dict[str, Any]] = state["undo_stack"]
    stack.append({"df": state["cleaned_df"].copy(), "log_len": len(state["cleaning_log"])})
    if len(stack) > MAX_UNDO_SNAPSHOTS:
        stack.pop(0)
    state["cleaned_df"] = new_df
    state["cleaning_log"].append(log_entry)
    state["preprocessed_df"] = None
    state["preprocess_report"] = None


def _get_quality_report(
    state: dict[str, Any],
    sparsity_threshold: float = 0.70,
    iqr_multiplier: float = 1.5,
) -> dict[str, Any]:
    df = state["cleaned_df"]
    insp = state["raw_inspection_df"] if len(state["cleaning_log"]) == 0 else None
    return quality.compute_data_quality_report(
        df=df,
        inspection_df=insp,
        missing_tokens=state["missing_tokens"],
        high_sparsity_threshold=sparsity_threshold,
        iqr_multiplier=iqr_multiplier,
    )


def _state_summary(state: dict[str, Any]) -> dict[str, Any]:
    df = state.get("cleaned_df")
    if df is None:
        return {"has_dataset": False}

    schema = type_detector.analyze_schema(df, state["missing_tokens"])
    num_cols, cat_cols = type_detector.get_numeric_and_categorical_columns(df)
    meta = state.get("dataset_meta") or {}
    saved_list = [
        {"id": cid, "type": c["type"], "title": c["title"]}
        for cid, c in state["saved_charts"].items()
    ]
    return json_safe(
        {
            "has_dataset": True,
            "meta": meta,
            "rows": int(df.shape[0]),
            "cols": int(df.shape[1]),
            "raw_rows": int(state["raw_df"].shape[0]),
            "raw_cols": int(state["raw_df"].shape[1]),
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
            "missing_tokens": state["missing_tokens"],
            "cleaning_steps": len(state["cleaning_log"]),
            "undo_count": len(state["undo_stack"]),
            "has_preprocessed": state["preprocessed_df"] is not None,
            "saved_charts": saved_list,
        }
    )


def _apply_filters(df: pd.DataFrame, filters: dict[str, Any]) -> pd.DataFrame:
    """Apply dynamic multi-column filters (numeric range, categorical list, keyword, date range)."""
    out = df.copy()
    for col, spec in (filters or {}).items():
        if col not in out.columns or not isinstance(spec, dict):
            continue
        ftype = spec.get("type")
        if ftype == "numeric":
            mn = spec.get("min")
            mx = spec.get("max")
            if mn is not None and mn != "":
                out = out[pd.to_numeric(out[col], errors="coerce") >= float(mn)]
            if mx is not None and mx != "":
                out = out[pd.to_numeric(out[col], errors="coerce") <= float(mx)]
        elif ftype == "categorical":
            values = spec.get("values") or []
            if values:
                out = out[out[col].astype(str).isin([str(v) for v in values])]
        elif ftype == "text":
            kw = str(spec.get("keyword") or "").strip()
            if kw:
                out = out[out[col].fillna("").astype(str).str.contains(kw, case=False, regex=False)]
        elif ftype == "date":
            d_min = spec.get("min")
            d_max = spec.get("max")
            dt_s = pd.to_datetime(out[col], errors="coerce")
            if d_min:
                out = out[dt_s >= pd.to_datetime(d_min)]
                dt_s = pd.to_datetime(out[col], errors="coerce")
            if d_max:
                out = out[dt_s <= pd.to_datetime(d_max)]
    return out


# ---------------------------------------------------------------------------
# HTML Shell
# ---------------------------------------------------------------------------
@app.route("/")
def index() -> str:
    get_state()
    return render_template("index.html")


@app.route("/favicon.ico")
def favicon() -> tuple[str, int]:
    return "", 204


# ---------------------------------------------------------------------------
# Upload / Session / Undo / Reset
# ---------------------------------------------------------------------------
@app.route("/api/state", methods=["GET"])
def api_state() -> Response:
    return jsonify(_state_summary(get_state()))


@app.route("/api/upload", methods=["POST"])
def api_upload() -> tuple[Response, int] | Response:
    file = request.files.get("file")
    if file is None or not file.filename:
        return jsonify({"error": "No file selected."}), 400
    try:
        raw_bytes = file.read()
        filename = file.filename
        sheet_name = request.form.get("sheet_name") or None
        raw_df, raw_insp_df, meta = loader.load_dataset(raw_bytes, filename, sheet_name=sheet_name)

        state = get_state()
        with _STORE_LOCK:
            state["raw_df"] = raw_df.copy()
            state["raw_inspection_df"] = raw_insp_df.copy()
            state["dataset_meta"] = meta
            state["raw_bytes"] = raw_bytes
            state["raw_filename"] = filename
            state["selected_sheet"] = meta.get("sheet_name")
            state["cleaned_df"] = raw_df.copy()
            state["preprocessed_df"] = None
            state["preprocess_report"] = None
            state["cleaning_log"] = []
            state["undo_stack"] = []
            state["saved_charts"] = {}
            state["last_chart"] = None
            state["missing_tokens"] = list(type_detector.DEFAULT_MISSING_MARKERS)

        return jsonify({"message": f"Loaded {filename}", "state": _state_summary(state)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/switch-sheet", methods=["POST"])
def api_switch_sheet() -> tuple[Response, int] | Response:
    state = get_state()
    if state.get("raw_bytes") is None:
        return jsonify({"error": "No Excel workbook loaded."}), 400
    payload = request.get_json(silent=True) or {}
    sheet_name = payload.get("sheet_name")
    try:
        raw_df, raw_insp_df, meta = loader.load_dataset(
            state["raw_bytes"], state["raw_filename"], sheet_name=sheet_name
        )
        with _STORE_LOCK:
            state["raw_df"] = raw_df.copy()
            state["raw_inspection_df"] = raw_insp_df.copy()
            state["dataset_meta"] = meta
            state["selected_sheet"] = meta.get("sheet_name")
            state["cleaned_df"] = raw_df.copy()
            state["preprocessed_df"] = None
            state["preprocess_report"] = None
            state["cleaning_log"] = []
            state["undo_stack"] = []
            state["saved_charts"] = {}
            state["last_chart"] = None
        return jsonify({"message": f"Switched to sheet '{sheet_name}'", "state": _state_summary(state)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/undo", methods=["POST"])
def api_undo() -> tuple[Response, int] | Response:
    state = get_state()
    with _STORE_LOCK:
        stack = state["undo_stack"]
        if not stack:
            return jsonify({"error": "Nothing to undo."}), 400
        snap = stack.pop()
        state["cleaned_df"] = snap["df"]
        state["cleaning_log"] = state["cleaning_log"][: snap["log_len"]]
        state["preprocessed_df"] = None
        state["preprocess_report"] = None
    return jsonify({"message": "Reverted last cleaning step.", "state": _state_summary(state)})


@app.route("/api/reset", methods=["POST"])
def api_reset() -> tuple[Response, int] | Response:
    state = get_state()
    if state.get("raw_df") is None:
        return jsonify({"error": "No dataset loaded."}), 400
    with _STORE_LOCK:
        state["cleaned_df"] = state["raw_df"].copy()
        state["preprocessed_df"] = None
        state["preprocess_report"] = None
        state["cleaning_log"] = []
        state["undo_stack"] = []
    return jsonify({"message": "Dataset restored to raw upload.", "state": _state_summary(state)})


# ---------------------------------------------------------------------------
# Section 1: Dashboard
# ---------------------------------------------------------------------------
@app.route("/api/dashboard", methods=["GET"])
def api_dashboard() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    sparsity_pct = float(request.args.get("sparsity", 70))
    iqr_mult = float(request.args.get("iqr", 1.5))

    report = _get_quality_report(state, sparsity_threshold=sparsity_pct / 100.0, iqr_multiplier=iqr_mult)
    num_cols, cat_cols = type_detector.get_numeric_and_categorical_columns(df)
    miss = report["missing"]
    sparse_sample = df.loc[report["high_sparsity_indices"]] if report["high_sparsity_count"] > 0 else pd.DataFrame()

    return jsonify(
        json_safe(
            {
                "kpis": {
                    "rows": int(df.shape[0]),
                    "cols": int(df.shape[1]),
                    "raw_rows": int(state["raw_df"].shape[0]),
                    "raw_cols": int(state["raw_df"].shape[1]),
                    "missing_pct": round(float(miss["combined_missing_pct"]), 2),
                    "true_empty_cells": int(miss["true_empty_cells"]),
                    "placeholder_cells": int(miss["placeholder_cells"]),
                    "duplicate_rows": int(report["exact_duplicate_rows"]),
                    "id_alerts": int(len(report["id_duplicates_df"])),
                    "num_count": len(num_cols),
                    "cat_count": len(cat_cols),
                    "dt_count": len(report["schema"]["datetime_cols"]),
                    "quality_score": float(report["quality_score"]),
                },
                "score_breakdown": report["score_breakdown"],
                "issues_summary": report["issues_summary"],
                "placeholder_counts": miss["placeholder_counts"],
                "missing_per_column": df_to_payload(miss["per_column_df"], max_rows=100),
                "id_duplicates": df_to_payload(report["id_duplicates_df"], max_rows=50),
                "text_issues": df_to_payload(report["text_issues_df"], max_rows=100),
                "polluted_numeric": df_to_payload(report["polluted_numeric_df"], max_rows=100),
                "high_sparsity_count": int(report["high_sparsity_count"]),
                "high_sparsity_sample": df_to_payload(sparse_sample, max_rows=25),
                "multiselect": df_to_payload(report["multiselect_df"], max_rows=50),
                "outliers": df_to_payload(report["outliers_df"], max_rows=100),
                "negatives": df_to_payload(report["negatives_df"], max_rows=100),
                "negative_values_count": int(report["total_negatives"]),
            }
        )
    )


# ---------------------------------------------------------------------------
# Section 2: Data Explorer
# ---------------------------------------------------------------------------
@app.route("/api/explorer", methods=["GET"])
def api_explorer() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    n = max(1, min(100, int(request.args.get("n", 10))))
    schema = type_detector.analyze_schema(df, state["missing_tokens"])
    num_cols, cat_cols = type_detector.get_numeric_and_categorical_columns(df)
    _, mem_readable = loader.get_memory_usage_readable(df)
    desc_df = eda.compute_descriptive_stats(df, num_cols) if num_cols else pd.DataFrame()
    cat_desc = (
        df[cat_cols].astype("object").describe().T.reset_index().rename(columns={"index": "Column"})
        if cat_cols
        else pd.DataFrame()
    )

    # Filter widget metadata so frontend builds sliders/multiselects/search dynamically
    filter_meta: list[dict[str, Any]] = []
    for col in df.columns:
        s = df[col]
        if pd.api.types.is_numeric_dtype(s.dtype) and not pd.api.types.is_bool_dtype(s.dtype):
            non_na = s.dropna()
            if not non_na.empty:
                filter_meta.append(
                    {"column": col, "kind": "numeric", "min": json_safe(non_na.min()), "max": json_safe(non_na.max())}
                )
        elif pd.api.types.is_datetime64_any_dtype(s.dtype):
            non_na = s.dropna()
            if not non_na.empty:
                filter_meta.append(
                    {"column": col, "kind": "date", "min": non_na.min().strftime("%Y-%m-%d"), "max": non_na.max().strftime("%Y-%m-%d")}
                )
        else:
            uniq_cnt = int(s.nunique(dropna=True))
            if uniq_cnt <= 50:
                opts = sorted(s.dropna().astype(str).unique().tolist())
                filter_meta.append({"column": col, "kind": "categorical", "options": opts})
            else:
                filter_meta.append({"column": col, "kind": "text", "unique_count": uniq_cnt})

    return jsonify(
        json_safe(
            {
                "rows": int(df.shape[0]),
                "cols": int(df.shape[1]),
                "memory_readable": mem_readable,
                "meta": state.get("dataset_meta") or {},
                "overview": df_to_payload(schema["overview_df"], max_rows=300),
                "numeric_cols": num_cols,
                "categorical_cols": cat_cols,
                "head": df_to_payload(df.head(n), max_rows=n),
                "tail": df_to_payload(df.tail(n), max_rows=n),
                "descriptive": df_to_payload(desc_df, max_rows=200),
                "categorical_summary": df_to_payload(cat_desc, max_rows=200),
                "filter_meta": filter_meta,
            }
        )
    )


@app.route("/api/explorer/filter", methods=["POST"])
def api_explorer_filter() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    payload = request.get_json(silent=True) or {}
    try:
        filtered = _apply_filters(df, payload.get("filters") or {})
        return jsonify(
            json_safe(
                {
                    "matched_rows": int(len(filtered)),
                    "total_rows": int(len(df)),
                    "pct": round(len(filtered) / max(len(df), 1) * 100.0, 2),
                    "preview": df_to_payload(filtered, max_rows=150),
                }
            )
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/explorer/filter/download", methods=["POST"])
def api_explorer_filter_download() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    payload = request.get_json(silent=True) or {}
    try:
        filtered = _apply_filters(df, payload.get("filters") or {})
        data = exporter.dataframe_to_csv_bytes(filtered)
        return send_file(io.BytesIO(data), mimetype="text/csv", as_attachment=True, download_name="filtered_dataset.csv")
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


# ---------------------------------------------------------------------------
# Section 3: Data Cleaning
# ---------------------------------------------------------------------------
@app.route("/api/clean/log", methods=["GET"])
def api_clean_log() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    raw_df = state["raw_df"]
    miss_counts = df.isna().sum()
    cols_with_na = miss_counts[miss_counts > 0].sort_values(ascending=False)
    missing_summary = [
        {
            "column": str(col),
            "missing_count": int(cnt),
            "missing_pct": round(float(cnt) / max(len(df), 1) * 100.0, 2),
            "dtype": str(df[col].dtype),
        }
        for col, cnt in cols_with_na.items()
    ]
    num_cols, _ = type_detector.get_numeric_and_categorical_columns(df)
    negative_summary = []
    for col in num_cols:
        s_num = pd.to_numeric(df[col], errors="coerce").dropna()
        neg = s_num[s_num < 0]
        if len(neg) > 0:
            negative_summary.append(
                {
                    "column": str(col),
                    "negative_count": int(len(neg)),
                    "negative_pct": round(float(len(neg)) / max(len(s_num), 1) * 100.0, 2),
                    "min_value": round(float(neg.min()), 4),
                    "samples": ", ".join(f"{v:.4g}" for v in neg.drop_duplicates().head(5).tolist()),
                }
            )
    negative_summary.sort(key=lambda r: r["negative_count"], reverse=True)
    return jsonify(
        json_safe(
            {
                "raw_rows": int(raw_df.shape[0]),
                "raw_cols": int(raw_df.shape[1]),
                "cur_rows": int(df.shape[0]),
                "cur_cols": int(df.shape[1]),
                "raw_na_pct": round(float(raw_df.isna().sum().sum() / max(raw_df.size, 1) * 100.0), 2),
                "cur_na_pct": round(float(df.isna().sum().sum() / max(df.size, 1) * 100.0), 2),
                "cur_na_cells": int(df.isna().sum().sum()),
                "cur_duplicates": int(df.duplicated().sum()),
                "undo_count": len(state["undo_stack"]),
                "missing_summary": missing_summary,
                "negative_summary": negative_summary,
                "log": state["cleaning_log"],
            }
        )
    )


@app.route("/api/clean/markers", methods=["POST"])
def api_clean_markers() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        tokens = [str(t).strip() for t in (p.get("tokens") or []) if str(t).strip()]
        cols = p.get("columns") or [c for c in df.columns if type_detector.is_text_like_series(df[c])]
        conv_empty = bool(p.get("convert_empty_strings", True))
        with _STORE_LOCK:
            state["missing_tokens"] = tokens
            new_df, entry = cleaner.standardize_missing_markers(df, cols, tokens, convert_empty_strings=conv_empty)
            _push_cleaning_step(state, new_df, entry)
        return jsonify({"message": entry["details"], "entry": entry, "state": _state_summary(state)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/clean/text", methods=["POST"])
def api_clean_text() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        cols = p.get("columns") or []
        if not cols:
            return jsonify({"error": "Select at least one text column."}), 400
        with _STORE_LOCK:
            new_df, entry = cleaner.normalize_text_columns(
                df, cols, trim_whitespace=bool(p.get("trim_whitespace", True)), case_mode=p.get("case_mode", "canonical")
            )
            _push_cleaning_step(state, new_df, entry)
        return jsonify({"message": entry["details"], "entry": entry, "state": _state_summary(state)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/clean/types/preview", methods=["POST"])
def api_clean_types_preview() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    cols = p.get("columns") or []
    target = p.get("target_type", "numeric")
    strip_dec = bool(p.get("strip_decorations", True))
    rows = []
    for c in cols:
        if c in df.columns:
            info = cleaner.preview_type_conversion(df, c, target, strip_decorations=strip_dec)
            rows.append({"column": c, "current_dtype": str(df[c].dtype), **info})
    return jsonify(json_safe({"preview": rows}))


@app.route("/api/clean/types/apply", methods=["POST"])
def api_clean_types_apply() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        cols = p.get("columns") or []
        if not cols:
            return jsonify({"error": "Select at least one column to convert."}), 400
        with _STORE_LOCK:
            new_df, entry = cleaner.convert_column_types(
                df, cols, target_type=p.get("target_type", "numeric"), strip_decorations=bool(p.get("strip_decorations", True))
            )
            _push_cleaning_step(state, new_df, entry)
        return jsonify({"message": entry["details"], "entry": entry, "state": _state_summary(state)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/clean/duplicates/preview", methods=["POST"])
def api_clean_dups_preview() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        mode = p.get("mode", "exact")
        subset_cols = p.get("subset_cols") or []
        warnings = cleaner.subset_missingness_warning(df, subset_cols) if mode == "subset" else []
        prev = cleaner.detect_duplicates_preview(
            df,
            mode=mode,
            id_col=p.get("id_col"),
            strip_suffix=bool(p.get("strip_suffix", False)),
            suffix_regex=p.get("suffix_regex") or r"(_DUP|-DUP|_DUPLICATE|-DUPLICATE|_COPY|-COPY)$",
            subset_cols=subset_cols,
            keep=p.get("keep", "first"),
        )
        return jsonify(
            json_safe(
                {
                    "duplicate_count": prev["duplicate_count"],
                    "label": prev["label"],
                    "warnings": warnings,
                    "sample": df_to_payload(prev["sample_df"], max_rows=15),
                }
            )
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/clean/duplicates/remove", methods=["POST"])
def api_clean_dups_remove() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        with _STORE_LOCK:
            new_df, entry = cleaner.remove_duplicates(
                df,
                mode=p.get("mode", "exact"),
                id_col=p.get("id_col"),
                strip_suffix=bool(p.get("strip_suffix", False)),
                suffix_regex=p.get("suffix_regex") or r"(_DUP|-DUP|_DUPLICATE|-DUPLICATE|_COPY|-COPY)$",
                subset_cols=p.get("subset_cols") or [],
                keep=p.get("keep", "first"),
            )
            _push_cleaning_step(state, new_df, entry)
        return jsonify({"message": entry["details"], "entry": entry, "state": _state_summary(state)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/clean/missing", methods=["POST"])
def api_clean_missing() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        strat = p.get("strategy", "drop_rows_threshold")
        cols = p.get("columns") or list(df.columns)
        with _STORE_LOCK:
            new_df, entry = cleaner.handle_missing_values(
                df,
                strategy=strat,
                columns=cols,
                threshold_pct=float(p.get("threshold_pct", 70)),
                custom_value=p.get("custom_value"),
            )
            _push_cleaning_step(state, new_df, entry)
        return jsonify({"message": entry["details"], "entry": entry, "state": _state_summary(state)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/clean/outliers/preview", methods=["POST"])
def api_clean_outliers_preview() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    cols = p.get("columns") or []
    mult = float(p.get("multiplier", 1.5))
    rows = []
    for c in cols:
        if c in df.columns:
            st_info = cleaner.compute_iqr_stats(df, c, multiplier=mult)
            if st_info["valid"]:
                rows.append(
                    {
                        "column": c,
                        "q1": round(st_info["q1"], 4),
                        "q3": round(st_info["q3"], 4),
                        "iqr": round(st_info["iqr"], 4),
                        "lower": round(st_info["lower"], 4),
                        "upper": round(st_info["upper"], 4),
                        "outlier_count": st_info["outlier_count"],
                        "outlier_pct": round(st_info["outlier_pct"], 2),
                        "sample_outliers": [round(float(v), 4) for v in st_info["sample_outliers"][:5]],
                    }
                )
    return jsonify(json_safe({"stats": rows}))


@app.route("/api/clean/outliers/apply", methods=["POST"])
def api_clean_outliers_apply() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        cols = p.get("columns") or []
        with _STORE_LOCK:
            new_df, entry = cleaner.handle_outliers_iqr(
                df, cols, action=p.get("action", "flag"), multiplier=float(p.get("multiplier", 1.5))
            )
            _push_cleaning_step(state, new_df, entry)
        return jsonify({"message": entry["details"], "entry": entry, "state": _state_summary(state)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/clean/range", methods=["POST"])
def api_clean_range() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        cols = p.get("columns")
        if not cols and p.get("column"):
            cols = [p.get("column")]
        cols = [str(c) for c in (cols or []) if c]
        if not cols:
            return jsonify({"error": "Select at least one numeric column."}), 400
        mn = float(p["min_val"]) if p.get("min_val") not in (None, "") else None
        mx = float(p["max_val"]) if p.get("max_val") not in (None, "") else None
        with _STORE_LOCK:
            if len(cols) == 1:
                new_df, entry = cleaner.apply_valid_range_filter(df, cols[0], mn, mx, action=p.get("action", "remove"))
            else:
                new_df, entry = cleaner.apply_valid_range_filter_multi(df, cols, mn, mx, action=p.get("action", "remove"))
            _push_cleaning_step(state, new_df, entry)
        return jsonify({"message": entry["details"], "entry": entry, "state": _state_summary(state)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/clean/negatives", methods=["POST"])
def api_clean_negatives() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        cols = [str(c) for c in (p.get("columns") or []) if c]
        if not cols:
            return jsonify({"error": "Select at least one numeric column."}), 400
        with _STORE_LOCK:
            new_df, entry = cleaner.handle_negative_values(df, cols, action=p.get("action", "set_nan"))
            _push_cleaning_step(state, new_df, entry)
        return jsonify({"message": entry["details"], "entry": entry, "state": _state_summary(state)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


# ---------------------------------------------------------------------------
# Section 4: EDA
# ---------------------------------------------------------------------------
@app.route("/api/eda/descriptive", methods=["GET"])
def api_eda_descriptive() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    num_cols, _ = type_detector.get_numeric_and_categorical_columns(df)
    desc = eda.compute_descriptive_stats(df, num_cols) if num_cols else pd.DataFrame()
    return jsonify(json_safe({"table": df_to_payload(desc, max_rows=200)}))


@app.route("/api/eda/frequency", methods=["POST"])
def api_eda_frequency() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        res = eda.compute_frequency_distribution(
            df,
            column=p.get("column", ""),
            split_delimited=bool(p.get("split_delimited", False)),
            delimiter=p.get("delimiter") or ";",
            top_n=int(p.get("top_n", 50)),
        )
        return jsonify(json_safe({"meta": res["meta"], "table": df_to_payload(res["table"], max_rows=100)}))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/eda/groupby", methods=["POST"])
def api_eda_groupby() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        grp_df = eda.compute_groupby_aggregation(
            df,
            group_cols=p.get("group_cols") or [],
            target_cols=p.get("target_cols") or [],
            agg_funcs=p.get("agg_funcs") or [],
            min_group_size=int(p.get("min_group_size", 1)),
        )
        return jsonify(json_safe({"table": df_to_payload(grp_df, max_rows=200)}))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/eda/correlations", methods=["GET"])
def api_eda_correlations() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    method = request.args.get("method", "pearson")
    num_cols, _ = type_detector.get_numeric_and_categorical_columns(df)
    corr_mat, top_pairs = eda.compute_correlations(df, num_cols, method=method)
    return jsonify(
        json_safe(
            {
                "matrix": df_to_payload(corr_mat.round(3), max_rows=60, include_index=True) if not corr_mat.empty else df_to_payload(pd.DataFrame()),
                "top_pairs": df_to_payload(top_pairs, max_rows=30),
            }
        )
    )


@app.route("/api/eda/relationship", methods=["POST"])
def api_eda_relationship() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        rel = eda.analyze_relationship(df, p.get("col_x", ""), p.get("col_y", ""))
        out: dict[str, Any] = {k: v for k, v in rel.items() if not isinstance(v, pd.DataFrame)}
        for df_key in ("summary_df", "counts_df", "row_pct_df", "col_pct_df"):
            if df_key in rel:
                out[df_key] = df_to_payload(rel[df_key], max_rows=60, include_index=(df_key != "summary_df"))
        return jsonify(json_safe(out))
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


# ---------------------------------------------------------------------------
# Section 5: Visualization Studio
# ---------------------------------------------------------------------------
@app.route("/api/viz/render", methods=["POST"])
def api_viz_render() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    ctype = p.get("chart_type", "Histogram")
    try:
        if ctype == "Histogram":
            fig, png, meta = visualizer.build_histogram(
                df, p["num_col"], bins=int(p.get("bins", 30)), color_col=p.get("color_col") or None
            )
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
                df,
                p["cat_col"],
                metric_col=p.get("metric_col") or None,
                agg_func=p.get("agg_func", "count"),
                top_n=int(p.get("top_n", 8)),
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
            return jsonify({"error": f"Unknown chart type: {ctype}"}), 400

        html_bytes = visualizer.figure_to_html_bytes(fig)
        with _STORE_LOCK:
            state["last_chart"] = {
                "type": meta.get("type", ctype),
                "title": meta.get("title", ctype),
                "png_bytes": png,
                "html_bytes": html_bytes,
            }
        import json as pyjson

        return jsonify({"meta": meta, "plotly": pyjson.loads(fig.to_json())})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/viz/save", methods=["POST"])
def api_viz_save() -> tuple[Response, int] | Response:
    state = get_state()
    last = state.get("last_chart")
    if not last:
        return jsonify({"error": "Render a chart first before saving."}), 400
    with _STORE_LOCK:
        stem = visualizer.sanitize_filename(last["title"])
        cid = f"{stem}_{len(state['saved_charts']) + 1}_{secrets.token_hex(2)}"
        state["saved_charts"][cid] = {
            "id": cid,
            "type": last["type"],
            "title": last["title"],
            "png_bytes": last["png_bytes"],
        }
    return jsonify({"message": f"Saved '{last['title']}' to report.", "state": _state_summary(state)})


@app.route("/api/viz/saved/<chart_id>", methods=["DELETE"])
def api_viz_delete(chart_id: str) -> Response:
    state = get_state()
    with _STORE_LOCK:
        state["saved_charts"].pop(chart_id, None)
    return jsonify({"message": "Chart removed.", "state": _state_summary(state)})


@app.route("/api/viz/last/png", methods=["GET"])
def api_viz_last_png() -> tuple[Response, int] | Response:
    last = get_state().get("last_chart")
    if not last:
        return jsonify({"error": "No chart rendered yet."}), 400
    fname = f"{visualizer.sanitize_filename(last['title'])}.png"
    return send_file(io.BytesIO(last["png_bytes"]), mimetype="image/png", as_attachment=True, download_name=fname)


@app.route("/api/viz/last/html", methods=["GET"])
def api_viz_last_html() -> tuple[Response, int] | Response:
    last = get_state().get("last_chart")
    if not last:
        return jsonify({"error": "No chart rendered yet."}), 400
    fname = f"{visualizer.sanitize_filename(last['title'])}.html"
    return send_file(io.BytesIO(last["html_bytes"]), mimetype="text/html", as_attachment=True, download_name=fname)


@app.route("/api/viz/saved/<chart_id>/png", methods=["GET"])
def api_viz_saved_png(chart_id: str) -> tuple[Response, int] | Response:
    chart = get_state()["saved_charts"].get(chart_id)
    if not chart:
        return jsonify({"error": "Saved chart not found."}), 404
    as_att = request.args.get("download", "0") == "1"
    fname = f"{visualizer.sanitize_filename(chart['title'])}.png"
    return send_file(io.BytesIO(chart["png_bytes"]), mimetype="image/png", as_attachment=as_att, download_name=fname)


# ---------------------------------------------------------------------------
# Section 6: Data Preprocessing
# ---------------------------------------------------------------------------
@app.route("/api/preprocess/suggestions", methods=["GET"])
def api_prep_suggestions() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    schema = type_detector.analyze_schema(df, state["missing_tokens"])
    suggested = preprocessor.suggest_exclusions(schema)
    card = {c: int(df[c].nunique(dropna=True)) for c in df.columns}
    return jsonify(json_safe({"suggested_exclusions": suggested, "cardinality": card}))


@app.route("/api/preprocess/run", methods=["POST"])
def api_prep_run() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    p = request.get_json(silent=True) or {}
    try:
        res = preprocessor.run_preprocessing_pipeline(
            df=df,
            exclude_cols=p.get("exclude_cols") or [],
            missing_strategy=p.get("missing_strategy", "impute"),
            numeric_impute=p.get("numeric_impute", "median"),
            cat_impute=p.get("cat_impute", "mode"),
            label_encode_cols=p.get("label_encode_cols") or [],
            onehot_encode_cols=p.get("onehot_encode_cols") or [],
            drop_first=bool(p.get("drop_first", False)),
            standard_scale_cols=p.get("standard_scale_cols") or [],
            minmax_scale_cols=p.get("minmax_scale_cols") or [],
        )
        hc_warn = preprocessor.check_high_cardinality(df, p.get("onehot_encode_cols") or [], threshold=30)
        with _STORE_LOCK:
            state["preprocessed_df"] = res["preprocessed_df"]
            state["preprocess_report"] = res
        return jsonify(
            json_safe(
                {
                    "message": "Preprocessing pipeline completed.",
                    "shape_before": list(res["shape_before"]),
                    "shape_after": list(res["shape_after"]),
                    "pipeline_summary": res["pipeline_summary"],
                    "missing_actions": res["missing_actions"],
                    "scaling_warnings": res["scaling_warnings"],
                    "high_cardinality_warnings": hc_warn,
                    "label_mappings": res["label_mappings"],
                    "before_preview": df_to_payload(df, max_rows=15),
                    "after_preview": df_to_payload(res["preprocessed_df"], max_rows=15),
                    "numeric_summary_before": df_to_payload(res["numeric_summary_before"], max_rows=50, include_index=True),
                    "numeric_summary_after": df_to_payload(res["numeric_summary_after"], max_rows=50, include_index=True),
                    "state": _state_summary(state),
                }
            )
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


# ---------------------------------------------------------------------------
# Section 7: Export & Download
# ---------------------------------------------------------------------------
def _dataset_stem(state: dict[str, Any]) -> str:
    fname = (state.get("dataset_meta") or {}).get("filename", "dataset")
    return visualizer.sanitize_filename(fname.rsplit(".", 1)[0])


@app.route("/api/export/cleaned/csv", methods=["GET"])
def export_cleaned_csv() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    return send_file(
        io.BytesIO(exporter.dataframe_to_csv_bytes(df)),
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"{_dataset_stem(state)}_cleaned.csv",
    )


@app.route("/api/export/cleaned/xlsx", methods=["GET"])
def export_cleaned_xlsx() -> tuple[Response, int] | Response:
    state = get_state()
    df, err = require_dataset(state)
    if err:
        return err
    try:
        log_df = pd.DataFrame(state["cleaning_log"]) if state["cleaning_log"] else None
        data = exporter.dataframe_to_excel_bytes(
            df, sheet_name="Cleaned_Data", extra_sheets={"Cleaning_Log": log_df} if log_df is not None else None
        )
        return send_file(
            io.BytesIO(data),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name=f"{_dataset_stem(state)}_cleaned.xlsx",
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


@app.route("/api/export/preprocessed/csv", methods=["GET"])
def export_prep_csv() -> tuple[Response, int] | Response:
    state = get_state()
    prep = state.get("preprocessed_df")
    if prep is None:
        return jsonify({"error": "Run Data Preprocessing first."}), 400
    return send_file(
        io.BytesIO(exporter.dataframe_to_csv_bytes(prep)),
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"{_dataset_stem(state)}_preprocessed.csv",
    )


@app.route("/api/export/preprocessed/xlsx", methods=["GET"])
def export_prep_xlsx() -> tuple[Response, int] | Response:
    state = get_state()
    prep = state.get("preprocessed_df")
    if prep is None:
        return jsonify({"error": "Run Data Preprocessing first."}), 400
    try:
        data = exporter.dataframe_to_excel_bytes(prep, sheet_name="Preprocessed_Data")
        return send_file(
            io.BytesIO(data),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name=f"{_dataset_stem(state)}_preprocessed.xlsx",
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 400


def _build_report_inputs(state: dict[str, Any]) -> tuple[str, pd.DataFrame, tuple[int, int], dict[str, Any], list[dict[str, Any]], pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    df = state["cleaned_df"]
    dataset_name = (state.get("dataset_meta") or {}).get("filename", "dataset")
    q_rep = _get_quality_report(state)
    num_cols, _ = type_detector.get_numeric_and_categorical_columns(df)
    desc = eda.compute_descriptive_stats(df, num_cols) if num_cols else pd.DataFrame()
    _, top_corr = eda.compute_correlations(df, num_cols) if len(num_cols) >= 2 else (pd.DataFrame(), pd.DataFrame())
    return dataset_name, df, state["raw_df"].shape, q_rep, state["cleaning_log"], desc, top_corr, state["saved_charts"]


@app.route("/api/export/report/pdf", methods=["GET"])
def export_report_pdf() -> tuple[Response, int] | Response:
    state = get_state()
    _, err = require_dataset(state)
    if err:
        return err
    try:
        data = exporter.build_pdf_report(*_build_report_inputs(state))
        return send_file(
            io.BytesIO(data), mimetype="application/pdf", as_attachment=True, download_name=f"{_dataset_stem(state)}_report.pdf"
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/export/report/html", methods=["GET"])
def export_report_html() -> tuple[Response, int] | Response:
    state = get_state()
    _, err = require_dataset(state)
    if err:
        return err
    try:
        data = exporter.build_html_report(*_build_report_inputs(state))
        return send_file(
            io.BytesIO(data), mimetype="text/html", as_attachment=True, download_name=f"{_dataset_stem(state)}_report.html"
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/export/report/md", methods=["GET"])
def export_report_md() -> tuple[Response, int] | Response:
    state = get_state()
    _, err = require_dataset(state)
    if err:
        return err
    try:
        md_text = exporter.build_markdown_report(*_build_report_inputs(state))
        if request.args.get("preview") == "1":
            return jsonify({"markdown": md_text})
        return send_file(
            io.BytesIO(md_text.encode("utf-8")),
            mimetype="text/markdown",
            as_attachment=True,
            download_name=f"{_dataset_stem(state)}_report.md",
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/export/charts/zip", methods=["GET"])
def export_charts_zip() -> tuple[Response, int] | Response:
    state = get_state()
    saved = state.get("saved_charts") or {}
    if not saved:
        return jsonify({"error": "No saved charts yet."}), 400
    data = exporter.build_charts_zip_bytes(saved)
    return send_file(
        io.BytesIO(data),
        mimetype="application/zip",
        as_attachment=True,
        download_name=f"{_dataset_stem(state)}_charts.zip",
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
