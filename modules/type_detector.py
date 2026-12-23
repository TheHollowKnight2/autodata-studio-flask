"""Automatic dataset-agnostic semantic data type detection."""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pandas as pd

DEFAULT_MISSING_MARKERS: tuple[str, ...] = (
    "unknown",
    "n/a",
    "na",
    "not specified",
    "none",
    "null",
    "nil",
    "nan",
    "missing",
    "-",
    "--",
    "?",
)

# Generic structural suffix patterns indicating potential near-duplicate IDs
ID_SUFFIX_REGEX = re.compile(r"(?:_DUP|-DUP|_DUPLICATE|-DUPLICATE|_COPY|-COPY|_OLD|-OLD)$", re.IGNORECASE)
GENERIC_ID_NAME_TOKENS: tuple[str, ...] = (
    "id",
    "uuid",
    "guid",
    "code",
    "key",
    "ref",
    "sku",
    "serial",
    "record",
    "identifier",
    "number",
    "no",
    "num",
)
CURRENCY_CLEAN_REGEX = re.compile(r"^[\s$€£¥₹CHF]*([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)[\s%]*$")
PURE_NUMERIC_REGEX = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")


def normalize_missing_token_set(tokens: list[str] | tuple[str, ...] | set[str] | None = None) -> set[str]:
    """Return a normalized lowercase set of placeholder missing markers."""
    source = DEFAULT_MISSING_MARKERS if tokens is None else tokens
    normalized = {str(t).strip().lower() for t in source if str(t).strip() != ""}
    return normalized


def is_text_like_series(series: pd.Series) -> bool:
    """Return True if a series has object, string, or category dtype (pandas 2.x/3.x safe)."""
    dtype = series.dtype
    return (
        pd.api.types.is_string_dtype(dtype)
        or pd.api.types.is_object_dtype(dtype)
        or isinstance(dtype, pd.CategoricalDtype)
    )


def get_non_missing_strings(
    series: pd.Series,
    missing_tokens: set[str] | None = None,
    max_sample: int | None = None,
) -> pd.Series:
    """Extract stripped string representations of values that are not NaN or missing markers."""
    tokens = normalize_missing_token_set() if missing_tokens is None else missing_tokens
    valid = series.dropna()
    if len(valid) == 0:
        return pd.Series([], dtype="object")
    if max_sample is not None and len(valid) > max_sample:
        valid = valid.iloc[:max_sample]
    str_vals = valid.astype(str).str.strip()
    mask = (str_vals != "") & (~str_vals.str.lower().isin(tokens))
    return str_vals[mask]


def strip_numeric_decorations(val: Any) -> str:
    """Strip common whitespace, grouping commas, currency symbols, and percent signs."""
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return ""
    s = str(val).strip()
    if not s:
        return s
    match = CURRENCY_CLEAN_REGEX.match(s)
    if match:
        return match.group(1).replace(",", "")
    return s.replace(",", "")


def detect_numeric_as_text(
    series: pd.Series,
    missing_tokens: set[str] | None = None,
    min_parseable_ratio: float = 0.50,
) -> dict[str, Any]:
    """Detect whether a text-like column actually holds numeric values (possibly polluted)."""
    result: dict[str, Any] = {
        "is_numeric_as_text": False,
        "parseable_ratio": 0.0,
        "raw_parseable_ratio": 0.0,
        "valid_numeric_count": 0,
        "invalid_count": 0,
        "has_decorations": False,
        "sample_invalid": [],
    }
    if not is_text_like_series(series) or pd.api.types.is_bool_dtype(series.dtype):
        return result

    non_missing = get_non_missing_strings(series, missing_tokens)
    total = len(non_missing)
    if total == 0:
        return result

    # Inspect raw non-null values before stripping markers/whitespace so pollution is visible
    raw_non_null = series.dropna().astype(str)
    tokens = normalize_missing_token_set() if missing_tokens is None else missing_tokens
    raw_ws_count = int(((raw_non_null != raw_non_null.str.strip()) & (raw_non_null.str.strip() != "")).sum())
    marker_count = int(raw_non_null.str.strip().str.lower().isin(tokens).sum())

    raw_coerced = pd.to_numeric(non_missing, errors="coerce")
    raw_valid = int(raw_coerced.notna().sum())

    # Only inspect stripped/decorated coercion if not already clean numeric
    decorated = non_missing.map(strip_numeric_decorations)
    dec_coerced = pd.to_numeric(decorated, errors="coerce")
    dec_valid = int(dec_coerced.notna().sum())

    raw_ratio = raw_valid / total
    dec_ratio = dec_valid / total
    invalid_mask = dec_coerced.isna()
    invalid_vals = non_missing[invalid_mask]

    result["raw_parseable_ratio"] = raw_ratio
    result["parseable_ratio"] = dec_ratio
    result["valid_numeric_count"] = dec_valid
    result["invalid_count"] = int(invalid_mask.sum())
    result["whitespace_count"] = raw_ws_count
    result["marker_count"] = marker_count
    result["has_decorations"] = (dec_valid > raw_valid) or (raw_ws_count > 0) or (marker_count > 0)
    result["sample_invalid"] = invalid_vals.drop_duplicates().head(6).tolist()

    # Avoid misclassifying boolean-like words or pure empty strings
    if dec_ratio >= min_parseable_ratio and dec_valid >= 2:
        result["is_numeric_as_text"] = True
    return result


