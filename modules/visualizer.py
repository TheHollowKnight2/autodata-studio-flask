"""Interactive Plotly chart builders + reliable Matplotlib/Seaborn PNG exporter for Windows."""

from __future__ import annotations

import io
import re
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import seaborn as sns

from modules.eda import explode_delimited_series

PALETTE: list[str] = [
    "#2563EB",
    "#0EA5E9",
    "#10B981",
    "#F59E0B",
    "#8B5CF6",
    "#EC4899",
    "#14B8A6",
    "#6366F1",
    "#F97316",
    "#64748B",
]

MAX_SCATTER_POINTS = 15000


def _apply_plotly_theme(fig: go.Figure, title: str, height: int = 470) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=16, color="#0F172A"), x=0.01),
        template="plotly_white",
        height=height,
        margin=dict(l=48, r=28, t=58, b=52),
        font=dict(family="Inter, Segoe UI, Arial, sans-serif", size=12, color="#334155"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, title=None),
        colorway=PALETTE,
    )
    fig.update_xaxes(showgrid=True, gridcolor="#E2E8F0", zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor="#E2E8F0", zeroline=False)
    return fig


def _style_mpl_ax(ax: plt.Axes, title: str, xlabel: str = "", ylabel: str = "") -> None:
    ax.set_title(title, fontsize=13, fontweight="bold", color="#0F172A", pad=12, loc="left")
    if xlabel:
        ax.set_xlabel(xlabel, fontsize=10, color="#334155", labelpad=6)
    if ylabel:
        ax.set_ylabel(ylabel, fontsize=10, color="#334155", labelpad=6)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#CBD5E1")
    ax.spines["bottom"].set_color("#CBD5E1")
    ax.tick_params(colors="#475569", labelsize=9)
    ax.grid(axis="y", color="#E2E8F0", linestyle="-", linewidth=0.7, alpha=0.8)
    ax.set_axisbelow(True)


def _fig_to_png_bytes(fig: plt.Figure, dpi: int = 160) -> bytes:
    buf = io.BytesIO()
    fig.tight_layout()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()


def figure_to_html_bytes(fig: go.Figure) -> bytes:
    """Export an interactive Plotly figure as a standalone HTML document."""
    html_str = fig.to_html(include_plotlyjs="cdn", full_html=True)
    return html_str.encode("utf-8")


def sanitize_filename(name: str) -> str:
    """Create a filesystem-safe filename stem."""
    cleaned = re.sub(r"[^a-zA-Z0-9_\-]+", "_", name.strip()).strip("_")
    return (cleaned or "chart")[:60]


def _truncate_label(label: Any, max_len: int = 24) -> str:
    s = str(label)
    return s if len(s) <= max_len else s[: max_len - 1] + "…"


# 1. Histogram
def build_histogram(
    df: pd.DataFrame,
    num_col: str,
    bins: int = 30,
    color_col: str | None = None,
) -> tuple[go.Figure, bytes, dict[str, Any]]:
    """Build an interactive Histogram and matching static PNG."""
    work = df[[num_col] + ([color_col] if color_col else [])].copy()
    work[num_col] = pd.to_numeric(work[num_col], errors="coerce")
    work = work.dropna(subset=[num_col])
    if work.empty:
        raise ValueError(f"Column '{num_col}' contains no numeric values to plot.")

    title = f"Distribution of {num_col}" + (f" by {color_col}" if color_col else "")
    fig = px.histogram(
        work,
        x=num_col,
        color=color_col,
        nbins=bins,
        barmode="overlay" if color_col else "relative",
        opacity=0.78 if color_col else 0.92,
        color_discrete_sequence=PALETTE,
    )
    fig = _apply_plotly_theme(fig, title)
    fig.update_yaxes(title_text="Count")

    # Matplotlib static PNG
    mpl_fig, ax = plt.subplots(figsize=(8.6, 4.8))
    if color_col and work[color_col].nunique() <= 10:
        groups = work[color_col].fillna("Missing").astype(str)
        for idx, g_name in enumerate(groups.value_counts().head(8).index):
            vals = work.loc[groups == g_name, num_col]
            ax.hist(vals, bins=bins, alpha=0.55, label=_truncate_label(g_name, 18), color=PALETTE[idx % len(PALETTE)])
        ax.legend(frameon=False, fontsize=8)
    else:
        ax.hist(work[num_col], bins=bins, color=PALETTE[0], edgecolor="white", linewidth=0.5, alpha=0.92)
    _style_mpl_ax(ax, title, xlabel=num_col, ylabel="Count")
    png_bytes = _fig_to_png_bytes(mpl_fig)

    return fig, png_bytes, {"type": "Histogram", "title": title, "rows_used": len(work)}


