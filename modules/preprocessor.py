"""Configurable ML preprocessing pipeline (imputation, exclusion, encoding, scaling)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.preprocessing import LabelEncoder, MinMaxScaler, OneHotEncoder, StandardScaler

from modules.type_detector import get_numeric_and_categorical_columns


def suggest_exclusions(schema_info: dict[str, Any]) -> list[str]:
    """Auto-suggest ID columns and raw multi-select delimited columns for exclusion."""
    suggested: list[str] = []
    for col in schema_info.get("id_cols", []) + schema_info.get("multiselect_cols", []):
        if col not in suggested:
            suggested.append(col)
    return suggested


def check_high_cardinality(
    df: pd.DataFrame,
    columns: list[str],
    threshold: int = 30,
) -> list[dict[str, Any]]:
    """Flag categorical columns selected for One-Hot Encoding that exceed cardinality threshold."""
    warnings: list[dict[str, Any]] = []
    for col in columns:
        if col in df.columns:
            uniq = int(df[col].nunique(dropna=True))
            if uniq > threshold:
                warnings.append({"column": col, "unique_count": uniq})
    return warnings


def run_preprocessing_pipeline(
    df: pd.DataFrame,
    exclude_cols: list[str] | None = None,
    missing_strategy: str = "impute",
    numeric_impute: str = "median",
    cat_impute: str = "mode",
    label_encode_cols: list[str] | None = None,
    onehot_encode_cols: list[str] | None = None,
    drop_first: bool = False,
    standard_scale_cols: list[str] | None = None,
    minmax_scale_cols: list[str] | None = None,
) -> dict[str, Any]:
    """Run a non-destructive ML preprocessing pipeline on a copy of cleaned_df."""
    work = df.copy()
    shape_before = work.shape

    excl = [c for c in (exclude_cols or []) if c in work.columns]
    if excl:
        work = work.drop(columns=excl)

    num_cols_initial, cat_cols_initial = get_numeric_and_categorical_columns(work)
    numeric_summary_before = (
        work[num_cols_initial].describe().round(4).T[["count", "mean", "std", "min", "max"]]
        if num_cols_initial
        else pd.DataFrame()
    )

    # 1. Missing Data Handling
    missing_actions: list[str] = []
    total_missing_before = int(work.isna().sum().sum())
    if total_missing_before > 0:
        if missing_strategy == "drop_rows":
            rows_b = len(work)
            work = work.dropna().reset_index(drop=True)
            missing_actions.append(f"Dropped {rows_b - len(work):,} row(s) containing NaN.")
        elif missing_strategy == "impute":
            # Numeric imputation
            num_filled = 0
            for col in num_cols_initial:
                na_cnt = int(work[col].isna().sum())
                if na_cnt == 0:
                    continue
                if numeric_impute == "mean":
                    fill_val = work[col].mean()
                elif numeric_impute == "mode":
                    modes = work[col].mode(dropna=True)
                    fill_val = modes.iloc[0] if len(modes) > 0 else 0.0
                else:
                    fill_val = work[col].median()
                if pd.isna(fill_val):
                    fill_val = 0.0
                work[col] = work[col].fillna(fill_val)
                num_filled += na_cnt

            # Categorical imputation
            cat_filled = 0
            for col in cat_cols_initial:
                na_cnt = int(work[col].isna().sum())
                if na_cnt == 0:
                    continue
                if cat_impute == "missing_label":
                    fill_val = "Missing"
                else:
                    modes = work[col].mode(dropna=True)
                    fill_val = modes.iloc[0] if len(modes) > 0 else "Missing"
                if isinstance(work[col].dtype, pd.CategoricalDtype):
                    if fill_val not in work[col].cat.categories:
                        work[col] = work[col].cat.add_categories([fill_val])
                work[col] = work[col].fillna(fill_val)
                cat_filled += na_cnt

            # Datetime columns left as-is if any
            if num_filled:
                missing_actions.append(f"Imputed {num_filled:,} numeric NaN(s) with {numeric_impute}.")
            if cat_filled:
                missing_actions.append(f"Imputed {cat_filled:,} categorical NaN(s) with {cat_impute}.")
        else:
            missing_actions.append("Left missing values unchanged (may limit encoding/scaling).")
    else:
        missing_actions.append("No missing values detected in remaining columns.")

    if work.empty:
        raise ValueError("No rows remain after missing-value handling. Choose imputation instead of dropping rows.")

    # 2. Label Encoding
    label_mappings: dict[str, dict[str, int]] = {}
    le_cols = [c for c in (label_encode_cols or []) if c in work.columns]
    for col in le_cols:
        le = LabelEncoder()
        filled_vals = work[col].fillna("Missing").astype(str)
        work[col] = le.fit_transform(filled_vals)
        label_mappings[col] = {str(cls): int(code) for code, cls in enumerate(le.classes_)}

    # 3. One-Hot Encoding
    ohe_cols = [c for c in (onehot_encode_cols or []) if c in work.columns and c not in le_cols]
    onehot_created: list[str] = []
    if ohe_cols:
        ohe_input = work[ohe_cols].fillna("Missing").astype(str)
        encoder = OneHotEncoder(
            sparse_output=False,
            handle_unknown="ignore",
            drop="first" if drop_first else None,
            dtype=int,
        )
        encoded_arr = encoder.fit_transform(ohe_input)
        encoded_names = list(encoder.get_feature_names_out(ohe_cols))
        encoded_df = pd.DataFrame(encoded_arr, columns=encoded_names, index=work.index)
        work = pd.concat([work.drop(columns=ohe_cols), encoded_df], axis=1)
        onehot_created = encoded_names

    # 4. Scaling (StandardScaler & MinMaxScaler)
    std_cols = [c for c in (standard_scale_cols or []) if c in work.columns]
    mm_cols = [c for c in (minmax_scale_cols or []) if c in work.columns and c not in std_cols]

    scaled_standard: list[str] = []
    scaled_minmax: list[str] = []
    scaling_warnings: list[str] = []

    if std_cols:
        valid_std = []
        for c in std_cols:
            if not pd.api.types.is_numeric_dtype(work[c].dtype):
                continue
            if work[c].isna().any():
                scaling_warnings.append(f"Skipped StandardScaler on '{c}' (contains NaN).")
                continue
            valid_std.append(c)
        if valid_std:
            scaler = StandardScaler()
            work[valid_std] = scaler.fit_transform(work[valid_std].astype(float))
            scaled_standard = valid_std

    if mm_cols:
        valid_mm = []
        for c in mm_cols:
            if not pd.api.types.is_numeric_dtype(work[c].dtype):
                continue
            if work[c].isna().any():
                scaling_warnings.append(f"Skipped MinMaxScaler on '{c}' (contains NaN).")
                continue
            valid_mm.append(c)
        if valid_mm:
            scaler = MinMaxScaler()
            work[valid_mm] = scaler.fit_transform(work[valid_mm].astype(float))
            scaled_minmax = valid_mm

    all_scaled = scaled_standard + scaled_minmax
    numeric_summary_after = (
        work[all_scaled].describe().round(4).T[["count", "mean", "std", "min", "max"]]
        if all_scaled
        else (
            work.select_dtypes(include=[np.number]).describe().round(4).T[["count", "mean", "std", "min", "max"]]
            if not work.select_dtypes(include=[np.number]).empty
            else pd.DataFrame()
        )
    )

    pipeline_summary = {
        "excluded_count": len(excl),
        "label_encoded_count": len(label_mappings),
        "onehot_source_count": len(ohe_cols),
        "onehot_created_count": len(onehot_created),
        "standard_scaled_count": len(scaled_standard),
        "minmax_scaled_count": len(scaled_minmax),
        "missing_remaining": int(work.isna().sum().sum()),
    }

    return {
        "preprocessed_df": work,
        "shape_before": shape_before,
        "shape_after": work.shape,
        "excluded_cols": excl,
        "missing_actions": missing_actions,
        "label_mappings": label_mappings,
        "onehot_created": onehot_created,
        "scaled_standard": scaled_standard,
        "scaled_minmax": scaled_minmax,
        "scaling_warnings": scaling_warnings,
        "numeric_summary_before": numeric_summary_before,
        "numeric_summary_after": numeric_summary_after,
        "pipeline_summary": pipeline_summary,
    }
