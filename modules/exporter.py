"""Export utilities: CSV, Excel, ZIP chart bundles, Markdown, HTML, and pure-Python PDF reports."""

from __future__ import annotations

import base64
import html
import io
import zipfile
from datetime import datetime
from typing import Any

import pandas as pd
from fpdf import FPDF
from PIL import Image

from modules.visualizer import sanitize_filename


def dataframe_to_csv_bytes(df: pd.DataFrame) -> bytes:
    """Serialize a DataFrame to UTF-8-SIG CSV bytes (Excel-friendly on Windows)."""
    return df.to_csv(index=False).encode("utf-8-sig")


def _prepare_excel_df(df: pd.DataFrame) -> pd.DataFrame:
    """Ensure timezone-aware datetimes and oversized columns don't break openpyxl export."""
    out = df.copy()
    for col in out.columns:
        if pd.api.types.is_datetime64_any_dtype(out[col].dtype):
            if getattr(out[col].dt, "tz", None) is not None:
                out[col] = out[col].dt.tz_convert(None)
    return out


def dataframe_to_excel_bytes(
    df: pd.DataFrame,
    sheet_name: str = "Data",
    extra_sheets: dict[str, pd.DataFrame] | None = None,
) -> bytes:
    """Serialize a DataFrame (and optional extra sheets) to .xlsx bytes."""
    if len(df) > 1_048_575:
        raise ValueError("Dataset exceeds Excel's maximum row limit (1,048,576 rows). Export as CSV instead.")

    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        _prepare_excel_df(df).to_excel(writer, sheet_name=sheet_name[:31], index=False)
        if extra_sheets:
            used_names = {sheet_name[:31]}
            for name, sub_df in extra_sheets.items():
                if sub_df is None or sub_df.empty:
                    continue
                safe = name[:31]
                counter = 1
                while safe in used_names:
                    suffix = f"_{counter}"
                    safe = f"{name[: 31 - len(suffix)]}{suffix}"
                    counter += 1
                used_names.add(safe)
                _prepare_excel_df(sub_df).to_excel(writer, sheet_name=safe, index=False)
    buf.seek(0)
    return buf.getvalue()


def build_charts_zip_bytes(saved_charts: dict[str, dict[str, Any]]) -> bytes:
    """Bundle all saved PNG chart bytes into a single downloadable ZIP archive."""
    buf = io.BytesIO()
    used_names: set[str] = set()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, (_, chart) in enumerate(saved_charts.items(), start=1):
            png = chart.get("png_bytes")
            if not png:
                continue
            stem = sanitize_filename(f"{idx:02d}_{chart.get('title', 'chart')}")
            fname = f"{stem}.png"
            counter = 1
            while fname in used_names:
                fname = f"{stem}_{counter}.png"
                counter += 1
            used_names.add(fname)
            zf.writestr(fname, png)
    buf.seek(0)
    return buf.getvalue()


def _pdf_safe(text: Any, max_len: int | None = None) -> str:
    """Normalize text to Latin-1 safe characters for built-in fpdf2 core fonts."""
    s = "" if text is None else str(text)
    replacements = {
        "\u2014": "-",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "*",
        "\u2026": "...",
        "\u00a0": " ",
        "\u00d7": "x",
        "\u2192": "->",
        "\u2265": ">=",
        "\u2264": "<=",
    }
    for src, dst in replacements.items():
        s = s.replace(src, dst)
    s = s.encode("latin-1", errors="replace").decode("latin-1")
    if max_len is not None and len(s) > max_len:
        s = s[: max_len - 3] + "..."
    return s


