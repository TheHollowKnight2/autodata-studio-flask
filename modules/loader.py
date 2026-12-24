"""Dataset loading, encoding fallback, Excel sheet discovery, and raw inspection."""

from __future__ import annotations

import csv
import io
import os
from typing import Any

import pandas as pd
import streamlit as st

ENCODINGS_TO_TRY: tuple[str, ...] = ("utf-8-sig", "utf-8", "cp1252", "latin-1", "iso-8859-1")
SUPPORTED_EXTENSIONS: tuple[str, ...] = (".csv", ".xlsx", ".xls", ".xlsm")


def get_file_extension(filename: str) -> str:
    """Return normalized lowercase file extension including the dot."""
    return os.path.splitext(filename or "")[1].lower()


def format_bytes(num_bytes: int | float) -> str:
    """Format byte counts into a human-readable string."""
    size = float(max(num_bytes, 0))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024.0
    return f"{size:.2f} GB"


def get_memory_usage_readable(df: pd.DataFrame) -> tuple[int, str]:
    """Return deep DataFrame memory usage in bytes and human-readable format."""
    try:
        total = int(df.memory_usage(deep=True).sum())
    except Exception:
        total = int(df.memory_usage(deep=False).sum())
    return total, format_bytes(total)


def detect_csv_encoding_and_delimiter(raw_bytes: bytes) -> tuple[str, str]:
    """Detect a readable text encoding and likely CSV delimiter from raw bytes."""
    chosen_encoding = "utf-8-sig"
    sample_text = ""

    for enc in ENCODINGS_TO_TRY:
        try:
            decoded = raw_bytes.decode(enc)
            chosen_encoding = enc
            sample_text = decoded[:16384]
            break
        except UnicodeDecodeError:
            continue
    else:
        chosen_encoding = "latin-1"
        sample_text = raw_bytes.decode("latin-1", errors="replace")[:16384]

    delimiter = ","
    if sample_text.strip():
        try:
            dialect = csv.Sniffer().sniff(sample_text, delimiters=[",", ";", "\t", "|"])
            delimiter = dialect.delimiter
        except Exception:
            first_lines = sample_text.splitlines()[:10]
            counts = {d: sum(line.count(d) for line in first_lines) for d in (",", ";", "\t", "|")}
            best = max(counts, key=counts.get)
            if counts[best] > 0:
                delimiter = best

    return chosen_encoding, delimiter


@st.cache_data(show_spinner=False)
def get_excel_sheet_names(raw_bytes: bytes, filename: str) -> list[str]:
    """Return available sheet names from an uploaded Excel file."""
    ext = get_file_extension(filename)
    bio = io.BytesIO(raw_bytes)
    if ext in {".xlsx", ".xlsm"}:
        try:
            import openpyxl

            wb = openpyxl.load_workbook(bio, read_only=True, data_only=True)
            names = list(wb.sheetnames)
            wb.close()
            if names:
                return names
        except Exception:
            bio.seek(0)

    excel_file = pd.ExcelFile(bio)
    try:
        return list(excel_file.sheet_names)
    finally:
        excel_file.close()


def _deduplicate_columns(columns: list[Any]) -> list[str]:
    """Ensure all column names are clean, unique strings."""
    seen: dict[str, int] = {}
    cleaned: list[str] = []
    for i, col in enumerate(columns):
        name = str(col).strip() if col is not None and str(col).strip() != "" else f"Unnamed_{i}"
        if name in seen:
            seen[name] += 1
            cleaned.append(f"{name}_{seen[name]}")
        else:
            seen[name] = 0
            cleaned.append(name)
    return cleaned


@st.cache_data(show_spinner=False)
def load_dataset_cached(
    raw_bytes: bytes,
    filename: str,
    sheet_name: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Load CSV or Excel bytes into (raw_df, raw_inspection_df, metadata).

    ``raw_inspection_df`` is loaded with ``keep_default_na=False`` so downstream
    Data Quality checks can distinguish true empty cells from explicit string
    placeholders such as ``"N/A"``, ``"Unknown"``, or ``"Not Specified"``.
    """
    ext = get_file_extension(filename)
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file format '{ext}'. Please upload a CSV or Excel file (.csv, .xlsx, .xls)."
        )

    metadata: dict[str, Any] = {
        "filename": filename,
        "file_size_bytes": len(raw_bytes),
        "file_size_readable": format_bytes(len(raw_bytes)),
        "file_type": ext.lstrip(".").upper(),
        "encoding": None,
        "delimiter": None,
        "sheet_name": sheet_name,
        "sheet_names": [],
    }

    if ext == ".csv":
        encoding, delimiter = detect_csv_encoding_and_delimiter(raw_bytes)
        metadata["encoding"] = encoding
        metadata["delimiter"] = delimiter

        raw_df = pd.read_csv(
            io.BytesIO(raw_bytes),
            encoding=encoding,
            sep=delimiter,
            low_memory=False,
        )
        raw_inspection_df = pd.read_csv(
            io.BytesIO(raw_bytes),
            encoding=encoding,
            sep=delimiter,
            keep_default_na=False,
            na_filter=False,
            dtype=str,
            low_memory=False,
        )
    else:
        sheets = get_excel_sheet_names(raw_bytes, filename)
        if not sheets:
            raise ValueError("The uploaded Excel workbook contains no readable sheets.")
        target_sheet = sheet_name if (sheet_name and sheet_name in sheets) else sheets[0]
        metadata["sheet_names"] = sheets
        metadata["sheet_name"] = target_sheet

        engine = "openpyxl" if ext in {".xlsx", ".xlsm"} else None
        read_kwargs: dict[str, Any] = {"sheet_name": target_sheet}
        if engine:
            read_kwargs["engine"] = engine

        try:
            raw_df = pd.read_excel(io.BytesIO(raw_bytes), **read_kwargs)
            raw_inspection_df = pd.read_excel(
                io.BytesIO(raw_bytes),
                keep_default_na=False,
                **read_kwargs,
            )
        except ImportError as exc:
            if ext == ".xls":
                raise ImportError(
                    "Reading legacy .xls files requires the 'xlrd' package. "
                    "Install it with `pip install xlrd` or save the file as .xlsx."
                ) from exc
            raise

    if raw_df.empty and len(raw_df.columns) == 0:
        raise ValueError("The uploaded file appears to be empty (no columns or rows found).")

    clean_cols = _deduplicate_columns(list(raw_df.columns))
    raw_df.columns = clean_cols
    if len(raw_inspection_df.columns) == len(clean_cols):
        raw_inspection_df.columns = clean_cols

    mem_bytes, mem_readable = get_memory_usage_readable(raw_df)
    metadata["rows"] = int(raw_df.shape[0])
    metadata["cols"] = int(raw_df.shape[1])
    metadata["memory_bytes"] = mem_bytes
    metadata["memory_readable"] = mem_readable

    return raw_df, raw_inspection_df, metadata


def make_display_safe(df: pd.DataFrame) -> pd.DataFrame:
    """Convert mixed-type object/string columns safely for Arrow/Streamlit display."""
    out = df.copy()
    for col in out.columns:
        dtype = out[col].dtype
        if dtype == "object":
            # Mixed Python types (e.g., ints + strings from keep_default_na=False Excel reads)
            # can trigger PyArrow serialization errors in st.dataframe.
            out[col] = out[col].map(lambda v: "" if pd.isna(v) else str(v))
    return out