# 2. Bar Chart
def build_bar_chart(
    df: pd.DataFrame,
    cat_col: str,
    metric_col: str | None = None,
    agg_func: str = "count",
    top_n: int = 15,
    split_delimited: bool = False,
    delimiter: str = ";",
) -> tuple[go.Figure, bytes, dict[str, Any]]:
    """Build an interactive Bar Chart (raw counts, aggregated metric, or delimited split)."""
    if split_delimited:
        items = explode_delimited_series(df[cat_col], delimiter=delimiter)
        if items.empty:
            raise ValueError(f"No items found in '{cat_col}' after splitting by '{delimiter}'.")
        vc = items.value_counts().head(top_n)
        plot_df = pd.DataFrame({cat_col: vc.index.astype(str), "Value": vc.values})
        y_label = "Item Mentions"
        title = f"Top {len(plot_df)} Items in {cat_col} (Split by '{delimiter}')"
    elif agg_func == "count" or not metric_col:
        vc = df[cat_col].fillna("Missing").astype(str).value_counts().head(top_n)
        plot_df = pd.DataFrame({cat_col: vc.index.astype(str), "Value": vc.values})
        y_label = "Count"
        title = f"Top {len(plot_df)} Categories in {cat_col} (Count)"
    else:
        tmp = pd.DataFrame(
            {
                cat_col: df[cat_col].fillna("Missing").astype(str),
                metric_col: pd.to_numeric(df[metric_col], errors="coerce"),
            }
        ).dropna(subset=[metric_col])
        if tmp.empty:
            raise ValueError(f"No numeric values available in '{metric_col}'.")
        grouped = tmp.groupby(cat_col, observed=True)[metric_col].agg(agg_func).sort_values(ascending=False).head(top_n)
        plot_df = pd.DataFrame({cat_col: grouped.index.astype(str), "Value": grouped.values})
        y_label = f"{agg_func.title()}({metric_col})"
        title = f"Top {len(plot_df)} {cat_col} by {y_label}"

    use_horizontal = len(plot_df) > 8 or plot_df[cat_col].str.len().max() > 14
    if use_horizontal:
        plot_df_ord = plot_df.iloc[::-1].reset_index(drop=True)
        fig = px.bar(
            plot_df_ord,
            x="Value",
            y=cat_col,
            orientation="h",
            text_auto=".3s" if plot_df["Value"].dtype.kind == "f" else True,
            color_discrete_sequence=[PALETTE[0]],
        )
        fig = _apply_plotly_theme(fig, title, height=max(420, 32 * len(plot_df) + 120))
        fig.update_xaxes(title_text=y_label)
        fig.update_yaxes(title_text="")
    else:
        fig = px.bar(
            plot_df,
            x=cat_col,
            y="Value",
            text_auto=".3s" if plot_df["Value"].dtype.kind == "f" else True,
            color_discrete_sequence=[PALETTE[0]],
        )
        fig = _apply_plotly_theme(fig, title)
        fig.update_yaxes(title_text=y_label)

    fig.update_traces(textposition="outside", cliponaxis=False)

    # Matplotlib static PNG
    fig_h = max(4.6, 0.34 * len(plot_df) + 1.4) if use_horizontal else 4.8
    mpl_fig, ax = plt.subplots(figsize=(8.6, fig_h))
    labels = [_truncate_label(v, 28) for v in plot_df[cat_col].tolist()]
    vals = plot_df["Value"].tolist()
    if use_horizontal:
        y_pos = np.arange(len(labels))
        ax.barh(y_pos, vals[::-1], color=PALETTE[0], height=0.68)
        ax.set_yticks(y_pos)
        ax.set_yticklabels(labels[::-1], fontsize=8.5)
        ax.grid(axis="x", color="#E2E8F0", linewidth=0.7)
        ax.grid(axis="y", visible=False)
        _style_mpl_ax(ax, title, xlabel=y_label)
    else:
        x_pos = np.arange(len(labels))
        ax.bar(x_pos, vals, color=PALETTE[0], width=0.65)
        ax.set_xticks(x_pos)
        ax.set_xticklabels(labels, rotation=28, ha="right", fontsize=8.5)
        _style_mpl_ax(ax, title, ylabel=y_label)
    png_bytes = _fig_to_png_bytes(mpl_fig)

    return fig, png_bytes, {"type": "Bar Chart", "title": title, "categories": len(plot_df)}


