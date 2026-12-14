"""Regression checks for an extracted Skill package."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "figure.py"
EXAMPLE = SKILL / "assets" / "example.json"
GOLDEN = SKILL / "examples" / "golden"
sys.path.insert(0, str(SCRIPT.parent))

import artifacts
import figure


class PipelineTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def cli(self, *args, isolated=False):
        flags = ("-E", "-S") if isolated else ()
        return subprocess.run([sys.executable, *flags, "-B", str(SCRIPT), *map(str, args)],
                              text=True, encoding="utf-8", errors="replace", capture_output=True,
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"}, timeout=60)

    def load(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def save(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return path

    def audit(self, directory):
        return self.load(self.root / directory / "figure.audit.json")

    def test_geometry_presets_and_retry(self):
        first = self.cli("build", GOLDEN / "spec.json", self.root / "figure", "--bundle-data")
        self.assertEqual(first.returncode, 0, first.stderr)
        second = self.cli("build", GOLDEN / "spec.json", self.root / "figure", "--bundle-data")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("figure_v2", second.stdout)
        for suffix in ("svg", "pdf", "png"):
            rendered = [(self.root / path / f"figure.{suffix}").read_bytes() for path in ("figure", "figure_v2")]
            self.assertEqual(*(hashlib.sha256(item).hexdigest() for item in rendered))
        audit = self.audit("figure")
        expected = self.load(GOLDEN / "expected.json")
        key = expected["mark_id"]
        self.assertGreater(audit["verification"]["checked"], 0)
        self.assertEqual(audit["verification"]["mismatched"], 0)
        self.assertEqual(audit["marks"][key]["values"]["y"], expected["value"])
        self.assertEqual(audit["marks"][key]["values"]["interval"], expected["interval"])
        self.assertIn(key, audit["by_source_cell"]["synthetic"][expected["reverse_key"]])
        self.assertEqual(audit["applied_preset"]["name"], "journal-single")
        self.assertEqual(audit["exports"]["pdf"]["page_mm"], expected["page_mm"])
        self.assertAlmostEqual(audit["exports"]["png"]["dpi"][0], expected["dpi"], places=1)
        verify = self.cli("verify", self.root / "figure", isolated=True)
        self.assertEqual(verify.returncode, 0, verify.stderr)
        inspect = self.cli("inspect-svg", self.root / "figure/figure.svg", isolated=True)
        self.assertEqual(inspect.returncode, 0, inspect.stderr)
        (self.root / "figure/data/synthetic.csv").write_text("edited", encoding="utf-8")
        verify = self.cli("verify", self.root / "figure", isolated=True)
        self.assertEqual(verify.returncode, 1)
        self.assertIn("changed source synthetic", verify.stderr)

    def test_missing_dependency_leaves_artifacts(self):
        with patch.object(artifacts, "pymupdf_module", return_value=None):
            directory, status = figure.build(self.load(EXAMPLE), EXAMPLE.parent, self.root / "partial")
        self.assertEqual(status, "partial")
        audit = self.audit("partial")
        self.assertFalse(audit["exports"]["pdf"]["inspected"])
        self.assertEqual(audit["verification"]["mismatched"], 0)
        self.assertTrue(all((directory / f"figure.{ext}").is_file() for ext in ("svg", "pdf", "png")))

    def test_start_check_and_link_result(self):
        case = self.save("case.json", {"case_id": "sample", "output_contract": ["case_id", "status", "files", "sources"]})
        out = self.root / "out"
        initialized = self.cli("init-result", case, out, isolated=True)
        self.assertEqual(initialized.returncode, 0, initialized.stderr)
        path = out / "result.json"
        result = self.load(path)
        self.assertEqual(result["case_id"], "sample")
        self.assertIn("Awaiting verified value for $.files", result["uncertainties"])
        result["status"] = "completed"
        path.write_text(json.dumps(result), encoding="utf-8")
        blank = self.cli("check-result", case, path, isolated=True)
        self.assertEqual(blank.returncode, 1)
        self.assertIn("$.files: completed result has no evidence", blank.stdout)
        built = self.cli("build", GOLDEN / "spec.json", out / "figure", "--result", path)
        self.assertEqual(built.returncode, 0, built.stderr)
        result = self.load(path)
        self.assertIn("figure/figure.audit.json", result["files"])
        result["sources"] = {"synthetic": {"path": "values.csv"}}
        path.write_text(json.dumps(result), encoding="utf-8")
        checked = self.cli("check-result", case, path, isolated=True)
        self.assertEqual(checked.returncode, 0, checked.stdout)

    def test_collect_errors_and_keep_valid_panel(self):
        spec = self.load(EXAMPLE)
        for source in spec["sources"].values():
            source["path"] = str(EXAMPLE.parent / source["path"])
        good = dict(spec["panels"][0], id="valid")
        spec["panels"][0]["y"] = "typo"
        spec["panels"][0]["series"] = [{"value": "standard", "label": "standard"}]
        spec["panels"][1]["value"] = "typo"
        spec["panels"].append(good)
        run = self.cli("build", self.save("input.json", spec), self.root / "partial")
        self.assertEqual(run.returncode, 2, run.stderr)
        audit = self.audit("partial")
        self.assertEqual(len(audit["errors"]), 3, audit["errors"])
        self.assertTrue(audit["checks"]["geometry_verified"])

    def test_unknown_kind_keeps_heatmap_panel(self):
        spec = self.load(EXAMPLE)
        for source in spec["sources"].values():
            source["path"] = str(EXAMPLE.parent / source["path"])
        spec["panels"][0]["kind"] = "Line"
        run = self.cli("build", self.save("input.json", spec), self.root / "partial")
        self.assertEqual(run.returncode, 2, run.stderr)
        audit = self.audit("partial")
        self.assertIn("unknown panel kind 'Line'", audit["errors"][0])
        self.assertTrue(audit["checks"]["geometry_verified"])
        self.assertIn("response-c1-r1", audit["marks"])

    def test_restyle_guard_rejects_changed_mapping(self):
        spec = self.load(GOLDEN / "spec.json")
        baseline, status = figure.build(spec, GOLDEN, self.root / "baseline")
        self.assertEqual(status, "completed")
        audit = self.audit("baseline")
        changed = self.load(baseline / "figure.spec.json")
        changed["panels"][0]["y_factor"] = .5
        output, status = figure.build(changed, baseline, self.root / "rejected", previous=audit)
        self.assertEqual(status, "blocked")
        self.assertIn("style revision changed", self.audit("rejected")["reason"])
        self.assertFalse((output / "figure.svg").exists())

    def test_svg_fallback_reports_fonts_and_preserves_edit(self):
        if artifacts.pymupdf_module() is None:
            self.skipTest("PyMuPDF unavailable")
        original, _ = figure.build(self.load(EXAMPLE), EXAMPLE.parent, self.root / "original")
        with patch.object(artifacts.shutil, "which", return_value=None), patch.object(
                artifacts, "chromium_path", return_value=None):
            figures, status = figure.edit_supplied_svg(original / "figure.svg",
                SKILL / "assets" / "example-svg-edit.json", self.root / "edited")
        self.assertEqual(status, "partial")
        audit = self.audit("edited")
        self.assertTrue(audit["revision"]["tree_verified_after_reversing_edits"])
        self.assertTrue(any("PyMuPDF fallback" in warning for warning in audit["warnings"]))
        self.assertIn("Dwell duration", (figures / "figure.svg").read_text(encoding="utf-8"))
        self.assertTrue((figures / "figure.png").exists())


if __name__ == "__main__":
    unittest.main()