def detect_delimited_column(
    series: pd.Series,
    missing_tokens: set[str] | None = None,
) -> dict[str, Any]:
    """Auto-detect multi-select columns containing ';'- or ','-separated lists."""
    result: dict[str, Any] = {
        "is_delimited": False,
        "delimiter": None,
        "delimited_ratio": 0.0,
        "avg_items": 1.0,
        "unique_items": 0,
        "sample_items": [],
    }
    if not is_text_like_series(series):
        return result

    non_missing = get_non_missing_strings(series, missing_tokens, max_sample=5000)
    total = len(non_missing)
    if total < 3:
        return result

    # Skip mostly numeric text (e.g., "1,200.50")
    if non_missing.map(lambda x: bool(PURE_NUMERIC_REGEX.match(x))).mean() > 0.7:
        return result

    # Prefer ';' first since it rarely appears inside prose or formatted numbers
    for delim in (";", ","):
        has_delim = non_missing.str.contains(re.escape(delim), regex=True)
        ratio = float(has_delim.mean())
        min_ratio = 0.08 if delim == ";" else 0.25
        if ratio < min_ratio:
            continue

        split_lists = non_missing.str.split(delim)
        avg_items = float(split_lists.map(len).mean())
        # Filter out long prose sentences when checking commas
        flat_items = [
            item.strip()
            for sublist in split_lists.tolist()
            for item in sublist
            if item.strip() != ""
        ]
        if not flat_items:
            continue

        unique_items = sorted(set(flat_items))
        avg_item_len = float(np.mean([len(x) for x in flat_items[:2000]]))
        # Guard against prose paragraphs for comma delimiter
        if delim == "," and (avg_item_len > 30 or len(unique_items) > max(120, int(0.6 * total))):
            continue
        if delim == ";" and avg_items < 1.08:
            continue

        # Ensure repeated tokens exist across rows AND recombine across distinct full strings
        # (prevents static labels like "Bachelor's degree (B.A., B.S.)" or "Developer, full-stack"
        # from being misclassified as multi-select delimited columns).
        if delim == ",":
            if len(flat_items) <= len(unique_items) * 1.15:
                continue
            unique_vals = non_missing.drop_duplicates().tolist()
            # Skip columns containing parenthetical abbreviation lists or thousands commas
            if non_missing.str.contains(r"\([^)]*,[^)]*\)|\d,\d{3}", regex=True).mean() > 0.15:
                continue
            # Count in how many DISTINCT full-cell strings each token appears
            token_in_distinct_rows: dict[str, int] = {}
            for uv in unique_vals[:2000]:
                for tok in {p.strip() for p in uv.split(",") if p.strip()}:
                    token_in_distinct_rows[tok] = token_in_distinct_rows.get(tok, 0) + 1
            recombining_ratio = float(
                np.mean([cnt >= 2 for cnt in token_in_distinct_rows.values()])
            ) if token_in_distinct_rows else 0.0
            if recombining_ratio < 0.35:
                continue

        result.update(
            {
                "is_delimited": True,
                "delimiter": delim,
                "delimited_ratio": ratio,
                "avg_items": avg_items,
                "unique_items": len(unique_items),
                "sample_items": unique_items[:8],
            }
        )
        return result

    return result


