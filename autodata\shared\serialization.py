"""JSON-safe serialization and table payload helpers."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd
from flask import Response, jsonify


def json_safe(obj: Any) -> Any:
    """Recursively convert NumPy/Pandas/NaN/Inf values into strict JSON primitives."""
    if obj is None or isinstance(obj, bool):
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
    rows = [[json_safe(v) for v in row] for row in sub.itertuples(index=False, name=None)]
    return {
        "columns": columns,
        "rows": rows,
        "total_rows": int(len(df)),
        "truncated": len(df) > max_rows,
    }


def require_dataset_response(df: pd.DataFrame | None) -> tuple[Response, int] | None:
    if df is None:
        return jsonify({"error": "No dataset loaded yet. Please upload a CSV or Excel file first."}), 400
    return None