# 3. Pie Chart
def build_pie_chart(
    df: pd.DataFrame,
    cat_col: str,
    metric_col: str | None = None,
    agg_func: str = "count",
    top_n: int = 8,
) -> tuple[go.Figure, bytes, dict[str, Any]]:
    """Build an interactive Pie/Donut Chart with top-N + 'Other' grouping."""
    if agg_func == "count" or not metric_col:
        series = df[cat_col].fillna("Missing").astype(str).value_counts()
        title = f"Composition of {cat_col} (Top {top_n})"
    else:
        tmp = pd.DataFrame(
            {
                cat_col: df[cat_col].fillna("Missing").astype(str),
                metric_col: pd.to_numeric(df[metric_col], errors="coerce"),
            }
        ).dropna(subset=[metric_col])
        if tmp.empty:
            raise ValueError(f"No numeric values available in '{metric_col}'.")
        if (tmp[metric_col] < 0).any():
            raise ValueError("Pie charts require non-negative values. Choose a different metric or use Bar Chart.")
        series = tmp.groupby(cat_col, observed=True)[metric_col].agg(agg_func).sort_values(ascending=False)
        title = f"{agg_func.title()}({metric_col}) Share by {cat_col}"

    if series.empty:
        raise ValueError(f"Column '{cat_col}' has no data to display.")

    if len(series) > top_n:
        top_part = series.iloc[:top_n]
        other_sum = float(series.iloc[top_n:].sum())
        plot_df = pd.DataFrame(
            {
                "Category": list(top_part.index.astype(str)) + ["Other"],
                "Value": list(top_part.values.astype(float)) + [other_sum],
            }
        )
    else:
        plot_df = pd.DataFrame({"Category": series.index.astype(str), "Value": series.values.astype(float)})

    fig = px.pie(
        plot_df,
        names="Category",
        values="Value",
        hole=0.40,
        color_discrete_sequence=PALETTE,
    )
    fig.update_traces(textposition="inside", textinfo="percent+label")
    fig = _apply_plotly_theme(fig, title)

    mpl_fig, ax = plt.subplots(figsize=(8.0, 5.0))
    colors = [PALETTE[i % len(PALETTE)] for i in range(len(plot_df))]
    wedges, _, autotexts = ax.pie(
        plot_df["Value"],
        labels=None,
        autopct=lambda pct: f"{pct:.1f}%" if pct >= 3.5 else "",
        startangle=90,
        colors=colors,
        wedgeprops=dict(width=0.60, edgecolor="white", linewidth=1.2),
        pctdistance=0.72,
    )
    for t in autotexts:
        t.set_fontsize(8)
        t.set_color("white")
        t.set_fontweight("bold")
    ax.legend(
        wedges,
        [_truncate_label(c, 22) for c in plot_df["Category"]],
        title=cat_col,
        loc="center left",
        bbox_to_anchor=(1.0, 0.5),
        frameon=False,
        fontsize=8.5,
    )
    ax.set_title(title, fontsize=13, fontweight="bold", color="#0F172A", pad=10)
    png_bytes = _fig_to_png_bytes(mpl_fig)

    return fig, png_bytes, {"type": "Pie Chart", "title": title, "slices": len(plot_df)}


