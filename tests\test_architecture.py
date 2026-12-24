"""Architecture boundary checks & end-to-end API tests for AutoData Studio (Modular Monolith)."""

from __future__ import annotations

import ast
import io
import os
import sys
import unittest

MODULAR_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if MODULAR_ROOT not in sys.path:
    sys.path.insert(0, MODULAR_ROOT)

from autodata import create_app
from autodata.shared import AppConfig, InMemoryWorkspaceStore

SAMPLE_CSV = (
    "id,name,age,salary,city\n"
    "1,  alice  ,30,5000,Cairo\n"
    "2,Bob,25,4200,Alex\n"
    "3,ALICE,30,5000,cairo\n"
    "4,Charlie,,6100,Giza\n"
    "4,Charlie,,6100,Giza\n"
    "5,Dana,45,25000,Cairo\n"
    "6,Eve,29,4800,Alex\n"
).encode("utf-8")

EXPECTED_API_ROUTES = {
    "/api/state",
    "/api/upload",
    "/api/switch-sheet",
    "/api/undo",
    "/api/reset",
    "/api/dashboard",
    "/api/explorer",
    "/api/explorer/filter",
    "/api/explorer/filter/download",
    "/api/clean/log",
    "/api/clean/markers",
    "/api/clean/text",
    "/api/clean/types/preview",
    "/api/clean/types/apply",
    "/api/clean/duplicates/preview",
    "/api/clean/duplicates/remove",
    "/api/clean/missing",
    "/api/clean/outliers/preview",
    "/api/clean/outliers/apply",
    "/api/clean/negatives",
    "/api/clean/range",
    "/api/eda/descriptive",
    "/api/eda/frequency",
    "/api/eda/groupby",
    "/api/eda/correlations",
    "/api/eda/relationship",
    "/api/viz/render",
    "/api/viz/save",
    "/api/viz/saved/<chart_id>",
    "/api/viz/last/png",
    "/api/viz/last/html",
    "/api/viz/saved/<chart_id>/png",
    "/api/preprocess/suggestions",
    "/api/preprocess/run",
    "/api/export/cleaned/csv",
    "/api/export/cleaned/xlsx",
    "/api/export/preprocessed/csv",
    "/api/export/preprocessed/xlsx",
    "/api/export/report/pdf",
    "/api/export/report/html",
    "/api/export/report/md",
    "/api/export/charts/zip",
}


