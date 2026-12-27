"""Synthetic denominator, overlap and offline DOCX checks for the reader."""

from copy import deepcopy
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from docx import Document

from jsa import cache, extract_v2, passages, remote
from jsa.research import diagnostics, prepare, reader_ui, overview
from tests.test_checker_v2 import raw_doc, simulated


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.raw = raw_doc()
        self.replay = prepare.prepare(self.raw, ".docx")
        self.replay["meta"] = {"min_words": 45}
        with TemporaryDirectory() as d, patch.object(remote, "_run", side_effect=simulated):
            extract_v2.measure(Path(d), self.replay["sections"], self.replay["paragraphs"])
        passages.analyze(self.replay)

    def test_denominators_thresholds_and_overlap(self):
        old = deepcopy(self.replay)
        for p in old["paragraphs"]:
            if p["kind"] == "caption":
                p["neural"] = {"ppl": 1}
            if p["short_paragraph"] and not p["excluded"]:
                p["neural"] = None
        counts = diagnostics.chapter_counts(self.replay, old)
        self.assertEqual(len(counts), 1)
        d = next(iter(counts.values()))
        self.assertEqual(
            (d["removed"], d["removed_captions"], d["added"], d["added_short"]), (1, 1, 1, 1)
        )
        self.assertEqual(d["old_possible"], 36)
        self.assertEqual(d["old_measured"], 38)
        self.assertEqual(d["measured"], 38)
        self.assertEqual(d["default"], d["individual"] + d["passages"] - d["overlap"])
        self.assertEqual(d["default"], self.replay["summary"]["selected_words"])
        self.assertGreaterEqual(d["loose"], d["default"])
        self.assertGreaterEqual(d["default"], d["strict"])
        chapter = dict(v2_counts=d, words=self.replay["summary"]["total_words"])
        html = overview._scope({"chapters": [chapter]}, [chapter])
        self.assertIn("36 z 38", html)
        self.assertIn("Próg 1,5", html)
        self.assertNotIn("kalka", html)
        self.assertNotIn(
            "old_possible", next(iter(diagnostics.chapter_counts(self.replay).values()))
        )

    def test_layout_uses_fixed_evidence_and_never_opens_session(self):
        original = deepcopy(self.replay)
        with patch.object(remote, "score", side_effect=AssertionError("network")):
            result = diagnostics.layout_probe(self.raw, self.replay)
        self.assertEqual(result["status"], "same_inputs")
        self.assertGreater(result["markers"], 0)
        self.assertEqual(result["changed_spans"], 0)
        self.assertEqual(self.replay, original)
        self.assertIn("0 z 38", reader_ui._layout({"layout_probe": result}))

    def test_no_reuse_for_changed_text(self):
        doc = Document(BytesIO(self.raw))
        doc.add_paragraph("Dodatkowe zdanie zapisane przez człowieka.")
        dst = BytesIO()
        doc.save(dst)
        with (
            patch.object(diagnostics, "_reformat", return_value=(dst.getvalue(), 1)),
            patch.object(passages, "analyze", side_effect=AssertionError("reuse")),
        ):
            result = diagnostics.layout_probe(self.raw, self.replay)
        self.assertEqual(result["status"], "input_changed")
        self.assertNotIn("changed_spans", result)

    def test_arbitrary_driver_edit_always_invalidates_cache(self):
        original = Path(remote.__file__).read_bytes()
        variant = original + b"\n# test-only drift\n"
        with patch.object(Path, "read_bytes", return_value=variant):
            self.assertEqual(cache.driver_digest(), cache.digest(variant))
        self.assertNotEqual(cache.driver_digest(), cache.digest(variant))


if __name__ == "__main__":
    unittest.main()