# 4. Box Plot
def build_box_plot(
    df: pd.DataFrame,
    num_col: str,
    group_col: str | None = None,
    max_groups: int = 12,
) -> tuple[go.Figure, bytes, dict[str, Any]]:
    """Build an interactive Box Plot optionally grouped by a categorical column."""
    cols = [num_col] + ([group_col] if group_col else [])
    work = df[cols].copy()
    work[num_col] = pd.to_numeric(work[num_col], errors="coerce")
    work = work.dropna(subset=[num_col])
    if work.empty:
        raise ValueError(f"Column '{num_col}' contains no numeric values to plot.")

    note = ""
    if group_col:
        work[group_col] = work[group_col].fillna("Missing").astype(str)
        top_groups = work[group_col].value_counts().head(max_groups).index
        if work[group_col].nunique() > max_groups:
            note = f" (Top {max_groups} groups)"
            work = work[work[group_col].isin(top_groups)]

    title = f"Box Plot of {num_col}" + (f" by {group_col}{note}" if group_col else "")
    fig = px.box(
        work,
        x=group_col if group_col else None,
        y=num_col,
        color=group_col if group_col else None,
        points="outliers",
        color_discrete_sequence=PALETTE,
    )
    fig = _apply_plotly_theme(fig, title)
    if group_col:
        fig.update_layout(showlegend=False)

    mpl_fig, ax = plt.subplots(figsize=(8.6, 4.9))
    if group_col:
        order = work[group_col].value_counts().index.tolist()
        data = [work.loc[work[group_col] == g, num_col].values for g in order]
        bp = ax.boxplot(data, patch_artist=True, widths=0.55)
        for idx, box in enumerate(bp["boxes"]):
            box.set_facecolor(PALETTE[idx % len(PALETTE)])
            box.set_alpha(0.75)
            box.set_edgecolor("#1E293B")
        ax.set_xticklabels([_truncate_label(g, 16) for g in order], rotation=28, ha="right", fontsize=8.5)
        _style_mpl_ax(ax, title, xlabel=group_col, ylabel=num_col)
    else:
        bp = ax.boxplot([work[num_col].values], patch_artist=True, widths=0.35)
        bp["boxes"][0].set_facecolor(PALETTE[0])
        bp["boxes"][0].set_alpha(0.75)
        ax.set_xticklabels([num_col], fontsize=9.5)
        _style_mpl_ax(ax, title, ylabel=num_col)
    png_bytes = _fig_to_png_bytes(mpl_fig)

    return fig, png_bytes, {"type": "Box Plot", "title": title, "rows_used": len(work)}


