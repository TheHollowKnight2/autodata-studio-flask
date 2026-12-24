# AutoData Studio — Modular Flask Edition

A **100% dataset-agnostic** Automated Data Analysis, Cleaning, Visualization, and ML Preprocessing platform built with **Python** and **Flask** using a **Modular Monolith Architecture** (vertical feature slices, application factory, dependency-inverted store, and event-driven loose coupling).

## Architecture Overview

```text
autodata-studio-flask/
├── run.py                          # Entry point (create_app)
├── requirements.txt                # Python dependencies (Windows-compatible)
├── autodata/
│   ├── __init__.py
│   ├── app_factory.py              # Composition Root (wires store, EventBus & Blueprints)
│   ├── shared/                     # Cross-cutting contracts & infrastructure
│   │   ├── config.py               # Frozen AppConfig dataclass
│   │   ├── contracts.py            # Typed state dataclasses
│   │   ├── events.py               # In-process EventBus & domain events
│   │   ├── serialization.py        # JSON-safe & DataFrame payload helpers
│   │   ├── store.py                # WorkspaceStore protocol + InMemoryWorkspaceStore
│   │   └── web.py                  # Shared Flask helpers
│   └── features/                   # 8 isolated vertical feature slices
│       ├── ingestion/              # Upload, CSV/Excel loader, sheet switching
│       ├── profiling/              # Dashboard KPIs, 0–100 quality score, negative detection
│       ├── explorer/               # Schema, head/tail, dynamic multi-column filtering
│       ├── cleaning/               # Markers, text, types, duplicates, missing, IQR, negatives, range
│       ├── eda/                    # Stats, frequencies (Split & Explode), groupby, correlations
│       ├── visualization/          # 7 Plotly charts + PNG/HTML export + saved report charts
│       ├── preprocessing/          # Non-destructive ML pipeline (auto-invalidated on DatasetMutated)
│       └── reporting/              # CSV/XLSX, PDF/HTML/Markdown reports & charts ZIP bundle
├── modules/                        # Shared pure-Python analytics engines
├── static/
│   ├── css/styles.css              # Dual-theme UI + click-to-toggle multi-select styling
│   └── js/app.js                   # SPA frontend + checkbox-free multi-select enhancer
├── templates/index.html
└── tests/
    └── test_architecture.py        # AST boundary check, 42-route check & end-to-end API tests
```

## Key Features (7 Integrated Sections)

1. **Dashboard**: KPIs, Data Quality Score (0–100), Automatic Data Quality Report including **Negative Numeric Values** detection, and dedicated breakdown tabs.
2. **Data Explorer**: CSV (auto-encoding & delimiter) and Excel (`.xlsx` / `.xls` multi-sheet) loading, semantic schema table, preview, descriptive stats, and multi-column interactive filtering.
3. **Data Cleaning**: Reversible pipeline with **Undo**, **Reset Raw**, and **Audit Log**:
   - Missing Markers standardization
   - Text Normalization (trim + Canonical Mode / Lower / Title / Upper)
   - Safe Data Type conversion with invalid preview
   - Duplicate removal (Exact, ID/suffix, Subset)
   - Missing Value handling (row/col thresholds + imputation)
   - IQR Outliers (`flag` / `cap` / `remove`), **Negative Values Handling** (`set_nan` / `remove` / `zero` / `abs`), and **Multi-Column Valid Min/Max Range Filter**
4. **Exploratory Data Analysis (EDA)**: Descriptive stats, frequency distributions (with Split & Explode), Group-by builder, Pearson/Spearman correlations, and bivariate relationship analysis.
5. **Visualization**: 7 interactive Plotly charts with Save to Report, PNG, and interactive HTML export.
6. **Data Preprocessing**: Non-destructive ML pipeline (imputation, Label/One-Hot Encoding, Standard/MinMax scaling), automatically invalidated via `EventBus` when data changes.
7. **Export & Download**: Cleaned/preprocessed CSV & XLSX, PDF/HTML/Markdown reports, and saved charts ZIP bundle.

## Quick Start

```powershell
pip install -r requirements.txt
python run.py
```

Open the URL printed in the terminal (default: `http://127.0.0.1:5001`, configurable via `PORT` environment variable).

## Run Architecture & API Tests

```powershell
python -m unittest discover -s tests -v
```