def _df_to_markdown_table(df: pd.DataFrame, max_rows: int = 25) -> str:
    """Format a DataFrame as a GitHub-Flavored Markdown table without external deps."""
    if df is None or df.empty:
        return "_No data available._"
    sub = df.head(max_rows)
    headers = [str(c).replace("|", "\\|") for c in sub.columns]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for row in sub.itertuples(index=False, name=None):
        cells = []
        for v in row:
            if pd.isna(v):
                cells.append("")
            elif isinstance(v, float):
                cells.append(f"{v:.4g}")
            else:
                cells.append(str(v).replace("\n", " ").replace("|", "\\|"))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def build_markdown_report(
    dataset_name: str,
    df: pd.DataFrame,
    raw_shape: tuple[int, int],
    quality_report: dict[str, Any],
    cleaning_log: list[dict[str, Any]],
    desc_stats: pd.DataFrame,
    top_corr_pairs: pd.DataFrame,
    saved_charts: dict[str, dict[str, Any]],
) -> str:
    """Generate a structured Markdown Data Analysis & Quality Report."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    miss = quality_report["missing"]
    lines: list[str] = [
        f"# Data Analysis & Quality Report: {dataset_name}",
        f"*Generated by AutoData Studio on {now}*",
        "",
        "## 1. Dataset Overview",
        f"- **Original Dimensions:** {raw_shape[0]:,} rows × {raw_shape[1]:,} columns",
        f"- **Current Dimensions:** {df.shape[0]:,} rows × {df.shape[1]:,} columns",
        f"- **Data Quality Score:** **{quality_report['quality_score']:.1f} / 100**",
        f"- **True Empty / NaN Cells:** {miss['true_empty_cells']:,}",
        f"- **Placeholder Missing Markers:** {miss['placeholder_cells']:,}",
        f"- **Exact Duplicate Rows:** {quality_report['exact_duplicate_rows']:,}",
        f"- **High-Sparsity Rows:** {quality_report['high_sparsity_count']:,}",
        f"- **IQR Outliers Detected:** {quality_report['total_outliers']:,}",
        "",
        "## 2. Automatic Data Quality Findings",
    ]

    for issue in quality_report["issues_summary"]:
        lines.append(
            f"- **[{issue['severity']}] {issue['category']}** ({issue['count_label']}): {issue['description']}"
        )

    lines.append("")
    lines.append("## 3. Cleaning Audit Log")
    if cleaning_log:
        lines.append("| # | Time | Action | Columns | Impact | Details |")
        lines.append("|---|---|---|---|---|---|")
        for i, entry in enumerate(cleaning_log, start=1):
            lines.append(
                f"| {i} | {entry['timestamp']} | {entry['action']} | {entry['columns']} | "
                f"{entry.get('metric_note', '')} | {entry['details']} |"
            )
    else:
        lines.append("_No cleaning operations were applied to the active dataset._")

    lines.append("")
    lines.append("## 4. Descriptive Statistics (Numeric Columns)")
    if not desc_stats.empty:
        lines.append(_df_to_markdown_table(desc_stats, max_rows=30))
    else:
        lines.append("_No numeric columns available for descriptive statistics._")

    lines.append("")
    lines.append("## 5. Strongest Correlations")
    if not top_corr_pairs.empty:
        lines.append(_df_to_markdown_table(top_corr_pairs, max_rows=15))
    else:
        lines.append("_Not enough numeric columns to compute correlations._")

    if saved_charts:
        lines.append("")
        lines.append("## 6. Saved Visualizations")
        for i, chart in enumerate(saved_charts.values(), start=1):
            lines.append(f"{i}. **{chart.get('title', 'Chart')}** ({chart.get('type', 'Chart')})")

    return "\n".join(lines) + "\n"


def _df_to_html_table(df: pd.DataFrame, max_rows: int = 25) -> str:
    if df is None or df.empty:
        return "<p class='muted'>No records to display.</p>"
    return df.head(max_rows).to_html(index=False, border=0, classes="data-table")


def build_html_report(
    dataset_name: str,
    df: pd.DataFrame,
    raw_shape: tuple[int, int],
    quality_report: dict[str, Any],
    cleaning_log: list[dict[str, Any]],
    desc_stats: pd.DataFrame,
    top_corr_pairs: pd.DataFrame,
    saved_charts: dict[str, dict[str, Any]],
) -> bytes:
    """Generate a clean, self-contained HTML report with embedded base64 PNG charts."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    miss = quality_report["missing"]
    score = quality_report["quality_score"]

    issues_html = "".join(
        f"<li><span class='badge badge-{html.escape(i['severity'].lower())}'>{html.escape(i['severity'])}</span> "
        f"<strong>{html.escape(i['category'])}</strong> ({html.escape(i['count_label'])}): "
        f"{html.escape(i['description'])}</li>"
        for i in quality_report["issues_summary"]
    )

    log_df = pd.DataFrame(cleaning_log) if cleaning_log else pd.DataFrame()
    if not log_df.empty:
        keep = [c for c in ("timestamp", "action", "columns", "metric_note", "details") if c in log_df.columns]
        log_df = log_df[keep].rename(
            columns={
                "timestamp": "Time",
                "action": "Action",
                "columns": "Columns",
                "metric_note": "Impact",
                "details": "Details",
            }
        )

    charts_html = ""
    if saved_charts:
        blocks = []
        for chart in saved_charts.values():
            png = chart.get("png_bytes")
            if not png:
                continue
            b64 = base64.b64encode(png).decode("ascii")
            title = html.escape(chart.get("title", "Saved Chart"))
            ctype = html.escape(chart.get("type", "Chart"))
            blocks.append(
                f"<div class='chart-card'><div class='chart-meta'>{ctype}</div>"
                f"<h3>{title}</h3><img src='data:image/png;base64,{b64}' alt='{title}' /></div>"
            )
        charts_html = "".join(blocks)
    else:
        charts_html = "<p class='muted'>No charts were saved to the report.</p>"

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>AutoData Studio Report - {html.escape(dataset_name)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #0f172a; background: #f8fafc; margin: 0; padding: 32px; line-height: 1.5; }}
  .container {{ max-width: 1080px; margin: 0 auto; background: #ffffff; padding: 36px 42px; border-radius: 14px; border: 1px solid #e2e8f0; }}
  .header {{ border-bottom: 2px solid #0f172a; padding-bottom: 16px; margin-bottom: 24px; display: flex; justify-content: space-between; align-items: flex-end; }}
  h1 {{ margin: 0; font-size: 24px; }}
  h2 {{ font-size: 17px; margin-top: 28px; margin-bottom: 10px; padding-bottom: 6px; border-bottom: 1px solid #e2e8f0; color: #1e293b; }}
  .muted {{ color: #64748b; font-size: 13px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin: 18px 0 24px; }}
  .kpi {{ border: 1px solid #e2e8f0; border-radius: 10px; padding: 14px 16px; background: #f8fafc; }}
  .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: .05em; color: #64748b; font-weight: 600; }}
  .kpi-val {{ font-size: 22px; font-weight: 700; margin-top: 4px; color: #0f172a; }}
  ul.issues {{ list-style: none; padding: 0; }}
  ul.issues li {{ padding: 8px 10px; border: 1px solid #e2e8f0; border-radius: 8px; margin-bottom: 6px; font-size: 13px; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; margin-right: 6px; background: #e2e8f0; color: #334155; }}
  .badge-high {{ background: #fee2e2; color: #b91c1c; }}
  .badge-medium {{ background: #fef3c7; color: #b45309; }}
  .badge-low {{ background: #dbeafe; color: #1d4ed8; }}
  .badge-clean {{ background: #d1fae5; color: #047857; }}
  .table-wrap {{ overflow-x: auto; }}
  table.data-table {{ width: 100%; border-collapse: collapse; font-size: 12px; margin-top: 8px; }}
  table.data-table th {{ background: #0f172a; color: #f8fafc; padding: 8px 10px; text-align: left; font-weight: 600; }}
  table.data-table td {{ padding: 7px 10px; border-bottom: 1px solid #e2e8f0; }}
  table.data-table tr:nth-child(even) td {{ background: #f8fafc; }}
  .chart-card {{ border: 1px solid #e2e8f0; border-radius: 10px; padding: 16px; margin-bottom: 18px; page-break-inside: avoid; }}
  .chart-card img {{ max-width: 100%; height: auto; display: block; margin-top: 8px; }}
  .chart-meta {{ font-size: 11px; text-transform: uppercase; color: #2563eb; font-weight: 600; letter-spacing: .04em; }}
  .chart-card h3 {{ margin: 4px 0 6px; font-size: 15px; }}
</style>
</head>
<body>
<div class="container">
  <div class="header">
    <div>
      <h1>Data Analysis &amp; Quality Report</h1>
      <div class="muted">Dataset: <strong>{html.escape(dataset_name)}</strong> · Original: {raw_shape[0]:,} × {raw_shape[1]:,}</div>
    </div>
    <div class="muted">Generated {now}</div>
  </div>

  <div class="kpi-grid">
    <div class="kpi"><div class="kpi-label">Quality Score</div><div class="kpi-val">{score:.1f}/100</div></div>
    <div class="kpi"><div class="kpi-label">Current Rows</div><div class="kpi-val">{df.shape[0]:,}</div></div>
    <div class="kpi"><div class="kpi-label">Columns</div><div class="kpi-val">{df.shape[1]:,}</div></div>
    <div class="kpi"><div class="kpi-label">Missing (Total)</div><div class="kpi-val">{miss['combined_missing_pct']:.1f}%</div></div>
  </div>

  <h2>1. Automatic Data Quality Findings</h2>
  <ul class="issues">{issues_html}</ul>

  <h2>2. Cleaning Audit Log</h2>
  <div class="table-wrap">{_df_to_html_table(log_df, max_rows=100)}</div>

  <h2>3. Descriptive Statistics</h2>
  <div class="table-wrap">{_df_to_html_table(desc_stats, max_rows=40)}</div>

  <h2>4. Top Correlation Findings</h2>
  <div class="table-wrap">{_df_to_html_table(top_corr_pairs, max_rows=20)}</div>

  <h2>5. Saved Visualizations</h2>
  {charts_html}
</div>
</body>
</html>"""
    return html_doc.encode("utf-8")


class _AnalysisPDF(FPDF):
    def __init__(self, dataset_name: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.dataset_name = _pdf_safe(dataset_name, 55)
        self.set_auto_page_break(auto=True, margin=16)

    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(100, 116, 139)
        self.cell(0, 6, f"AutoData Studio Report  |  {self.dataset_name}", align="L")
        self.cell(0, 6, f"Page {self.page_no()}", align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(226, 232, 240)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(4)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", "", 7.5)
        self.set_text_color(148, 163, 184)
        self.cell(0, 6, "Generated by AutoData Studio (Pure Python PDF Engine)", align="C")


def _pdf_section_title(pdf: FPDF, title: str) -> None:
    if pdf.get_y() > 250:
        pdf.add_page()
    pdf.ln(3)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(15, 23, 42)
    pdf.cell(0, 7.5, _pdf_safe(title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(37, 99, 235)
    pdf.set_line_width(0.5)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + 36, pdf.get_y())
    pdf.set_line_width(0.2)
    pdf.ln(3)


def _pdf_draw_table(pdf: FPDF, headers: list[str], rows: list[list[str]], col_widths: list[float]) -> None:
    if not rows:
        return
    row_h = 6.2
    # Header row
    pdf.set_fill_color(15, 23, 42)
    pdf.set_text_color(248, 250, 252)
    pdf.set_font("Helvetica", "B", 7.8)
    for hdr, w in zip(headers, col_widths):
        pdf.cell(w, row_h + 0.5, _pdf_safe(hdr, max(4, int(w / 1.8))), border=0, fill=True, align="L")
    pdf.ln()

    pdf.set_font("Helvetica", "", 7.4)
    pdf.set_text_color(30, 41, 59)
    for r_idx, row in enumerate(rows):
        if pdf.get_y() > 270:
            pdf.add_page()
            pdf.set_fill_color(15, 23, 42)
            pdf.set_text_color(248, 250, 252)
            pdf.set_font("Helvetica", "B", 7.8)
            for hdr, w in zip(headers, col_widths):
                pdf.cell(w, row_h + 0.5, _pdf_safe(hdr, max(4, int(w / 1.8))), border=0, fill=True, align="L")
            pdf.ln()
            pdf.set_font("Helvetica", "", 7.4)
            pdf.set_text_color(30, 41, 59)

        fill = (r_idx % 2) == 1
        pdf.set_fill_color(248, 250, 252)
        for val, w in zip(row, col_widths):
            max_chars = max(4, int(w / 1.65))
            pdf.cell(w, row_h, _pdf_safe(val, max_chars), border="B", fill=fill, align="L")
        pdf.ln()
    pdf.ln(2)


def build_pdf_report(
    dataset_name: str,
    df: pd.DataFrame,
    raw_shape: tuple[int, int],
    quality_report: dict[str, Any],
    cleaning_log: list[dict[str, Any]],
    desc_stats: pd.DataFrame,
    top_corr_pairs: pd.DataFrame,
    saved_charts: dict[str, dict[str, Any]],
) -> bytes:
    """Generate a clean, Windows-safe PDF report using pure-Python fpdf2."""
    pdf = _AnalysisPDF(dataset_name)
    pdf.set_margins(14, 14, 14)
    usable_w = pdf.w - pdf.l_margin - pdf.r_margin
    pdf.add_page()

    # Cover Banner
    pdf.set_fill_color(15, 23, 42)
    pdf.rect(pdf.l_margin, 14, usable_w, 28, style="F")
    pdf.set_xy(pdf.l_margin + 6, 18)
    pdf.set_font("Helvetica", "B", 18)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 9, "Automated Data Analysis & Quality Report", new_x="LMARGIN", new_y="NEXT")
    pdf.set_x(pdf.l_margin + 6)
    pdf.set_font("Helvetica", "", 9.5)
    pdf.set_text_color(203, 213, 225)
    gen_ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    pdf.cell(0, 6, _pdf_safe(f"Dataset: {dataset_name}  |  Generated: {gen_ts}"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(48)

    # KPI Summary Strip
    miss = quality_report["missing"]
    kpis = [
        ("Quality Score", f"{quality_report['quality_score']:.1f} / 100"),
        ("Current Shape", f"{df.shape[0]:,} x {df.shape[1]:,}"),
        ("Original Shape", f"{raw_shape[0]:,} x {raw_shape[1]:,}"),
        ("Missing (Total)", f"{miss['combined_missing_pct']:.1f}%"),
    ]
    card_gap = 4.0
    card_w = (usable_w - card_gap * 3) / 4.0
    start_y = pdf.get_y()
    for i, (label, val) in enumerate(kpis):
        x = pdf.l_margin + i * (card_w + card_gap)
        pdf.set_fill_color(248, 250, 252)
        pdf.set_draw_color(203, 213, 225)
        pdf.rect(x, start_y, card_w, 17, style="DF")
        pdf.set_xy(x + 3, start_y + 2.5)
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(card_w - 6, 4.5, _pdf_safe(label.upper()), align="L")
        pdf.set_xy(x + 3, start_y + 7.5)
        pdf.set_font("Helvetica", "B", 11.5)
        pdf.set_text_color(15, 23, 42)
        pdf.cell(card_w - 6, 6.5, _pdf_safe(val), align="L")
    pdf.set_y(start_y + 22)

    # Section 1: Data Quality Report
    _pdf_section_title(pdf, "1. Automatic Data Quality Report")
    pdf.set_font("Helvetica", "", 8.8)
    pdf.set_text_color(51, 65, 85)
    summary_line = (
        f"True Empty/NaN: {miss['true_empty_cells']:,}  |  "
        f"Placeholder Markers: {miss['placeholder_cells']:,}  |  "
        f"Exact Duplicates: {quality_report['exact_duplicate_rows']:,}  |  "
        f"High-Sparsity Rows: {quality_report['high_sparsity_count']:,}  |  "
        f"IQR Outliers: {quality_report['total_outliers']:,}"
    )
    pdf.multi_cell(usable_w, 5.5, _pdf_safe(summary_line))
    pdf.ln(1.5)

    issue_rows = [
        [it["severity"], it["category"], it["count_label"], it["description"]]
        for it in quality_report["issues_summary"]
    ]
    _pdf_draw_table(
        pdf,
        ["Severity", "Category", "Count", "Summary"],
        issue_rows,
        [18, 46, 26, usable_w - 90],
    )

    # Section 2: Cleaning Audit Log
    _pdf_section_title(pdf, "2. Applied Cleaning Audit Log")
    if cleaning_log:
        log_rows = [
            [
                str(i),
                str(e.get("timestamp", "")),
                str(e.get("action", "")),
                str(e.get("metric_note", "")),
                str(e.get("details", "")),
            ]
            for i, e in enumerate(cleaning_log, start=1)
        ]
        _pdf_draw_table(
            pdf,
            ["#", "Time", "Action", "Impact", "Details"],
            log_rows,
            [9, 17, 42, 28, usable_w - 96],
        )
    else:
        pdf.set_font("Helvetica", "I", 8.8)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(0, 6, "No cleaning operations have been applied to the active dataset.", new_x="LMARGIN", new_y="NEXT")

    # Section 3: Descriptive Statistics
    _pdf_section_title(pdf, "3. Descriptive Statistics Summary")
    if not desc_stats.empty:
        ds_cols = ["Column", "Count", "Mean", "Median", "Std Dev", "Min", "Max", "Skewness"]
        ds_cols = [c for c in ds_cols if c in desc_stats.columns]
        col_w = [40.0] + [(usable_w - 40.0) / max(len(ds_cols) - 1, 1)] * (len(ds_cols) - 1)
        ds_rows = [
            [
                f"{val:.3g}" if isinstance(val, float) and pd.notna(val) else ("" if pd.isna(val) else str(val))
                for val in row
            ]
            for row in desc_stats[ds_cols].head(25).itertuples(index=False, name=None)
        ]
        _pdf_draw_table(pdf, ds_cols, ds_rows, col_w)
    else:
        pdf.set_font("Helvetica", "I", 8.8)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(0, 6, "No numeric columns available in this dataset.", new_x="LMARGIN", new_y="NEXT")

    # Section 4: Top Correlations
    _pdf_section_title(pdf, "4. Key Correlation Findings")
    if not top_corr_pairs.empty:
        corr_rows = [
            [
                str(r["Feature A"]),
                str(r["Feature B"]),
                f"{r['Correlation']:.3f}",
                str(r["Direction"]),
                str(r["Strength"]),
            ]
            for _, r in top_corr_pairs.head(15).iterrows()
        ]
        _pdf_draw_table(
            pdf,
            ["Feature A", "Feature B", "r", "Direction", "Strength"],
            corr_rows,
            [52, 52, 18, 28, usable_w - 150],
        )
    else:
        pdf.set_font("Helvetica", "I", 8.8)
        pdf.set_text_color(100, 116, 139)
        pdf.cell(0, 6, "Insufficient numeric columns to compute correlations.", new_x="LMARGIN", new_y="NEXT")

    # Section 5: Embedded Saved Charts
    if saved_charts:
        pdf.add_page()
        _pdf_section_title(pdf, "5. Saved Visualizations")
        for idx, chart in enumerate(saved_charts.values(), start=1):
            png_bytes = chart.get("png_bytes")
            if not png_bytes:
                continue
            try:
                img = Image.open(io.BytesIO(png_bytes))
                img_w_px, img_h_px = img.size
                aspect = img_h_px / max(img_w_px, 1)
                render_w = min(usable_w, 174.0)
                render_h = render_w * aspect
                if render_h > 105.0:
                    render_h = 105.0
                    render_w = render_h / max(aspect, 0.01)

                if pdf.get_y() + render_h + 16 > 280:
                    pdf.add_page()

                pdf.set_font("Helvetica", "B", 9.5)
                pdf.set_text_color(15, 23, 42)
                caption = f"{idx}. {chart.get('title', 'Chart')} ({chart.get('type', 'Visualization')})"
                pdf.cell(0, 6, _pdf_safe(caption, 95), new_x="LMARGIN", new_y="NEXT")
                x_pos = pdf.l_margin + (usable_w - render_w) / 2.0
                pdf.image(io.BytesIO(png_bytes), x=x_pos, y=pdf.get_y() + 1, w=render_w, h=render_h)
                pdf.set_y(pdf.get_y() + render_h + 8)
            except Exception:
                continue

    raw_out = pdf.output()
    return bytes(raw_out) if isinstance(raw_out, (bytes, bytearray)) else raw_out.encode("latin-1")