class TestModularArchitecture(unittest.TestCase):
    def test_no_cross_feature_imports(self) -> None:
        """Every vertical slice under autodata/features/ must be completely isolated."""
        features_dir = os.path.join(MODULAR_ROOT, "autodata", "features")
        feature_names = {
            d for d in os.listdir(features_dir)
            if os.path.isdir(os.path.join(features_dir, d)) and not d.startswith("__")
        }
        violations: list[str] = []
        for feat in sorted(feature_names):
            fdir = os.path.join(features_dir, feat)
            for root, _, files in os.walk(fdir):
                for fname in files:
                    if not fname.endswith(".py"):
                        continue
                    path = os.path.join(root, fname)
                    with open(path, encoding="utf-8") as fh:
                        tree = ast.parse(fh.read(), filename=path)
                    for node in ast.walk(tree):
                        if isinstance(node, ast.ImportFrom) and node.module:
                            parts = node.module.split(".")
                            if len(parts) >= 3 and parts[:2] == ["autodata", "features"] and parts[2] != feat:
                                violations.append(f"{feat}/{fname} imports {node.module}")
                        elif isinstance(node, ast.Import):
                            for alias in node.names:
                                parts = alias.name.split(".")
                                if len(parts) >= 3 and parts[:2] == ["autodata", "features"] and parts[2] != feat:
                                    violations.append(f"{feat}/{fname} imports {alias.name}")
        self.assertEqual(violations, [], f"Cross-feature boundary violations found: {violations}")

    def test_all_api_routes_registered(self) -> None:
        app = create_app(config=AppConfig(secret_key="test-key"), store=InMemoryWorkspaceStore())
        registered = {r.rule for r in app.url_map.iter_rules() if r.rule.startswith("/api/")}
        self.assertEqual(registered, EXPECTED_API_ROUTES)

    def test_isolated_app_instances_share_no_state(self) -> None:
        app1 = create_app(config=AppConfig(secret_key="k1"), store=InMemoryWorkspaceStore())
        app2 = create_app(config=AppConfig(secret_key="k2"), store=InMemoryWorkspaceStore())
        c1 = app1.test_client()
        c2 = app2.test_client()

        r = c1.post("/api/upload", data={"file": (io.BytesIO(SAMPLE_CSV), "sample.csv")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(c1.get("/api/state").get_json()["has_dataset"])
        self.assertFalse(c2.get("/api/state").get_json()["has_dataset"])

    def test_event_driven_invalidation_and_end_to_end_flow(self) -> None:
        app = create_app(config=AppConfig(secret_key="e2e-key"), store=InMemoryWorkspaceStore())
        client = app.test_client()

        # Index
        self.assertEqual(client.get("/").status_code, 200)

        # Upload
        up = client.post("/api/upload", data={"file": (io.BytesIO(SAMPLE_CSV), "demo.csv")}, content_type="multipart/form-data")
        self.assertEqual(up.status_code, 200, up.get_data(as_text=True))
        self.assertEqual(up.get_json()["state"]["rows"], 7)

        # Dashboard & Explorer
        dash = client.get("/api/dashboard?sparsity=70&iqr=1.5")
        self.assertEqual(dash.status_code, 200)
        self.assertIn("quality_score", dash.get_json()["kpis"])
        self.assertIn("negative_values_count", dash.get_json())

        # Negative handling & multi-column valid range endpoints
        neg_csv = b"id,exp,comp\n1,-4,-5000\n2,10,80000\n3,999,999999\n"
        self.assertEqual(
            client.post("/api/upload", data={"file": (io.BytesIO(neg_csv), "neg.csv")}, content_type="multipart/form-data").status_code,
            200,
        )
        self.assertEqual(client.get("/api/dashboard").get_json()["negative_values_count"], 2)
        self.assertEqual(len(client.get("/api/clean/log").get_json()["negative_summary"]), 2)
        self.assertEqual(
            client.post("/api/clean/negatives", json={"columns": ["exp", "comp"], "action": "set_nan"}).status_code,
            200,
        )
        self.assertEqual(len(client.get("/api/clean/log").get_json()["negative_summary"]), 0)
        self.assertEqual(
            client.post("/api/clean/range", json={"columns": ["exp", "comp"], "min_val": 0, "max_val": 500000, "action": "set_nan"}).status_code,
            200,
        )
        self.assertEqual(
            client.post("/api/upload", data={"file": (io.BytesIO(SAMPLE_CSV), "demo.csv")}, content_type="multipart/form-data").status_code,
            200,
        )

        exp = client.get("/api/explorer?n=5")
        self.assertEqual(exp.status_code, 200)
        flt = client.post("/api/explorer/filter", json={"filters": {"city": {"type": "categorical", "values": ["Cairo"]}}})
        self.assertEqual(flt.status_code, 200)
        self.assertGreaterEqual(flt.get_json()["matched_rows"], 1)

        # Run ML preprocessing BEFORE cleaning
        prep = client.post(
            "/api/preprocess/run",
            json={
                "exclude_cols": ["id"],
                "missing_strategy": "impute",
                "numeric_impute": "median",
                "cat_impute": "mode",
                "label_encode_cols": ["city"],
                "standard_scale_cols": ["salary"],
            },
        )
        self.assertEqual(prep.status_code, 200, prep.get_data(as_text=True))
        self.assertTrue(prep.get_json()["state"]["has_preprocessed"])

        # Cleaning emits DatasetMutated -> Preprocessing MUST auto-invalidate!
        cl = client.post("/api/clean/text", json={"columns": ["name"], "trim_whitespace": True, "case_mode": "title"})
        self.assertEqual(cl.status_code, 200)
        self.assertFalse(cl.get_json()["state"]["has_preprocessed"], "Preprocessing did not invalidate on DatasetMutated!")
        self.assertEqual(cl.get_json()["state"]["undo_count"], 1)

        # Undo restores cleaning step count
        un = client.post("/api/undo")
        self.assertEqual(un.status_code, 200)
        self.assertEqual(un.get_json()["state"]["cleaning_steps"], 0)

        # EDA
        self.assertEqual(client.get("/api/eda/descriptive").status_code, 200)
        self.assertEqual(client.get("/api/eda/correlations?method=pearson").status_code, 200)
        self.assertEqual(client.post("/api/eda/frequency", json={"column": "city"}).status_code, 200)

        # Visualization render & save -> clears automatically on new upload via DatasetLoaded
        vr = client.post("/api/viz/render", json={"chart_type": "Histogram", "num_col": "salary", "bins": 5})
        self.assertEqual(vr.status_code, 200, vr.get_data(as_text=True))
        vs = client.post("/api/viz/save")
        self.assertEqual(vs.status_code, 200)
        self.assertEqual(len(vs.get_json()["state"]["saved_charts"]), 1)

        # Exports
        self.assertEqual(client.get("/api/export/cleaned/csv").status_code, 200)
        self.assertEqual(client.get("/api/export/cleaned/xlsx").status_code, 200)
        self.assertEqual(client.get("/api/export/report/md?preview=1").status_code, 200)
        self.assertEqual(client.get("/api/export/report/html").status_code, 200)
        self.assertEqual(client.get("/api/export/report/pdf").status_code, 200)
        self.assertEqual(client.get("/api/export/charts/zip").status_code, 200)

        # Re-upload triggers DatasetLoaded -> clears cleaning log AND saved charts!
        up2 = client.post("/api/upload", data={"file": (io.BytesIO(SAMPLE_CSV), "demo2.csv")}, content_type="multipart/form-data")
        self.assertEqual(up2.status_code, 200)
        self.assertEqual(len(up2.get_json()["state"]["saved_charts"]), 0)
        self.assertEqual(up2.get_json()["state"]["cleaning_steps"], 0)


if __name__ == "__main__":
    unittest.main()