def detect_datetime_column(
    series: pd.Series,
    missing_tokens: set[str] | None = None,
) -> dict[str, Any]:
    """Auto-detect datetime columns (both native dtype and string-formatted dates)."""
    result: dict[str, Any] = {
        "is_datetime": False,
        "parseable_ratio": 0.0,
    }
    if pd.api.types.is_datetime64_any_dtype(series.dtype):
        result["is_datetime"] = True
        result["parseable_ratio"] = 1.0
        return result

    if not is_text_like_series(series):
        return result

    non_missing = get_non_missing_strings(series, missing_tokens, max_sample=500)
    total = len(non_missing)
    if total < 2:
        return result

    # Avoid falsely parsing plain numbers like "2020" or "42" as epoch timestamps
    if non_missing.map(lambda x: bool(PURE_NUMERIC_REGEX.match(x))).mean() > 0.5:
        return result

    # Quick structural check: dates usually contain '-', '/', ':', or month names
    date_like_chars = non_missing.str.contains(
        r"[-/:]|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec",
        case=False,
        regex=True,
    )
    if date_like_chars.mean() < 0.7:
        return result

    try:
        parsed = pd.to_datetime(non_missing, errors="coerce", format="mixed")
    except Exception:
        return result

    ratio = float(parsed.notna().mean())
    if ratio >= 0.80:
        result["is_datetime"] = True
        result["parseable_ratio"] = ratio
    return result


def _name_suggests_id(col_name: str) -> bool:
    tokens = re.split(r"[^a-zA-Z0-9]+", col_name.lower())
    return any(t in GENERIC_ID_NAME_TOKENS for t in tokens if t)


def detect_id_column(
    col_name: str,
    series: pd.Series,
    n_rows: int,
    missing_tokens: set[str] | None = None,
) -> dict[str, Any]:
    """Heuristically identify ID/key columns without hardcoding dataset-specific names."""
    result: dict[str, Any] = {
        "is_id": False,
        "uniqueness_ratio": 0.0,
        "duplicate_count": 0,
        "suffix_duplicate_count": 0,
    }
    if n_rows < 3:
        return result

    # Float columns with decimals are almost never IDs
    if pd.api.types.is_float_dtype(series.dtype):
        non_na = series.dropna()
        if len(non_na) > 0 and not np.all(np.isclose(non_na % 1, 0)):
            return result

    non_missing = get_non_missing_strings(series, missing_tokens)
    total = len(non_missing)
    if total == 0:
        return result

    n_unique = int(non_missing.nunique())
    uniq_ratio = n_unique / total
    dup_count = total - n_unique

    stripped = non_missing.map(lambda s: ID_SUFFIX_REGEX.sub("", s))
    has_suffix = (stripped != non_missing).any()
    suffix_dups = int((total - stripped.nunique()) - dup_count) if has_suffix else 0

    result["uniqueness_ratio"] = uniq_ratio
    result["duplicate_count"] = dup_count
    result["suffix_duplicate_count"] = max(suffix_dups, 0)

    name_hint = _name_suggests_id(col_name)
    is_int_dtype = pd.api.types.is_integer_dtype(series.dtype)
    is_text = is_text_like_series(series)

    # Strong ID signals:
    # 1) Name suggests ID and high uniqueness (>= 0.70 allows duplicate IDs in dirty data)
    if name_hint and uniq_ratio >= 0.70 and n_unique >= max(3, int(0.5 * n_rows)):
        result["is_id"] = True
    # 2) Contains explicit suffix duplicate markers like _DUP
    elif has_suffix and uniq_ratio >= 0.50:
        result["is_id"] = True
    # 3) Integer sequential/unique key (avoid small count columns)
    elif is_int_dtype and uniq_ratio == 1.0 and n_rows >= 10:
        vals = pd.to_numeric(series.dropna(), errors="coerce").sort_values()
        if len(vals) >= 10 and (vals.diff().dropna() == 1).mean() >= 0.90:
            result["is_id"] = True
    # 4) Unique high-cardinality alphanumeric strings (e.g., UUIDs, codes without spaces)
    elif is_text and uniq_ratio >= 0.95 and n_rows >= 10:
        no_spaces_ratio = float((~non_missing.str.contains(r"\s", regex=True)).mean())
        has_digits_ratio = float(non_missing.str.contains(r"\d", regex=True).mean())
        if no_spaces_ratio >= 0.90 and has_digits_ratio >= 0.50:
            result["is_id"] = True

    return result


