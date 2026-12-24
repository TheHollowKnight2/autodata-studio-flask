"""Automatic Data Quality Report & 0-100 Data Quality Score engine."""

from __future__ import annotations

from collections import Counter
from typing import Any

import numpy as np
import pandas as pd

from modules.type_detector import (
    DEFAULT_MISSING_MARKERS,
    ID_SUFFIX_REGEX,
    analyze_schema,
    get_numeric_and_categorical_columns,
    is_text_like_series,
    normalize_missing_token_set,
)


def _detect_casing_variants(non_empty_str: pd.Series) -> dict[str, Any]:
    """Identify values that match case-insensitively but differ in casing."""
    if len(non_empty_str) == 0:
        return {"variant_groups": 0, "affected_rows": 0, "samples": []}

    stripped = non_empty_str.str.strip()
    counts = Counter(stripped.tolist())
    lower_groups: dict[str, list[tuple[str, int]]] = {}
    for val, cnt in counts.items():
        if val == "":
            continue
        key = val.lower()
        lower_groups.setdefault(key, []).append((val, cnt))

    variant_groups = []
    affected_rows = 0
    for key, variants in lower_groups.items():
        if len(variants) > 1:
            # Sort descending by frequency
            variants.sort(key=lambda x: x[1], reverse=True)
            variant_groups.append(variants)
            # Rows that aren't using the canonical (most frequent) spelling
            affected_rows += sum(c for _, c in variants[1:])

    samples = [
        " / ".join(f"{v} ({c})" for v, c in grp[:4])
        for grp in variant_groups[:5]
    ]
    return {
        "variant_groups": len(variant_groups),
        "affected_rows": affected_rows,
        "samples": samples,
    }


def _compute_missing_breakdown(
    df: pd.DataFrame,
    inspection_df: pd.DataFrame | None,
    tokens: set[str],
) -> dict[str, Any]:
    """Distinguish true empty/NaN cells from explicit placeholder strings."""
    use_inspection = (
        inspection_df is not None
        and list(inspection_df.columns) == list(df.columns)
        and len(inspection_df) == len(df)
    )
    src = inspection_df if use_inspection else df

    total_cells = int(src.shape[0] * src.shape[1])
    per_col_rows: list[dict[str, Any]] = []
    true_empty_total = 0
    placeholder_total = 0
    placeholder_counter: Counter[str] = Counter()

    # Build a boolean matrix for high-sparsity row detection
    missing_mask = pd.DataFrame(False, index=src.index, columns=src.columns)

    for col in src.columns:
        s = src[col]
        col_empty = 0
        col_placeholder = 0

        if is_text_like_series(s):
            na_mask = s.isna()
            str_s = s.fillna("").astype(str).str.strip()
            empty_str_mask = na_mask | (str_s == "")
            ph_mask = (~empty_str_mask) & str_s.str.lower().isin(tokens)

            col_empty = int(empty_str_mask.sum())
            col_placeholder = int(ph_mask.sum())
            if col_placeholder > 0:
                vc = str_s[ph_mask].value_counts()
                for k, v in vc.items():
                    placeholder_counter[str(k)] += int(v)

            missing_mask[col] = empty_str_mask | ph_mask
        else:
            na_mask = s.isna()
            col_empty = int(na_mask.sum())
            missing_mask[col] = na_mask

        true_empty_total += col_empty
        placeholder_total += col_placeholder
        total_col_miss = col_empty + col_placeholder
        if total_col_miss > 0:
            per_col_rows.append(
                {
                    "Column": col,
                    "True Empty / NaN": col_empty,
                    "Placeholder Markers": col_placeholder,
                    "Total Missing": total_col_miss,
                    "Missing %": round(total_col_miss / max(len(src), 1) * 100.0, 2),
                }
            )

    per_col_df = pd.DataFrame(per_col_rows)
    if not per_col_df.empty:
        per_col_df = per_col_df.sort_values("Total Missing", ascending=False).reset_index(drop=True)

    # Also compute strict NaN missingness on active df for KPI parity
    df_nan_total = int(df.isna().sum().sum())
    df_nan_pct = (df_nan_total / max(df.shape[0] * df.shape[1], 1)) * 100.0

    combined_missing = true_empty_total + placeholder_total
    combined_pct = (combined_missing / max(total_cells, 1)) * 100.0

    return {
        "used_raw_inspection": use_inspection,
        "total_cells": total_cells,
        "true_empty_cells": true_empty_total,
        "placeholder_cells": placeholder_total,
        "combined_missing_cells": combined_missing,
        "combined_missing_pct": combined_pct,
        "df_nan_cells": df_nan_total,
        "df_nan_pct": df_nan_pct,
        "placeholder_counts": dict(placeholder_counter.most_common(15)),
        "per_column_df": per_col_df,
        "missing_mask": missing_mask,
    }


