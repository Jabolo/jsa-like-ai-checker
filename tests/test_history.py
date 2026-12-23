import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from jsa.history import diff, history, save


def export(run, texts, **changes):
    rows = [{"id": i, "text": t, "neural": {
        "ppl": i + 2, "top10_rate": 88 - i, "fast_detect_z": i, "fast_detect_z100": i / 2,
    }} for i, t in enumerate(texts)]
    rows.append({"id": len(rows), "neural": None})
    return {"meta": {"run_id": run, "analysis_at": "2026-12-01", "total_words": 100,
                     "scored_words": 10 * len(texts), "precision": "NF4", **changes},
            "paragraphs": rows}


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_roundtrip(self):
        self.assertEqual(history(self.root), [])
        first = export("a", ["Prywatny żółw"])
        path = save(self.root, first, "<html>ż</html>")
        self.assertEqual(json.loads((path / "full.json").read_text(encoding="utf-8")), first)
        self.assertEqual((path / "report.html").read_text(encoding="utf-8"), "<html>ż</html>")
        self.assertEqual(path.stat().st_mode & 0o077, 0)
        save(self.root, export("b", ["Test"], analysis_at="2026-12-02"), "")
        rows = history(self.root)
        self.assertEqual([r["run_id"] for r in rows], ["b", "a"])
        self.assertNotIn("Prywatny", str(rows))
        with self.assertRaises(FileExistsError):
            save(self.root, first, "overwrite")

    def test_insert_edit_delete_and_shift(self):
        save(self.root, export("a", ["intro", "old chapter", "same", "out", "end"]), "")
        save(self.root, export("b", ["intro", "added", "new chapter", "same", "end"]), "")
        d = diff(self.root, "a", "b")
        self.assertTrue(d["comparable"])
        self.assertEqual(d["counts"], dict(added=1, removed=1, changed=1, unchanged=3))
        self.assertEqual([r["status"] for r in d["paragraphs"]],
                         ["unchanged", "added", "changed", "unchanged", "removed", "unchanged"])
        self.assertEqual(d["paragraphs"][3]["delta"],
                         dict(ppl=1, top10_rate=-1, fast_detect_z=1, fast_detect_z100=0.5))
        self.assertIsNone(d["paragraphs"][1]["delta"])
        self.assertNotIn("chapter", str(d))

    def test_coverage_and_config(self):
        save(self.root, export("a", ["A"]), "")
        save(self.root, export("b", ["A", "B"], precision="FP16"), "")
        d = diff(self.root, "a", "b")
        self.assertFalse(d["comparable"])
        self.assertEqual(d["coverage_delta_pp"], 10)
        self.assertIn("precision", d["warnings"][0])
        save(self.root, export("c", [], total_words=0), "")
        self.assertIsNone(diff(self.root, "b", "c")["coverage_delta_pp"])

    def test_reject_invalid_run_and_failed_writes(self):
        with self.assertRaises(ValueError):
            diff(self.root, "../secret", "a")
        with self.assertRaises(ValueError):
            save(self.root, export("a", ["A"], invalid=float("nan")), "")
        self.assertEqual(history(self.root), [])