def detect_column_type(
    col_name: str,
    series: pd.Series,
    n_rows: int,
    missing_tokens: set[str] | None = None,
) -> dict[str, Any]:
    """Detect semantic type and rich metadata for a single column."""
    tokens = normalize_missing_token_set() if missing_tokens is None else missing_tokens
    missing_count = int(series.isna().sum())
    if is_text_like_series(series):
        valid_str = series.dropna().astype(str).str.strip()
        extra_empty = int(((valid_str == "") | valid_str.str.lower().isin(tokens)).sum())
    else:
        extra_empty = 0

    unique_count = int(series.nunique(dropna=True))

    # Native dtype fast paths
    if pd.api.types.is_bool_dtype(series.dtype):
        return {
            "column": col_name,
            "raw_dtype": str(series.dtype),
            "semantic_type": "Categorical",
            "detail": "Boolean flag",
            "missing_count": missing_count,
            "placeholder_or_empty_count": extra_empty,
            "unique_count": unique_count,
            "info": {"is_boolean": True},
        }

    if pd.api.types.is_datetime64_any_dtype(series.dtype):
        return {
            "column": col_name,
            "raw_dtype": str(series.dtype),
            "semantic_type": "Datetime",
            "detail": "Native datetime",
            "missing_count": missing_count,
            "placeholder_or_empty_count": extra_empty,
            "unique_count": unique_count,
            "info": {"is_datetime": True, "parseable_ratio": 1.0},
        }

    if pd.api.types.is_numeric_dtype(series.dtype):
        id_info = detect_id_column(col_name, series, n_rows, tokens)
        if id_info["is_id"]:
            return {
                "column": col_name,
                "raw_dtype": str(series.dtype),
                "semantic_type": "ID/Unique",
                "detail": f"{id_info['uniqueness_ratio'] * 100:.0f}% unique",
                "missing_count": missing_count,
                "placeholder_or_empty_count": extra_empty,
                "unique_count": unique_count,
                "info": id_info,
            }
        return {
            "column": col_name,
            "raw_dtype": str(series.dtype),
            "semantic_type": "Numeric",
            "detail": "Continuous / numeric",
            "missing_count": missing_count,
            "placeholder_or_empty_count": extra_empty,
            "unique_count": unique_count,
            "info": {},
        }

    # Text / object / categorical inspection order matters!
    delim_info = detect_delimited_column(series, tokens)
    if delim_info["is_delimited"]:
        return {
            "column": col_name,
            "raw_dtype": str(series.dtype),
            "semantic_type": "Multi-Select Delimited",
            "detail": f"Delimiter '{delim_info['delimiter']}' ({delim_info['unique_items']} items)",
            "missing_count": missing_count,
            "placeholder_or_empty_count": extra_empty,
            "unique_count": unique_count,
            "info": delim_info,
        }

    num_text_info = detect_numeric_as_text(series, tokens)
    if num_text_info["is_numeric_as_text"]:
        # Recognize ID columns even when dirty values / _DUP suffixes exist!
        id_info = detect_id_column(col_name, series, n_rows, tokens)
        if id_info["is_id"] and (
            id_info["suffix_duplicate_count"] > 0
            or (_name_suggests_id(col_name) and id_info["uniqueness_ratio"] >= 0.70)
        ):
            detail = f"{id_info['uniqueness_ratio'] * 100:.0f}% unique"
            if id_info["suffix_duplicate_count"] > 0:
                detail += f" ({id_info['suffix_duplicate_count']} suffix dup)"
            if num_text_info["invalid_count"] > 0:
                detail += f" · {num_text_info['invalid_count']} non-numeric"
            return {
                "column": col_name,
                "raw_dtype": str(series.dtype),
                "semantic_type": "ID/Unique",
                "detail": detail,
                "missing_count": missing_count,
                "placeholder_or_empty_count": extra_empty,
                "unique_count": unique_count,
                "info": {**id_info, "numeric_as_text": num_text_info},
            }
        issues_parts = []
        if num_text_info["invalid_count"] > 0:
            issues_parts.append(f"{num_text_info['invalid_count']} invalid")
        if num_text_info.get("marker_count", 0) > 0:
            issues_parts.append(f"{num_text_info['marker_count']} marker")
        if num_text_info.get("whitespace_count", 0) > 0:
            issues_parts.append(f"{num_text_info['whitespace_count']} ws")
        extra_note = f" ({', '.join(issues_parts)})" if issues_parts else ""
        return {
            "column": col_name,
            "raw_dtype": str(series.dtype),
            "semantic_type": "Numeric-stored-as-Text",
            "detail": f"{num_text_info['parseable_ratio'] * 100:.0f}% parseable{extra_note}",
            "missing_count": missing_count,
            "placeholder_or_empty_count": extra_empty,
            "unique_count": unique_count,
            "info": num_text_info,
        }

    dt_info = detect_datetime_column(series, tokens)
    if dt_info["is_datetime"]:
        return {
            "column": col_name,
            "raw_dtype": str(series.dtype),
            "semantic_type": "Datetime",
            "detail": f"{dt_info['parseable_ratio'] * 100:.0f}% parseable dates",
            "missing_count": missing_count,
            "placeholder_or_empty_count": extra_empty,
            "unique_count": unique_count,
            "info": dt_info,
        }

    id_info = detect_id_column(col_name, series, n_rows, tokens)
    if id_info["is_id"]:
        detail = f"{id_info['uniqueness_ratio'] * 100:.0f}% unique"
        if id_info["suffix_duplicate_count"] > 0:
            detail += f" ({id_info['suffix_duplicate_count']} suffix dup)"
        return {
            "column": col_name,
            "raw_dtype": str(series.dtype),
            "semantic_type": "ID/Unique",
            "detail": detail,
            "missing_count": missing_count,
            "placeholder_or_empty_count": extra_empty,
            "unique_count": unique_count,
            "info": id_info,
        }

    return {
        "column": col_name,
        "raw_dtype": str(series.dtype),
        "semantic_type": "Categorical",
        "detail": f"{unique_count} unique values",
        "missing_count": missing_count,
        "placeholder_or_empty_count": extra_empty,
        "unique_count": unique_count,
        "info": {},
    }