def _compute_id_duplicates(df: pd.DataFrame, id_cols: list[str], tokens: set[str]) -> list[dict[str, Any]]:
    """Inspect detected ID columns for exact duplicates and suffix-stripped near duplicates."""
    findings: list[dict[str, Any]] = []
    for col in id_cols:
        s = df[col].dropna().astype(str).str.strip()
        s = s[(s != "") & (~s.str.lower().isin(tokens))]
        if len(s) == 0:
            continue

        exact_dups = int(len(s) - s.nunique())
        base = s.map(lambda v: ID_SUFFIX_REGEX.sub("", v))
        suffix_hits = int((base != s).sum())
        base_dups = int(len(base) - base.nunique())
        extra_suffix_dups = max(base_dups - exact_dups, 0)

        if exact_dups > 0 or extra_suffix_dups > 0 or suffix_hits > 0:
            dup_vals = s[s.duplicated(keep=False)].drop_duplicates().head(5).tolist()
            suffix_vals = s[base != s].drop_duplicates().head(5).tolist()
            findings.append(
                {
                    "Column": col,
                    "Exact ID Duplicates": exact_dups,
                    "Suffix Pattern Rows": suffix_hits,
                    "Extra Base-ID Duplicates": extra_suffix_dups,
                    "Sample Duplicate IDs": ", ".join(dup_vals) if dup_vals else "—",
                    "Sample Suffix IDs": ", ".join(suffix_vals) if suffix_vals else "—",
                }
            )
    return findings


def _compute_iqr_outliers(
    df: pd.DataFrame,
    numeric_cols: list[str],
    numeric_as_text_cols: list[str] | None = None,
    id_cols: list[str] | None = None,
    multiplier: float = 1.5,
) -> pd.DataFrame:
    """Compute IQR outlier summary for strict numeric and numeric-as-text columns (excluding IDs)."""
    id_set = set(id_cols or [])
    targets: list[tuple[str, str]] = []
    seen: set[str] = set()
    for c in numeric_cols:
        if c not in id_set and c not in seen:
            targets.append((c, "Numeric"))
            seen.add(c)
    for c in (numeric_as_text_cols or []):
        if c not in id_set and c not in seen:
            targets.append((c, "Numeric-as-Text"))
            seen.add(c)

    rows: list[dict[str, Any]] = []
    for col, dtype_label in targets:
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        if len(s) < 4:
            continue
        q1 = float(s.quantile(0.25))
        q3 = float(s.quantile(0.75))
        iqr = q3 - q1
        if iqr == 0:
            continue
        lower = q1 - multiplier * iqr
        upper = q3 + multiplier * iqr
        outliers = s[(s < lower) | (s > upper)]
        count = int(len(outliers))
        pct = count / len(s) * 100.0
        rows.append(
            {
                "Column": col,
                "Source Type": dtype_label,
                "Q1": round(q1, 3),
                "Q3": round(q3, 3),
                "IQR": round(iqr, 3),
                "Lower Bound": round(lower, 3),
                "Upper Bound": round(upper, 3),
                "Outlier Count": count,
                "Outlier %": round(pct, 2),
                "Sample Outliers": ", ".join(f"{v:.4g}" for v in outliers.head(6).tolist()) if count > 0 else "—",
            }
        )
    out_df = pd.DataFrame(rows)
    if not out_df.empty:
        out_df = out_df.sort_values("Outlier Count", ascending=False).reset_index(drop=True)
    return out_df


