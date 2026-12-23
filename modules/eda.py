"""Exploratory Data Analysis: descriptive stats, frequencies, group-by, correlations, and relationships."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from modules.type_detector import get_numeric_and_categorical_columns


def compute_descriptive_stats(
    df: pd.DataFrame,
    numeric_cols: list[str] | None = None,
) -> pd.DataFrame:
    """Compute comprehensive descriptive statistics for all numeric columns."""
    cols = numeric_cols if numeric_cols is not None else get_numeric_and_categorical_columns(df)[0]
    rows: list[dict[str, Any]] = []

    for col in cols:
        if col not in df.columns:
            continue
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        count = int(len(s))
        if count == 0:
            rows.append(
                {
                    "Column": col,
                    "Count": 0,
                    "Mean": np.nan,
                    "Median": np.nan,
                    "Mode": np.nan,
                    "Std Dev": np.nan,
                    "Min": np.nan,
                    "25%": np.nan,
                    "50%": np.nan,
                    "75%": np.nan,
                    "Max": np.nan,
                    "Skewness": np.nan,
                }
            )
            continue

        modes = s.mode()
        mode_val = float(modes.iloc[0]) if len(modes) > 0 else np.nan
        skew_val = float(s.skew()) if count >= 3 and s.nunique() > 1 else np.nan

        rows.append(
            {
                "Column": col,
                "Count": count,
                "Mean": round(float(s.mean()), 4),
                "Median": round(float(s.median()), 4),
                "Mode": round(mode_val, 4) if pd.notna(mode_val) else np.nan,
                "Std Dev": round(float(s.std(ddof=1)), 4) if count >= 2 else 0.0,
                "Min": round(float(s.min()), 4),
                "25%": round(float(s.quantile(0.25)), 4),
                "50%": round(float(s.quantile(0.50)), 4),
                "75%": round(float(s.quantile(0.75)), 4),
                "Max": round(float(s.max()), 4),
                "Skewness": round(skew_val, 4) if pd.notna(skew_val) else np.nan,
            }
        )

    return pd.DataFrame(rows)


def explode_delimited_series(series: pd.Series, delimiter: str = ";") -> pd.Series:
    """Split a delimited multi-select series into stripped individual non-empty items."""
    valid = series.dropna().astype(str)
    if len(valid) == 0:
        return pd.Series([], dtype="object")
    exploded = valid.str.split(delimiter).explode()
    exploded = exploded.astype(str).str.strip()
    return exploded[exploded != ""]


def compute_frequency_distribution(
    df: pd.DataFrame,
    column: str,
    split_delimited: bool = False,
    delimiter: str = ";",
    top_n: int | None = None,
) -> dict[str, Any]:
    """Compute value counts and percentages for a categorical or delimited column."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' not found.")

    non_null_rows = int(df[column].notna().sum())

    if split_delimited:
        items = explode_delimited_series(df[column], delimiter=delimiter)
        vc = items.value_counts()
        total_mentions = int(len(items))
        freq_df = pd.DataFrame(
            {
                "Value": vc.index.astype(str),
                "Count": vc.values.astype(int),
                "% of Mentions": np.round(vc.values / max(total_mentions, 1) * 100.0, 2),
                "% of Non-Null Rows": np.round(vc.values / max(non_null_rows, 1) * 100.0, 2),
            }
        )
        meta = {
            "split_mode": True,
            "total_mentions": total_mentions,
            "non_null_rows": non_null_rows,
            "unique_values": int(len(vc)),
        }
    else:
        s = df[column].dropna().astype(str)
        vc = s.value_counts()
        total_valid = int(len(s))
        freq_df = pd.DataFrame(
            {
                "Value": vc.index.astype(str),
                "Count": vc.values.astype(int),
                "% of Non-Null": np.round(vc.values / max(total_valid, 1) * 100.0, 2),
                "% of All Rows": np.round(vc.values / max(len(df), 1) * 100.0, 2),
            }
        )
        meta = {
            "split_mode": False,
            "total_mentions": total_valid,
            "non_null_rows": non_null_rows,
            "unique_values": int(len(vc)),
        }

    if top_n is not None and top_n > 0 and len(freq_df) > top_n:
        freq_df = freq_df.head(top_n).reset_index(drop=True)

    return {"table": freq_df, "meta": meta}