def analyze_schema(
    df: pd.DataFrame,
    missing_tokens: list[str] | tuple[str, ...] | set[str] | None = None,
) -> dict[str, Any]:
    """Analyze all columns of a DataFrame and return semantic profiles & grouped lists."""
    tokens = normalize_missing_token_set(missing_tokens)
    n_rows = len(df)
    profiles: list[dict[str, Any]] = []
    overview_rows: list[dict[str, Any]] = []

    numeric_cols: list[str] = []
    categorical_cols: list[str] = []
    numeric_as_text_cols: list[str] = []
    datetime_cols: list[str] = []
    multiselect_cols: list[str] = []
    id_cols: list[str] = []

    for col in df.columns:
        profile = detect_column_type(col, df[col], n_rows, tokens)
        profiles.append(profile)
        sem = profile["semantic_type"]

        if sem == "Numeric":
            numeric_cols.append(col)
        elif sem == "Numeric-stored-as-Text":
            numeric_as_text_cols.append(col)
            categorical_cols.append(col)
        elif sem == "Multi-Select Delimited":
            multiselect_cols.append(col)
            categorical_cols.append(col)
        elif sem == "Datetime":
            datetime_cols.append(col)
        elif sem == "ID/Unique":
            id_cols.append(col)
            if pd.api.types.is_numeric_dtype(df[col].dtype):
                numeric_cols.append(col)
            else:
                categorical_cols.append(col)
        else:
            categorical_cols.append(col)

        miss_cnt = profile["missing_count"]
        miss_pct = (miss_cnt / n_rows * 100.0) if n_rows > 0 else 0.0
        overview_rows.append(
            {
                "Column Name": col,
                "Raw Dtype": profile["raw_dtype"],
                "Semantic Type": sem,
                "Missing Count": miss_cnt,
                "Missing %": round(miss_pct, 2),
                "Unique Count": profile["unique_count"],
                "Notes": profile["detail"],
            }
        )

    return {
        "profiles": profiles,
        "profile_map": {p["column"]: p for p in profiles},
        "overview_df": pd.DataFrame(overview_rows),
        "numeric_cols": numeric_cols,
        "categorical_cols": categorical_cols,
        "numeric_as_text_cols": numeric_as_text_cols,
        "datetime_cols": datetime_cols,
        "multiselect_cols": multiselect_cols,
        "id_cols": id_cols,
    }


def get_numeric_and_categorical_columns(df: pd.DataFrame) -> tuple[list[str], list[str]]:
    """Return strict dtype-based lists of numeric and categorical/text columns."""
    numeric = [
        col
        for col in df.columns
        if pd.api.types.is_numeric_dtype(df[col].dtype) and not pd.api.types.is_bool_dtype(df[col].dtype)
    ]
    categorical = [
        col
        for col in df.columns
        if col not in numeric and not pd.api.types.is_datetime64_any_dtype(df[col].dtype)
    ]
    return numeric, categorical