def _compute_negative_values(
    df: pd.DataFrame,
    numeric_cols: list[str],
    numeric_as_text_cols: list[str] | None = None,
    id_cols: list[str] | None = None,
) -> pd.DataFrame:
    """Detect negative values in strict numeric and numeric-as-text columns (excluding IDs)."""
    id_set = set(id_cols or [])
    targets: list[tuple[str, str]] = []
    seen: set[str] = set()
    for c in numeric_cols:
        if c not in id_set and c not in seen:
            targets.append((c, "Numeric"))
            seen.add(c)
    for c in (numeric_as_text_cols or []):
        if c not in id_set and c not in seen:
            targets.append((c, "Numeric-as-Text"))
            seen.add(c)

    rows: list[dict[str, Any]] = []
    for col, dtype_label in targets:
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        if len(s) == 0:
            continue
        neg = s[s < 0]
        count = int(len(neg))
        if count == 0:
            continue
        pct = count / len(s) * 100.0
        rows.append(
            {
                "Column": col,
                "Source Type": dtype_label,
                "Negative Count": count,
                "Negative %": round(pct, 2),
                "Min Value": round(float(neg.min()), 4),
                "Sample Negatives": ", ".join(f"{v:.4g}" for v in neg.drop_duplicates().head(6).tolist()),
            }
        )
    out_df = pd.DataFrame(rows)
    if not out_df.empty:
        out_df = out_df.sort_values("Negative Count", ascending=False).reset_index(drop=True)
    return out_df


