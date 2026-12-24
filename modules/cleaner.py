"""Interactive, stateful data cleaning operations and audit logging."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from modules.type_detector import is_text_like_series, strip_numeric_decorations


def _build_log_entry(
    action: str,
    columns: list[str],
    details: str,
    before_shape: tuple[int, int],
    after_shape: tuple[int, int],
    metric_note: str = "",
) -> dict[str, Any]:
    rows_b, cols_b = before_shape
    rows_a, cols_a = after_shape
    return {
        "timestamp": datetime.now().strftime("%H:%M:%S"),
        "action": action,
        "columns": ", ".join(columns) if columns else "All",
        "details": details,
        "rows_before": rows_b,
        "rows_after": rows_a,
        "rows_delta": rows_a - rows_b,
        "cols_before": cols_b,
        "cols_after": cols_a,
        "cols_delta": cols_a - cols_b,
        "metric_note": metric_note,
    }


def standardize_missing_markers(
    df: pd.DataFrame,
    columns: list[str],
    tokens: list[str],
    convert_empty_strings: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Convert configured placeholder strings and whitespace-only cells to NaN."""
    out = df.copy()
    before_shape = out.shape
    token_set = {str(t).strip().lower() for t in tokens if str(t).strip() != ""}
    replaced_total = 0
    touched_cols: list[str] = []

    for col in columns:
        if col not in out.columns or not is_text_like_series(out[col]):
            continue
        s = out[col]
        valid = s.notna()
        stripped = s.where(valid, "").astype(str).str.strip()
        match_mask = valid & (
            stripped.str.lower().isin(token_set)
            | ((stripped == "") if convert_empty_strings else False)
        )
        cnt = int(match_mask.sum())
        if cnt > 0:
            # Convert Categorical safely by dropping unused or casting to object if needed
            if isinstance(out[col].dtype, pd.CategoricalDtype):
                out[col] = out[col].astype("object")
            out.loc[match_mask, col] = np.nan
            replaced_total += cnt
            touched_cols.append(col)

    entry = _build_log_entry(
        action="Standardize Missing Markers",
        columns=touched_cols or columns,
        details=f"Converted {replaced_total:,} placeholder/empty cells to NaN across {len(touched_cols)} column(s).",
        before_shape=before_shape,
        after_shape=out.shape,
        metric_note=f"{replaced_total:,} cells -> NaN",
    )
    return out, entry