# 5. Scatter Plot
def build_scatter_plot(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    color_col: str | None = None,
    size_col: str | None = None,
) -> tuple[go.Figure, bytes, dict[str, Any]]:
    """Build an interactive Scatter Plot with optional color and size dimensions."""
    cols = list(dict.fromkeys([x_col, y_col] + ([color_col] if color_col else []) + ([size_col] if size_col else [])))
    work = df[cols].copy()
    work[x_col] = pd.to_numeric(work[x_col], errors="coerce")
    work[y_col] = pd.to_numeric(work[y_col], errors="coerce")
    if size_col:
        work[size_col] = pd.to_numeric(work[size_col], errors="coerce")
        work = work.dropna(subset=[size_col])
        # Plotly requires non-negative sizes
        if (work[size_col] < 0).any():
            work[size_col] = work[size_col].clip(lower=0)
    work = work.dropna(subset=[x_col, y_col])
    if work.empty:
        raise ValueError("Not enough valid numeric pairs to plot.")

    sampled = False
    if len(work) > MAX_SCATTER_POINTS:
        work = work.sample(n=MAX_SCATTER_POINTS, random_state=42)
        sampled = True

    title = f"{y_col} vs. {x_col}" + (" (Sampled 15k pts)" if sampled else "")
    fig = px.scatter(
        work,
        x=x_col,
        y=y_col,
        color=color_col,
        size=size_col,
        opacity=0.72,
        color_discrete_sequence=PALETTE,
    )
    fig = _apply_plotly_theme(fig, title)

    mpl_fig, ax = plt.subplots(figsize=(8.6, 5.0))
    sizes = 28
    if size_col:
        s_vals = work[size_col].astype(float)
        denom = float(s_vals.max() - s_vals.min())
        sizes = 16 + 120 * ((s_vals - float(s_vals.min())) / denom) if denom > 0 else 36

    if color_col and not pd.api.types.is_numeric_dtype(work[color_col].dtype):
        groups = work[color_col].fillna("Missing").astype(str)
        for idx, g_name in enumerate(groups.value_counts().head(8).index):
            m = groups == g_name
            sz = sizes[m] if isinstance(sizes, pd.Series) else sizes
            ax.scatter(
                work.loc[m, x_col],
                work.loc[m, y_col],
                s=sz,
                alpha=0.65,
                color=PALETTE[idx % len(PALETTE)],
                label=_truncate_label(g_name, 16),
                edgecolors="white",
                linewidths=0.3,
            )
        ax.legend(frameon=False, fontsize=8, loc="best")
    elif color_col and pd.api.types.is_numeric_dtype(work[color_col].dtype):
        sc = ax.scatter(
            work[x_col],
            work[y_col],
            c=work[color_col],
            s=sizes,
            alpha=0.7,
            cmap="viridis",
            edgecolors="white",
            linewidths=0.25,
        )
        cbar = mpl_fig.colorbar(sc, ax=ax)
        cbar.set_label(color_col, fontsize=8.5)
    else:
        ax.scatter(work[x_col], work[y_col], s=sizes, alpha=0.65, color=PALETTE[0], edgecolors="white", linewidths=0.3)

    _style_mpl_ax(ax, title, xlabel=x_col, ylabel=y_col)
    ax.grid(axis="x", color="#E2E8F0", linewidth=0.7, alpha=0.8)
    png_bytes = _fig_to_png_bytes(mpl_fig)

    return fig, png_bytes, {"type": "Scatter Plot", "title": title, "rows_used": len(work), "sampled": sampled}


# 6. Line Chart
def build_line_chart(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    agg_func: str = "mean",
    color_col: str | None = None,
) -> tuple[go.Figure, bytes, dict[str, Any]]:
    """Build an ordered Line Chart with optional aggregation and grouping."""
    cols = list(dict.fromkeys([x_col, y_col] + ([color_col] if color_col else [])))
    work = df[cols].copy()
    work[y_col] = pd.to_numeric(work[y_col], errors="coerce")
    work = work.dropna(subset=[x_col, y_col])
    if work.empty:
        raise ValueError("Not enough valid data to render line chart.")

    if color_col:
        work[color_col] = work[color_col].fillna("Missing").astype(str)
        top_g = work[color_col].value_counts().head(8).index
        work = work[work[color_col].isin(top_g)]

    group_keys = [x_col] + ([color_col] if color_col else [])
    if agg_func != "none":
        plot_df = work.groupby(group_keys, observed=True)[y_col].agg(agg_func).reset_index()
        y_title = f"{agg_func.title()}({y_col})"
    else:
        plot_df = work
        y_title = y_col

    plot_df = plot_df.sort_values(x_col)
    # Limit categorical x points if enormous
    if not pd.api.types.is_numeric_dtype(plot_df[x_col].dtype) and not pd.api.types.is_datetime64_any_dtype(plot_df[x_col].dtype):
        if plot_df[x_col].nunique() > 60:
            keep_x = plot_df[x_col].unique()[:60]
            plot_df = plot_df[plot_df[x_col].isin(keep_x)]

    title = f"{y_title} over {x_col}" + (f" by {color_col}" if color_col else "")
    fig = px.line(
        plot_df,
        x=x_col,
        y=y_col,
        color=color_col,
        markers=len(plot_df) <= 60,
        color_discrete_sequence=PALETTE,
    )
    fig = _apply_plotly_theme(fig, title)
    fig.update_yaxes(title_text=y_title)

    mpl_fig, ax = plt.subplots(figsize=(8.6, 4.8))
    if color_col:
        for idx, (g_name, g_df) in enumerate(plot_df.groupby(color_col, observed=True)):
            g_sorted = g_df.sort_values(x_col)
            ax.plot(
                g_sorted[x_col],
                g_sorted[y_col],
                label=_truncate_label(g_name, 16),
                color=PALETTE[idx % len(PALETTE)],
                linewidth=2.0,
                marker="o" if len(g_sorted) <= 40 else None,
                markersize=4,
            )
        ax.legend(frameon=False, fontsize=8)
    else:
        ax.plot(
            plot_df[x_col],
            plot_df[y_col],
            color=PALETTE[0],
            linewidth=2.2,
            marker="o" if len(plot_df) <= 40 else None,
            markersize=4,
        )
    if plot_df[x_col].nunique() > 6 and not pd.api.types.is_numeric_dtype(plot_df[x_col].dtype):
        plt.setp(ax.get_xticklabels(), rotation=30, ha="right", fontsize=8)
    _style_mpl_ax(ax, title, xlabel=x_col, ylabel=y_title)
    png_bytes = _fig_to_png_bytes(mpl_fig)

    return fig, png_bytes, {"type": "Line Chart", "title": title, "points": len(plot_df)}