def _detect_mixed_anomalous_in_categorical(
    df: pd.DataFrame,
    schema: dict[str, Any],
    tokens: set[str],
) -> pd.DataFrame:
    """Detect rare standalone numeric values injected into predominantly text categorical columns."""
    skip = set(schema["numeric_as_text_cols"]) | set(schema["id_cols"]) | set(schema["multiselect_cols"]) | set(schema["datetime_cols"])
    rows: list[dict[str, Any]] = []
    for col in df.columns:
        if col in skip or not is_text_like_series(df[col]):
            continue
        s = df[col].dropna().astype(str).str.strip()
        s = s[(s != "") & (~s.str.lower().isin(tokens))]
        if len(s) < 10:
            continue
        # Standalone numeric value (no letters/ranges like "25-34 years old")
        num_mask = s.str.match(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")
        num_cnt = int(num_mask.sum())
        if num_cnt == 0:
            continue
        text_ratio = 1.0 - (num_cnt / len(s))
        if text_ratio >= 0.85 and num_cnt <= max(25, int(0.05 * len(s))):
            samples = s[num_mask].drop_duplicates().head(8).tolist()
            rows.append(
                {
                    "Column": col,
                    "Anomalous Numeric Count": num_cnt,
                    "% of Non-Null": round(num_cnt / len(s) * 100.0, 2),
                    "Sample Anomalous Values": ", ".join(samples),
                }
            )
    return pd.DataFrame(rows)


def compute_data_quality_report(
    df: pd.DataFrame,
    inspection_df: pd.DataFrame | None = None,
    missing_tokens: list[str] | tuple[str, ...] | set[str] | None = None,
    high_sparsity_threshold: float = 0.70,
    iqr_multiplier: float = 1.5,
) -> dict[str, Any]:
    """Run a comprehensive, dataset-agnostic Data Quality audit and compute a 0-100 score."""
    tokens = normalize_missing_token_set(missing_tokens or DEFAULT_MISSING_MARKERS)
    n_rows, n_cols = df.shape
    schema = analyze_schema(df, tokens)
    num_cols, _ = get_numeric_and_categorical_columns(df)

    # 1. Missing values: true empty vs placeholder
    missing_info = _compute_missing_breakdown(df, inspection_df, tokens)
    missing_mask = missing_info.pop("missing_mask")

    # 2. Exact duplicates & ID/suffix partial duplicates
    exact_dup_rows = int(df.duplicated().sum()) if n_rows > 0 else 0
    candidate_id_cols = list(schema["id_cols"])
    # Also catch suffix-duplicate columns even if not classified as ID/Unique
    for col in df.columns:
        if col in candidate_id_cols or not is_text_like_series(df[col]):
            continue
        sample_vals = df[col].dropna().astype(str).str.strip()
        if len(sample_vals) > 0 and sample_vals.str.contains(ID_SUFFIX_REGEX).any():
            candidate_id_cols.append(col)
    id_dup_findings = _compute_id_duplicates(df, candidate_id_cols, tokens)
    total_id_dups = sum(
        item["Exact ID Duplicates"] + item["Extra Base-ID Duplicates"] for item in id_dup_findings
    )

    # 3. Text formatting inconsistencies (whitespace + mixed casing)
    text_issues: list[dict[str, Any]] = []
    total_ws_cells = 0
    total_case_affected = 0
    for col in df.columns:
        if not is_text_like_series(df[col]):
            continue
        s = df[col].dropna().astype(str)
        if len(s) == 0:
            continue
        ws_mask = (s != s.str.strip()) & (s.str.strip() != "")
        ws_count = int(ws_mask.sum())
        non_empty = s[s.str.strip() != ""]
        non_empty_clean = non_empty[~non_empty.str.strip().str.lower().isin(tokens)]
        case_info = _detect_casing_variants(non_empty_clean)

        total_ws_cells += ws_count
        total_case_affected += case_info["affected_rows"]
        if ws_count > 0 or case_info["variant_groups"] > 0:
            text_issues.append(
                {
                    "Column": col,
                    "Whitespace Issues": ws_count,
                    "Casing Variant Groups": case_info["variant_groups"],
                    "Non-Canonical Rows": case_info["affected_rows"],
                    "Sample Variants": " | ".join(case_info["samples"]) if case_info["samples"] else "—",
                }
            )
    text_issues_df = pd.DataFrame(text_issues)

    # 4. Numeric columns polluted by text/spaces/markers + mixed numeric anomalies in categorical cols
    polluted_rows: list[dict[str, Any]] = []
    total_polluted_cells = 0
    for col in schema["numeric_as_text_cols"]:
        info = schema["profile_map"][col]["info"]
        inv_cnt = int(info.get("invalid_count", 0))
        ws_cnt = int(info.get("whitespace_count", 0))
        mk_cnt = int(info.get("marker_count", 0))
        total_polluted_cells += inv_cnt + mk_cnt + ws_cnt
        polluted_rows.append(
            {
                "Column": col,
                "Parseable %": round(info.get("parseable_ratio", 0.0) * 100.0, 1),
                "Valid Numeric": int(info.get("valid_numeric_count", 0)),
                "Invalid Text": inv_cnt,
                "Markers / Spaces": f"{mk_cnt} markers · {ws_cnt} ws",
                "Has Symbols/Spaces": "Yes" if info.get("has_decorations") else "No",
                "Sample Invalid Values": ", ".join(map(str, info.get("sample_invalid", []))) or "—",
            }
        )
    mixed_anomalies_df = _detect_mixed_anomalous_in_categorical(df, schema, tokens)
    if not mixed_anomalies_df.empty:
        for _, row in mixed_anomalies_df.iterrows():
            total_polluted_cells += int(row["Anomalous Numeric Count"])
            polluted_rows.append(
                {
                    "Column": f"{row['Column']} (Mixed Categorical)",
                    "Parseable %": round(100.0 - float(row["% of Non-Null"]), 1),
                    "Valid Numeric": int(row["Anomalous Numeric Count"]),
                    "Invalid Text": int(row["Anomalous Numeric Count"]),
                    "Markers / Spaces": "Stray numeric in text col",
                    "Has Symbols/Spaces": "Yes",
                    "Sample Invalid Values": row["Sample Anomalous Values"],
                }
            )
    polluted_df = pd.DataFrame(polluted_rows)

    # 5. High-sparsity rows (> threshold missing)
    if n_rows > 0 and n_cols > 0:
        row_miss_ratio = missing_mask.sum(axis=1) / n_cols
        sparse_mask = row_miss_ratio > high_sparsity_threshold
        high_sparsity_count = int(sparse_mask.sum())
        high_sparsity_indices = df.index[sparse_mask].tolist()[:25]
    else:
        high_sparsity_count = 0
        high_sparsity_indices = []

    # 6. Multi-select delimited columns
    multiselect_rows: list[dict[str, Any]] = []
    for col in schema["multiselect_cols"]:
        info = schema["profile_map"][col]["info"]
        multiselect_rows.append(
            {
                "Column": col,
                "Delimiter": info.get("delimiter", ";"),
                "Rows with Delimiter %": round(info.get("delimited_ratio", 0.0) * 100.0, 1),
                "Avg Items / Row": round(info.get("avg_items", 1.0), 2),
                "Unique Items": int(info.get("unique_items", 0)),
                "Sample Items": ", ".join(map(str, info.get("sample_items", []))),
            }
        )
    multiselect_df = pd.DataFrame(multiselect_rows)

    # 7. IQR Outliers (includes strict numeric + numeric-as-text columns, excluding IDs)
    outliers_df = _compute_iqr_outliers(
        df,
        num_cols,
        numeric_as_text_cols=schema["numeric_as_text_cols"],
        id_cols=candidate_id_cols,
        multiplier=iqr_multiplier,
    )
    total_outliers = int(outliers_df["Outlier Count"].sum()) if not outliers_df.empty else 0

    # 7b. Negative numeric values (flagged for review — IQR alone often misses negatives when lower bound < 0)
    negatives_df = _compute_negative_values(
        df,
        num_cols,
        numeric_as_text_cols=schema["numeric_as_text_cols"],
        id_cols=candidate_id_cols,
    )
    total_negatives = int(negatives_df["Negative Count"].sum()) if not negatives_df.empty else 0

    # 8. Data Quality Score (0–100) with transparent breakdown
    total_cells = max(n_rows * n_cols, 1)
    # Deductions
    miss_penalty = min(35.0, missing_info["combined_missing_pct"] * 1.15)
    dup_rate = (exact_dup_rows / max(n_rows, 1)) * 100.0
    id_dup_rate = (total_id_dups / max(n_rows, 1)) * 100.0
    dup_penalty = min(20.0, dup_rate * 1.5 + id_dup_rate * 0.8)

    ws_rate = (total_ws_cells / total_cells) * 100.0
    case_rate = (total_case_affected / total_cells) * 100.0
    num_text_penalty = min(12.0, len(polluted_rows) * 4.0)
    consistency_penalty = min(20.0, ws_rate * 2.5 + case_rate * 2.5 + num_text_penalty)

    sparse_rate = (high_sparsity_count / max(n_rows, 1)) * 100.0
    num_cells = max(n_rows * len(num_cols), 1)
    outlier_rate = (total_outliers / num_cells) * 100.0 if num_cols else 0.0
    validity_penalty = min(15.0, sparse_rate * 0.9 + outlier_rate * 0.6)

    score = max(0.0, min(100.0, 100.0 - miss_penalty - dup_penalty - consistency_penalty - validity_penalty))

    score_breakdown = {
        "Overall Score": round(score, 1),
        "Completeness Deduction": round(miss_penalty, 1),
        "Uniqueness Deduction": round(dup_penalty, 1),
        "Consistency Deduction": round(consistency_penalty, 1),
        "Validity Deduction": round(validity_penalty, 1),
    }

    # 9. Actionable summary findings list
    issues_summary: list[dict[str, str]] = []
    if missing_info["true_empty_cells"] > 0 or missing_info["placeholder_cells"] > 0:
        sev = "High" if missing_info["combined_missing_pct"] >= 10 else "Medium"
        issues_summary.append(
            {
                "severity": sev,
                "category": "Missing & Placeholder Values",
                "description": (
                    f"{missing_info['true_empty_cells']:,} true empty/NaN cells and "
                    f"{missing_info['placeholder_cells']:,} placeholder string markers detected."
                ),
                "count_label": f"{missing_info['combined_missing_pct']:.1f}% of cells",
            }
        )
    if exact_dup_rows > 0:
        issues_summary.append(
            {
                "severity": "High" if dup_rate >= 3 else "Medium",
                "category": "Exact Duplicate Rows",
                "description": "Identical full-row duplicates found that may skew aggregations.",
                "count_label": f"{exact_dup_rows:,} rows",
            }
        )
    if id_dup_findings:
        issues_summary.append(
            {
                "severity": "High" if total_id_dups > 0 else "Medium",
                "category": "ID / Suffix Partial Duplicates",
                "description": f"Potential duplicate or suffixed keys detected across {len(id_dup_findings)} ID column(s).",
                "count_label": f"{total_id_dups:,} collisions",
            }
        )
    if polluted_rows:
        issues_summary.append(
            {
                "severity": "High",
                "category": "Polluted Numeric / Mixed-Type Columns",
                "description": (
                    f"{len(polluted_rows)} column(s) contain text/markers/spaces inside numeric data "
                    f"or stray numeric values inside categorical text ({total_polluted_cells:,} flagged cells)."
                ),
                "count_label": f"{len(polluted_rows)} columns",
            }
        )
    if not text_issues_df.empty:
        issues_summary.append(
            {
                "severity": "Medium",
                "category": "Text Formatting Inconsistencies",
                "description": (
                    f"{total_ws_cells:,} cells with leading/trailing whitespace and "
                    f"{total_case_affected:,} rows with non-canonical casing variants."
                ),
                "count_label": f"{len(text_issues_df)} columns",
            }
        )
    if high_sparsity_count > 0:
        issues_summary.append(
            {
                "severity": "Medium",
                "category": f"High-Sparsity Rows (>{int(high_sparsity_threshold * 100)}% Missing)",
                "description": "Rows missing the vast majority of their fields; consider dropping before analysis.",
                "count_label": f"{high_sparsity_count:,} rows",
            }
        )
    if not outliers_df.empty and total_outliers > 0:
        issues_summary.append(
            {
                "severity": "Low",
                "category": f"IQR Outliers ({iqr_multiplier:g}× IQR)",
                "description": f"Statistical outliers detected across {int((outliers_df['Outlier Count'] > 0).sum())} numeric column(s).",
                "count_label": f"{total_outliers:,} values",
            }
        )
    if not negatives_df.empty and total_negatives > 0:
        issues_summary.append(
            {
                "severity": "Medium",
                "category": "Negative Numeric Values",
                "description": (
                    f"Detected {total_negatives:,} negative value(s) across {len(negatives_df)} numeric column(s). "
                    f"Review in Data Cleaning → Outliers & Range if negative values are invalid for those fields."
                ),
                "count_label": f"{total_negatives:,} values",
            }
        )
    if not multiselect_df.empty:
        issues_summary.append(
            {
                "severity": "Info",
                "category": "Multi-Select Delimited Columns",
                "description": f"Detected {len(multiselect_df)} column(s) holding delimited lists; use Split & Explode in EDA/Charts.",
                "count_label": f"{len(multiselect_df)} columns",
            }
        )
    if not issues_summary:
        issues_summary.append(
            {
                "severity": "Clean",
                "category": "No Major Issues Detected",
                "description": "Dataset passed automated completeness, uniqueness, formatting, and type checks.",
                "count_label": "100% clean",
            }
        )

    return {
        "quality_score": round(score, 1),
        "score_breakdown": score_breakdown,
        "missing": missing_info,
        "exact_duplicate_rows": exact_dup_rows,
        "id_duplicates_df": pd.DataFrame(id_dup_findings),
        "text_issues_df": text_issues_df,
        "total_ws_cells": total_ws_cells,
        "total_case_affected": total_case_affected,
        "polluted_numeric_df": polluted_df,
        "high_sparsity_count": high_sparsity_count,
        "high_sparsity_threshold": high_sparsity_threshold,
        "high_sparsity_indices": high_sparsity_indices,
        "multiselect_df": multiselect_df,
        "outliers_df": outliers_df,
        "total_outliers": total_outliers,
        "negatives_df": negatives_df,
        "total_negatives": total_negatives,
        "schema": schema,
        "issues_summary": issues_summary,
    }