def compute_groupby_aggregation(
    df: pd.DataFrame,
    group_cols: list[str],
    target_cols: list[str],
    agg_funcs: list[str],
    min_group_size: int = 1,
) -> pd.DataFrame:
    """Build a flexible group-by aggregation table with optional minimum group size filter."""
    if not group_cols:
        raise ValueError("Select at least one grouping column.")
    if not target_cols:
        raise ValueError("Select at least one target column.")
    if not agg_funcs:
        raise ValueError("Select at least one aggregation function.")

    allowed = {"count", "mean", "median", "sum", "min", "max", "std"}
    funcs = [f for f in agg_funcs if f in allowed]
    if not funcs:
        raise ValueError("No valid aggregation functions selected.")

    # Separate numeric-only functions from universal ones
    numeric_only_funcs = {"mean", "median", "sum", "std"}
    agg_spec: dict[str, list[str]] = {}
    for col in target_cols:
        is_num = pd.api.types.is_numeric_dtype(df[col].dtype) and not pd.api.types.is_bool_dtype(df[col].dtype)
        col_funcs = [f for f in funcs if (is_num or f not in numeric_only_funcs)]
        if col_funcs:
            agg_spec[col] = col_funcs

    if not agg_spec:
        raise ValueError(
            "Selected aggregation functions require numeric target columns. "
            "Include 'count', 'min', or 'max' for non-numeric targets."
        )

    grouped = df.groupby(group_cols, dropna=False, observed=True)
    result = grouped.agg(agg_spec)
    result.columns = [f"{col}_{fn}" for col, fn in result.columns]
    result = result.reset_index()

    # Add group row count and apply n >= k filter
    group_sizes = grouped.size().reset_index(name="group_n")
    result = result.merge(group_sizes, on=group_cols, how="left")
    if min_group_size > 1:
        result = result[result["group_n"] >= min_group_size]

    # Put group_n right after grouping columns
    ordered_cols = list(group_cols) + ["group_n"] + [
        c for c in result.columns if c not in group_cols and c != "group_n"
    ]
    result = result[ordered_cols].sort_values("group_n", ascending=False).reset_index(drop=True)
    return result


def _strength_label(abs_r: float) -> str:
    if abs_r >= 0.7:
        return "Strong"
    if abs_r >= 0.4:
        return "Moderate"
    if abs_r >= 0.2:
        return "Weak"
    return "Very Weak"