def normalize_text_columns(
    df: pd.DataFrame,
    columns: list[str],
    trim_whitespace: bool = True,
    case_mode: str = "canonical",
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Trim whitespace and standardize casing using Canonical Mode or fixed case."""
    out = df.copy()
    before_shape = out.shape
    changed_cells = 0
    touched_cols: list[str] = []

    for col in columns:
        if col not in out.columns or not is_text_like_series(out[col]):
            continue
        original = out[col]
        valid_mask = original.notna()
        if not valid_mask.any():
            continue

        work = original.loc[valid_mask].astype(str)
        updated = work.copy()
        if trim_whitespace:
            updated = updated.str.strip().str.replace(r"\s+", " ", regex=True)

        if case_mode == "lower":
            updated = updated.str.lower()
        elif case_mode == "upper":
            updated = updated.str.upper()
        elif case_mode == "title":
            updated = updated.str.title()
        elif case_mode == "canonical":
            # Build most-frequent spelling per lowercase key
            counts = Counter(updated.tolist())
            best_map: dict[str, tuple[str, int]] = {}
            for val, cnt in counts.items():
                key = val.lower()
                if key not in best_map or cnt > best_map[key][1]:
                    best_map[key] = (val, cnt)
            canon_lookup = {k: v[0] for k, v in best_map.items()}
            updated = updated.map(lambda v: canon_lookup.get(v.lower(), v))

        diff_cnt = int((updated != work).sum())
        if diff_cnt > 0:
            if isinstance(out[col].dtype, pd.CategoricalDtype):
                out[col] = out[col].astype("object")
            out.loc[valid_mask, col] = updated
            changed_cells += diff_cnt
            touched_cols.append(col)

    entry = _build_log_entry(
        action="Text Normalization",
        columns=touched_cols or columns,
        details=f"Trim={'on' if trim_whitespace else 'off'}, case='{case_mode}'. Modified {changed_cells:,} cell(s).",
        before_shape=before_shape,
        after_shape=out.shape,
        metric_note=f"{changed_cells:,} cells normalized",
    )
    return out, entry


def preview_type_conversion(
    df: pd.DataFrame,
    column: str,
    target_type: str,
    strip_decorations: bool = True,
) -> dict[str, Any]:
    """Preview how many values would become NaN/NaT before applying a type conversion."""
    s = df[column]
    existing_na = int(s.isna().sum())
    non_na = s.dropna()

    if target_type == "numeric":
        text_vals = non_na.astype(str).str.strip()
        if strip_decorations:
            cleaned = text_vals.map(strip_numeric_decorations)
        else:
            cleaned = text_vals
        converted = pd.to_numeric(cleaned, errors="coerce")
        new_na_mask = converted.isna()
        sample_invalid = non_na[new_na_mask].astype(str).drop_duplicates().head(6).tolist()
        return {
            "existing_na": existing_na,
            "new_na_count": int(new_na_mask.sum()),
            "valid_after": int(converted.notna().sum()),
            "sample_invalid": sample_invalid,
        }

    if target_type == "datetime":
        converted = pd.to_datetime(non_na, errors="coerce", format="mixed")
        new_na_mask = converted.isna()
        sample_invalid = non_na[new_na_mask].astype(str).drop_duplicates().head(6).tolist()
        return {
            "existing_na": existing_na,
            "new_na_count": int(new_na_mask.sum()),
            "valid_after": int(converted.notna().sum()),
            "sample_invalid": sample_invalid,
        }

    return {
        "existing_na": existing_na,
        "new_na_count": 0,
        "valid_after": int(len(non_na)),
        "sample_invalid": [],
    }


def convert_column_types(
    df: pd.DataFrame,
    columns: list[str],
    target_type: str,
    strip_decorations: bool = True,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Safely convert selected columns to numeric, datetime, categorical, or string."""
    out = df.copy()
    before_shape = out.shape
    total_new_na = 0
    converted_cols: list[str] = []

    for col in columns:
        if col not in out.columns:
            continue
        before_na = int(out[col].isna().sum())
        if target_type == "numeric":
            if pd.api.types.is_numeric_dtype(out[col].dtype) and not pd.api.types.is_bool_dtype(out[col].dtype):
                converted_cols.append(col)
                continue
            s = out[col]
            if strip_decorations:
                cleaned = s.map(lambda v: np.nan if pd.isna(v) else strip_numeric_decorations(str(v)))
            else:
                cleaned = s.map(lambda v: np.nan if pd.isna(v) else str(v).strip())
            out[col] = pd.to_numeric(cleaned, errors="coerce")
        elif target_type == "datetime":
            out[col] = pd.to_datetime(out[col], errors="coerce", format="mixed")
        elif target_type == "categorical":
            out[col] = out[col].astype("category")
        elif target_type == "string":
            # Keep NaNs intact instead of converting them to the literal string "nan"
            out[col] = out[col].map(lambda v: np.nan if pd.isna(v) else str(v))
        after_na = int(out[col].isna().sum())
        total_new_na += max(after_na - before_na, 0)
        converted_cols.append(col)

    entry = _build_log_entry(
        action="Data Type Conversion",
        columns=converted_cols,
        details=f"Converted {len(converted_cols)} column(s) to '{target_type}' ({total_new_na:,} new NaN/NaT).",
        before_shape=before_shape,
        after_shape=out.shape,
        metric_note=f"-> {target_type} ({total_new_na:,} coerced)",
    )
    return out, entry


def subset_missingness_warning(df: pd.DataFrame, subset_cols: list[str], threshold_pct: float = 15.0) -> list[str]:
    """Return warning messages for subset columns with high missingness."""
    warnings: list[str] = []
    n_rows = max(len(df), 1)
    for col in subset_cols:
        if col in df.columns:
            pct = df[col].isna().sum() / n_rows * 100.0
            if pct >= threshold_pct:
                warnings.append(f"'{col}' has {pct:.1f}% missing values")
    return warnings


def _get_duplicate_mask(
    df: pd.DataFrame,
    mode: str,
    id_col: str | None = None,
    strip_suffix: bool = False,
    suffix_regex: str = r"(_DUP|-DUP|_DUPLICATE|-DUPLICATE|_COPY|-COPY)$",
    subset_cols: list[str] | None = None,
    keep: str = "first",
) -> tuple[pd.Series, str]:
    """Return boolean mask of rows marked as duplicates and a descriptive label."""
    if mode == "exact":
        return df.duplicated(keep=keep), "exact full-row duplicates"

    if mode == "id_column":
        if not id_col or id_col not in df.columns:
            raise ValueError("Please select a valid ID/key column.")
        keys = df[id_col].copy()
        valid_mask = keys.notna()
        norm = keys.where(valid_mask, np.nan)
        if strip_suffix:
            pattern = re.compile(suffix_regex, re.IGNORECASE)
            norm = norm.map(lambda v: np.nan if pd.isna(v) else pattern.sub("", str(v).strip()))
        else:
            norm = norm.map(lambda v: np.nan if pd.isna(v) else str(v).strip())
        # Never treat NaN keys as duplicates of one another
        dup_mask = pd.Series(False, index=df.index)
        non_na_idx = norm.dropna().index
        dup_mask.loc[non_na_idx] = norm.loc[non_na_idx].duplicated(keep=keep)
        label = f"ID duplicates on '{id_col}'" + (" (suffix stripped)" if strip_suffix else "")
        return dup_mask, label

    if mode == "subset":
        cols = [c for c in (subset_cols or []) if c in df.columns]
        if not cols:
            raise ValueError("Please select at least one column for subset duplicate detection.")
        return df.duplicated(subset=cols, keep=keep), f"subset duplicates on ({', '.join(cols)})"

    raise ValueError(f"Unsupported duplicate detection mode: {mode}")


def detect_duplicates_preview(
    df: pd.DataFrame,
    mode: str,
    id_col: str | None = None,
    strip_suffix: bool = False,
    suffix_regex: str = r"(_DUP|-DUP|_DUPLICATE|-DUPLICATE|_COPY|-COPY)$",
    subset_cols: list[str] | None = None,
    keep: str = "first",
) -> dict[str, Any]:
    """Preview duplicate rows before removal."""
    mask, label = _get_duplicate_mask(df, mode, id_col, strip_suffix, suffix_regex, subset_cols, keep)
    sample_df = df[mask].head(10)
    return {
        "duplicate_count": int(mask.sum()),
        "label": label,
        "sample_df": sample_df,
    }


def remove_duplicates(
    df: pd.DataFrame,
    mode: str,
    id_col: str | None = None,
    strip_suffix: bool = False,
    suffix_regex: str = r"(_DUP|-DUP|_DUPLICATE|-DUPLICATE|_COPY|-COPY)$",
    subset_cols: list[str] | None = None,
    keep: str = "first",
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Remove duplicate rows according to the chosen mode."""
    before_shape = df.shape
    mask, label = _get_duplicate_mask(df, mode, id_col, strip_suffix, suffix_regex, subset_cols, keep)
    removed = int(mask.sum())
    out = df.loc[~mask].reset_index(drop=True)
    cols_used = [id_col] if (mode == "id_column" and id_col) else (subset_cols or [])

    entry = _build_log_entry(
        action="Duplicate Removal",
        columns=cols_used,
        details=f"Removed {removed:,} row(s) using {label} (keep='{keep}').",
        before_shape=before_shape,
        after_shape=out.shape,
        metric_note=f"-{removed:,} rows",
    )
    return out, entry


def handle_missing_values(
    df: pd.DataFrame,
    strategy: str,
    columns: list[str] | None = None,
    threshold_pct: float = 50.0,
    custom_value: Any = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Apply missing value dropping or imputation strategies."""
    out = df.copy()
    before_shape = out.shape
    cols = [c for c in (columns or list(out.columns)) if c in out.columns]
    if not cols and strategy not in {"drop_rows_threshold", "drop_cols_threshold"}:
        raise ValueError("Please select at least one target column.")

    note = ""
    details = ""

    if strategy == "drop_rows_any":
        out = out.dropna(subset=cols).reset_index(drop=True)
        removed = before_shape[0] - out.shape[0]
        details = f"Dropped {removed:,} row(s) with NaN in {len(cols)} selected column(s)."
        note = f"-{removed:,} rows"

    elif strategy == "drop_rows_threshold":
        target = out[cols] if cols else out
        miss_pct = target.isna().sum(axis=1) / max(target.shape[1], 1) * 100.0
        keep_mask = miss_pct <= threshold_pct
        out = out.loc[keep_mask].reset_index(drop=True)
        removed = before_shape[0] - out.shape[0]
        details = f"Dropped {removed:,} row(s) exceeding {threshold_pct:.0f}% missingness."
        note = f"-{removed:,} rows"

    elif strategy == "drop_cols_threshold":
        miss_pct = out[cols].isna().sum() / max(len(out), 1) * 100.0
        cols_to_drop = miss_pct[miss_pct > threshold_pct].index.tolist()
        out = out.drop(columns=cols_to_drop)
        details = f"Dropped {len(cols_to_drop)} column(s) exceeding {threshold_pct:.0f}% missingness."
        note = f"-{len(cols_to_drop)} cols"
        cols = cols_to_drop or cols

    else:
        filled_total = 0
        for col in cols:
            na_count = int(out[col].isna().sum())
            if na_count == 0:
                continue
            if strategy == "impute_mean":
                if not pd.api.types.is_numeric_dtype(out[col].dtype):
                    continue
                fill_val = out[col].mean()
                if pd.isna(fill_val):
                    continue
                out[col] = out[col].fillna(fill_val)
            elif strategy == "impute_median":
                if not pd.api.types.is_numeric_dtype(out[col].dtype):
                    continue
                fill_val = out[col].median()
                if pd.isna(fill_val):
                    continue
                out[col] = out[col].fillna(fill_val)
            elif strategy == "impute_mode":
                modes = out[col].mode(dropna=True)
                if len(modes) == 0:
                    continue
                out[col] = out[col].fillna(modes.iloc[0])
            elif strategy == "impute_missing_label":
                if isinstance(out[col].dtype, pd.CategoricalDtype):
                    if "Missing" not in out[col].cat.categories:
                        out[col] = out[col].cat.add_categories(["Missing"])
                out[col] = out[col].fillna("Missing")
            elif strategy == "impute_custom":
                fill_val = custom_value
                if pd.api.types.is_numeric_dtype(out[col].dtype):
                    try:
                        fill_val = float(custom_value)
                    except (TypeError, ValueError):
                        raise ValueError(f"Custom value '{custom_value}' is not valid for numeric column '{col}'.")
                elif isinstance(out[col].dtype, pd.CategoricalDtype):
                    if fill_val not in out[col].cat.categories:
                        out[col] = out[col].cat.add_categories([fill_val])
                out[col] = out[col].fillna(fill_val)
            else:
                raise ValueError(f"Unsupported missing-value strategy: {strategy}")
            filled_total += na_count

        details = f"Applied '{strategy}' and filled {filled_total:,} cell(s)."
        note = f"{filled_total:,} cells filled"

    entry = _build_log_entry(
        action="Missing Value Handling",
        columns=cols,
        details=details,
        before_shape=before_shape,
        after_shape=out.shape,
        metric_note=note,
    )
    return out, entry


def compute_iqr_stats(df: pd.DataFrame, column: str, multiplier: float = 1.5) -> dict[str, Any]:
    """Compute IQR bounds, counts, and sample outliers for a numeric column."""
    s = pd.to_numeric(df[column], errors="coerce").dropna()
    if len(s) < 4:
        return {
            "valid": False,
            "reason": "Need at least 4 non-null numeric values.",
        }
    q1 = float(s.quantile(0.25))
    q3 = float(s.quantile(0.75))
    iqr = q3 - q1
    lower = q1 - multiplier * iqr
    upper = q3 + multiplier * iqr
    outliers = s[(s < lower) | (s > upper)]
    return {
        "valid": True,
        "column": column,
        "q1": q1,
        "q3": q3,
        "iqr": iqr,
        "lower": lower,
        "upper": upper,
        "outlier_count": int(len(outliers)),
        "outlier_pct": float(len(outliers) / len(s) * 100.0),
        "sample_outliers": outliers.head(8).tolist(),
    }


def handle_outliers_iqr(
    df: pd.DataFrame,
    columns: list[str],
    action: str = "flag",
    multiplier: float = 1.5,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Flag, remove, or cap/winsorize IQR outliers on selected numeric columns."""
    out = df.copy()
    before_shape = out.shape
    if not columns:
        raise ValueError("Please select at least one numeric column.")

    affected_total = 0
    remove_mask = pd.Series(False, index=out.index)

    for col in columns:
        if col not in out.columns:
            continue
        stats = compute_iqr_stats(out, col, multiplier)
        if not stats["valid"]:
            continue
        num_s = pd.to_numeric(out[col], errors="coerce")
        is_out = (num_s < stats["lower"]) | (num_s > stats["upper"])
        cnt = int(is_out.sum())
        affected_total += cnt

        if action == "flag":
            out[f"{col}_outlier_flag"] = is_out.fillna(False)
        elif action == "cap":
            if cnt > 0:
                out[col] = num_s.clip(lower=stats["lower"], upper=stats["upper"])
        elif action == "remove":
            remove_mask = remove_mask | is_out.fillna(False)
        else:
            raise ValueError(f"Unsupported outlier action: {action}")

    if action == "remove":
        rows_removed = int(remove_mask.sum())
        out = out.loc[~remove_mask].reset_index(drop=True)
        details = f"Removed {rows_removed:,} row(s) outside {multiplier:g}× IQR bounds."
        note = f"-{rows_removed:,} rows"
    elif action == "cap":
        details = f"Winsorized/capped {affected_total:,} value(s) to {multiplier:g}× IQR bounds."
        note = f"{affected_total:,} capped"
    else:
        details = f"Added outlier flag column(s) for {len(columns)} feature(s) ({affected_total:,} flagged cells)."
        note = f"+{len(columns)} flag col(s)"

    entry = _build_log_entry(
        action=f"Outlier Handling ({action.title()})",
        columns=columns,
        details=details,
        before_shape=before_shape,
        after_shape=out.shape,
        metric_note=note,
    )
    return out, entry


def apply_valid_range_filter(
    df: pd.DataFrame,
    column: str,
    min_val: float | None = None,
    max_val: float | None = None,
    action: str = "remove",
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Filter, cap, or nullify numeric values outside user-specified [min_val, max_val]."""
    out = df.copy()
    before_shape = out.shape
    if column not in out.columns:
        raise ValueError(f"Column '{column}' not found.")
    if min_val is None and max_val is None:
        raise ValueError("Please specify at least a minimum or maximum valid bound.")

    num_s = pd.to_numeric(out[column], errors="coerce")
    bad = pd.Series(False, index=out.index)
    if min_val is not None:
        bad = bad | (num_s < min_val)
    if max_val is not None:
        bad = bad | (num_s > max_val)
    bad = bad.fillna(False)
    affected = int(bad.sum())

    if action == "remove":
        out = out.loc[~bad].reset_index(drop=True)
        note = f"-{affected:,} rows"
    elif action == "cap":
        out[column] = num_s.clip(lower=min_val, upper=max_val)
        note = f"{affected:,} capped"
    elif action == "set_nan":
        out.loc[bad, column] = np.nan
        note = f"{affected:,} -> NaN"
    else:
        raise ValueError(f"Unsupported range action: {action}")

    bounds_str = f"[{min_val if min_val is not None else '-inf'}, {max_val if max_val is not None else '+inf'}]"
    entry = _build_log_entry(
        action="Valid Range Filter",
        columns=[column],
        details=f"Applied valid range {bounds_str} with action='{action}' ({affected:,} affected).",
        before_shape=before_shape,
        after_shape=out.shape,
        metric_note=note,
    )
    return out, entry


def apply_valid_range_filter_multi(
    df: pd.DataFrame,
    columns: list[str],
    min_val: float | None = None,
    max_val: float | None = None,
    action: str = "remove",
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Filter, cap, or nullify numeric values outside [min_val, max_val] across one or more columns."""
    if not columns:
        raise ValueError("Please select at least one numeric column.")
    if min_val is None and max_val is None:
        raise ValueError("Please specify at least a minimum or maximum valid bound.")

    out = df.copy()
    before_shape = out.shape
    affected_total = 0
    remove_mask = pd.Series(False, index=out.index)
    applied_cols: list[str] = []

    for col in columns:
        if col not in out.columns:
            continue
        applied_cols.append(col)
        num_s = pd.to_numeric(out[col], errors="coerce")
        bad = pd.Series(False, index=out.index)
        if min_val is not None:
            bad = bad | (num_s < min_val)
        if max_val is not None:
            bad = bad | (num_s > max_val)
        bad = bad.fillna(False)
        cnt = int(bad.sum())
        affected_total += cnt

        if action == "remove":
            remove_mask = remove_mask | bad
        elif action == "cap":
            if cnt > 0:
                out[col] = num_s.clip(lower=min_val, upper=max_val)
        elif action == "set_nan":
            if cnt > 0:
                out.loc[bad, col] = np.nan
        else:
            raise ValueError(f"Unsupported range action: {action}")

    if not applied_cols:
        raise ValueError("None of the selected columns were found in the dataset.")

    if action == "remove":
        rows_removed = int(remove_mask.sum())
        out = out.loc[~remove_mask].reset_index(drop=True)
        note = f"-{rows_removed:,} rows"
        detail_count = f"{rows_removed:,} row(s) removed"
    elif action == "cap":
        note = f"{affected_total:,} capped"
        detail_count = f"{affected_total:,} cell(s) capped"
    else:
        note = f"{affected_total:,} -> NaN"
        detail_count = f"{affected_total:,} cell(s) set to NaN"

    bounds_str = f"[{min_val if min_val is not None else '-inf'}, {max_val if max_val is not None else '+inf'}]"
    entry = _build_log_entry(
        action="Valid Range Filter",
        columns=applied_cols,
        details=f"Applied valid range {bounds_str} across {len(applied_cols)} column(s) with action='{action}' ({detail_count}).",
        before_shape=before_shape,
        after_shape=out.shape,
        metric_note=note,
    )
    return out, entry


def handle_negative_values(
    df: pd.DataFrame,
    columns: list[str],
    action: str = "set_nan",
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Handle negative values (< 0) in selected numeric columns."""
    if not columns:
        raise ValueError("Please select at least one numeric column.")

    out = df.copy()
    before_shape = out.shape
    affected_total = 0
    remove_mask = pd.Series(False, index=out.index)
    applied_cols: list[str] = []

    for col in columns:
        if col not in out.columns:
            continue
        applied_cols.append(col)
        num_s = pd.to_numeric(out[col], errors="coerce")
        neg = (num_s < 0).fillna(False)
        cnt = int(neg.sum())
        affected_total += cnt

        if action == "remove":
            remove_mask = remove_mask | neg
        elif action == "set_nan":
            if cnt > 0:
                out.loc[neg, col] = np.nan
        elif action == "zero":
            if cnt > 0:
                out.loc[neg, col] = 0
        elif action == "abs":
            if cnt > 0:
                out.loc[neg, col] = num_s.loc[neg].abs()
        else:
            raise ValueError(f"Unsupported negative-value action: {action}")

    if not applied_cols:
        raise ValueError("None of the selected columns were found in the dataset.")

    if action == "remove":
        rows_removed = int(remove_mask.sum())
        out = out.loc[~remove_mask].reset_index(drop=True)
        note = f"-{rows_removed:,} rows"
        details = f"Removed {rows_removed:,} row(s) containing negative values in {len(applied_cols)} column(s)."
    elif action == "set_nan":
        note = f"{affected_total:,} -> NaN"
        details = f"Replaced {affected_total:,} negative value(s) with NaN across {len(applied_cols)} column(s)."
    elif action == "zero":
        note = f"{affected_total:,} -> 0"
        details = f"Replaced {affected_total:,} negative value(s) with 0 across {len(applied_cols)} column(s)."
    else:
        note = f"{affected_total:,} -> abs"
        details = f"Converted {affected_total:,} negative value(s) to absolute values across {len(applied_cols)} column(s)."

    entry = _build_log_entry(
        action=f"Negative Value Handling ({action})",
        columns=applied_cols,
        details=details,
        before_shape=before_shape,
        after_shape=out.shape,
        metric_note=note,
    )
    return out, entry