# 7. Correlation Heatmap
def build_correlation_heatmap(
    df: pd.DataFrame,
    numeric_cols: list[str],
    method: str = "pearson",
) -> tuple[go.Figure, bytes, dict[str, Any]]:
    """Build an annotated Correlation Heatmap for selected numeric columns."""
    cols = [c for c in numeric_cols if c in df.columns]
    if len(cols) < 2:
        raise ValueError("Select at least 2 numeric columns to build a correlation heatmap.")

    num_df = df[cols].apply(pd.to_numeric, errors="coerce")
    valid_cols = [c for c in num_df.columns if num_df[c].dropna().nunique() > 1]
    if len(valid_cols) < 2:
        raise ValueError("Need at least 2 non-constant numeric columns to compute correlations.")

    corr = num_df[valid_cols].corr(method=method).round(2)
    title = f"{method.title()} Correlation Heatmap ({len(valid_cols)} features)"

    fig = go.Figure(
        data=go.Heatmap(
            z=corr.values,
            x=list(corr.columns),
            y=list(corr.index),
            zmin=-1,
            zmax=1,
            colorscale="RdBu_r",
            text=corr.values,
            texttemplate="%{text:.2f}" if len(valid_cols) <= 15 else None,
            textfont={"size": 10},
            colorbar=dict(title="r"),
            hovertemplate="%{y} × %{x}: <b>%{z:.3f}</b><extra></extra>",
        )
    )
    h = max(460, min(800, 38 * len(valid_cols) + 180))
    fig = _apply_plotly_theme(fig, title, height=h)
    fig.update_yaxes(autorange="reversed")

    size = max(5.6, min(11.0, 0.58 * len(valid_cols) + 2.8))
    mpl_fig, ax = plt.subplots(figsize=(size + 1.2, size))
    sns.heatmap(
        corr,
        annot=len(valid_cols) <= 14,
        fmt=".2f",
        cmap="RdBu_r",
        vmin=-1,
        vmax=1,
        center=0,
        square=True,
        linewidths=0.5,
        linecolor="white",
        cbar_kws={"shrink": 0.8},
        annot_kws={"size": 8},
        ax=ax,
    )
    ax.set_title(title, fontsize=12.5, fontweight="bold", color="#0F172A", pad=12)
    ax.tick_params(axis="x", rotation=35, labelsize=8.5)
    ax.tick_params(axis="y", rotation=0, labelsize=8.5)
    png_bytes = _fig_to_png_bytes(mpl_fig)

    return fig, png_bytes, {"type": "Correlation Heatmap", "title": title, "features": len(valid_cols)}
