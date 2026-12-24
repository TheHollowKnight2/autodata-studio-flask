"""Pure multi-column filtering engine and filter metadata builder."""

from __future__ import annotations

from typing import Any

import pandas as pd

from autodata.shared import json_safe


def build_filter_metadata(df: pd.DataFrame) -> list[dict[str, Any]]:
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
                    {
                        "column": col,
                        "kind": "date",
                        "min": non_na.min().strftime("%Y-%m-%d"),
                        "max": non_na.max().strftime("%Y-%m-%d"),
                    }
                )
        else:
            uniq_cnt = int(s.nunique(dropna=True))
            if uniq_cnt <= 50:
                filter_meta.append(
                    {"column": col, "kind": "categorical", "options": sorted(s.dropna().astype(str).unique().tolist())}
                )
            else:
                filter_meta.append({"column": col, "kind": "text", "unique_count": uniq_cnt})
    return filter_meta


def apply_filters(df: pd.DataFrame, filters: dict[str, Any]) -> pd.DataFrame:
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