def compute_correlations(
    df: pd.DataFrame,
    numeric_cols: list[str],
    method: str = "pearson",
    top_k: int = 20,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Compute correlation matrix and ranked strongest feature pairs."""
    cols = [c for c in numeric_cols if c in df.columns]
    if len(cols) < 2:
        return pd.DataFrame(), pd.DataFrame()

    num_df = df[cols].apply(pd.to_numeric, errors="coerce")
    # Drop constant columns (variance 0 produces NaN correlations)
    valid_cols = [c for c in num_df.columns if num_df[c].dropna().nunique() > 1]
    if len(valid_cols) < 2:
        return pd.DataFrame(), pd.DataFrame()

    corr = num_df[valid_cols].corr(method=method)

    pairs: list[dict[str, Any]] = []
    for i in range(len(valid_cols)):
        for j in range(i + 1, len(valid_cols)):
            a, b = valid_cols[i], valid_cols[j]
            val = corr.iloc[i, j]
            if pd.isna(val):
                continue
            r_val = float(val)
            pairs.append(
                {
                    "Feature A": a,
                    "Feature B": b,
                    "Correlation": round(r_val, 4),
                    "Abs Correlation": round(abs(r_val), 4),
                    "Direction": "Positive" if r_val >= 0 else "Negative",
                    "Strength": _strength_label(abs(r_val)),
                }
            )

    pairs_df = pd.DataFrame(pairs)
    if not pairs_df.empty:
        pairs_df = pairs_df.sort_values("Abs Correlation", ascending=False).head(top_k).reset_index(drop=True)

    return corr, pairs_df


def _is_numeric_col(series: pd.Series) -> bool:
    return pd.api.types.is_numeric_dtype(series.dtype) and not pd.api.types.is_bool_dtype(series.dtype)


def analyze_relationship(df: pd.DataFrame, col_x: str, col_y: str) -> dict[str, Any]:
    """Analyze the statistical relationship between any two columns."""
    if col_x not in df.columns or col_y not in df.columns:
        raise ValueError("Selected columns not found in dataset.")
    if col_x == col_y:
        raise ValueError("Please select two different columns.")

    x_num = _is_numeric_col(df[col_x])
    y_num = _is_numeric_col(df[col_y])

    if x_num and y_num:
        sub = df[[col_x, col_y]].apply(pd.to_numeric, errors="coerce").dropna()
        n = int(len(sub))
        if n < 3 or sub[col_x].nunique() < 2 or sub[col_y].nunique() < 2:
            return {
                "kind": "numeric_numeric",
                "n": n,
                "error": "Not enough non-null variance to compute correlation (need ≥3 paired values with variance).",
            }
        pearson_r, pearson_p = scipy_stats.pearsonr(sub[col_x], sub[col_y])
        spearman_r, spearman_p = scipy_stats.spearmanr(sub[col_x], sub[col_y])
        summary_df = pd.DataFrame(
            [
                {
                    "Column": col_x,
                    "Count": n,
                    "Mean": round(float(sub[col_x].mean()), 4),
                    "Median": round(float(sub[col_x].median()), 4),
                    "Std Dev": round(float(sub[col_x].std()), 4),
                    "Min": round(float(sub[col_x].min()), 4),
                    "Max": round(float(sub[col_x].max()), 4),
                },
                {
                    "Column": col_y,
                    "Count": n,
                    "Mean": round(float(sub[col_y].mean()), 4),
                    "Median": round(float(sub[col_y].median()), 4),
                    "Std Dev": round(float(sub[col_y].std()), 4),
                    "Min": round(float(sub[col_y].min()), 4),
                    "Max": round(float(sub[col_y].max()), 4),
                },
            ]
        )
        return {
            "kind": "numeric_numeric",
            "col_x": col_x,
            "col_y": col_y,
            "n": n,
            "pearson_r": float(pearson_r),
            "pearson_p": float(pearson_p),
            "spearman_r": float(spearman_r),
            "spearman_p": float(spearman_p),
            "strength": _strength_label(abs(float(pearson_r))),
            "summary_df": summary_df,
        }

    if x_num != y_num:
        cat_col, num_col = (col_y, col_x) if x_num else (col_x, col_y)
        sub = pd.DataFrame(
            {
                cat_col: df[cat_col].astype("object").fillna("Missing").astype(str),
                num_col: pd.to_numeric(df[num_col], errors="coerce"),
            }
        ).dropna(subset=[num_col])
        summary_df = (
            sub.groupby(cat_col, observed=True)[num_col]
            .agg(
                Count="count",
                Mean="mean",
                Median="median",
                Std="std",
                Min="min",
                Max="max",
            )
            .reset_index()
            .sort_values("Count", ascending=False)
        )
        for c in ("Mean", "Median", "Std", "Min", "Max"):
            summary_df[c] = summary_df[c].round(4)

        anova_stat, anova_p = None, None
        groups = [g[num_col].values for _, g in sub.groupby(cat_col, observed=True) if len(g) >= 2]
        if 2 <= len(groups) <= 50:
            try:
                f_stat, p_val = scipy_stats.f_oneway(*groups)
                if np.isfinite(f_stat) and np.isfinite(p_val):
                    anova_stat, anova_p = float(f_stat), float(p_val)
            except Exception:
                pass

        return {
            "kind": "categorical_numeric",
            "cat_col": cat_col,
            "num_col": num_col,
            "n": int(len(sub)),
            "summary_df": summary_df.head(50),
            "anova_f": anova_stat,
            "anova_p": anova_p,
        }

    # Categorical vs Categorical
    s_x = df[col_x].fillna("Missing").astype(str)
    s_y = df[col_y].fillna("Missing").astype(str)
    # Cap cardinality for readability
    top_x = s_x.value_counts().head(20).index
    top_y = s_y.value_counts().head(20).index
    truncated = (s_x.nunique() > 20) or (s_y.nunique() > 20)
    sx_f = s_x.where(s_x.isin(top_x), "Other") if s_x.nunique() > 20 else s_x
    sy_f = s_y.where(s_y.isin(top_y), "Other") if s_y.nunique() > 20 else s_y

    ct_counts = pd.crosstab(sx_f, sy_f, margins=True, margins_name="Total")
    ct_row_pct = (pd.crosstab(sx_f, sy_f, normalize="index") * 100.0).round(2)
    ct_col_pct = (pd.crosstab(sx_f, sy_f, normalize="columns") * 100.0).round(2)

    chi2_stat, chi2_p, dof = None, None, None
    raw_ct = pd.crosstab(sx_f, sy_f)
    if raw_ct.shape[0] >= 2 and raw_ct.shape[1] >= 2:
        try:
            chi2, p_val, deg, _ = scipy_stats.chi2_contingency(raw_ct)
            if np.isfinite(chi2) and np.isfinite(p_val):
                chi2_stat, chi2_p, dof = float(chi2), float(p_val), int(deg)
        except Exception:
            pass

    return {
        "kind": "categorical_categorical",
        "col_x": col_x,
        "col_y": col_y,
        "n": int(len(df)),
        "truncated": truncated,
        "counts_df": ct_counts,
        "row_pct_df": ct_row_pct,
        "col_pct_df": ct_col_pct,
        "chi2": chi2_stat,
        "chi2_p": chi2_p,
        "dof": dof,
    }
