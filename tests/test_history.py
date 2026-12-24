import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from jsa.history import _pairs, diff, history, save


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

    def test_equal_replacement_block_with_shift_and_gaps(self):
        # All texts change, so the matcher presents one equal-sized replacement.
        # The block also exceeds the former 1,024-cell alignment limit.
        old = [{'id': i, 'text': f'alpha{i} beta{i} gamma{i} old'} for i in range(40)]
        new = [{'id': -1, 'text': 'entirely unrelated inserted content'}] + [
            {'id': i, 'text': f'alpha{i} beta{i} gamma{i} revised'} for i in range(39)]
        pairs = list(_pairs(old, new))
        self.assertIn((None, new[0]), pairs)
        self.assertIn((old[-1], None), pairs)
        self.assertEqual([(a['id'], b['id']) for a, b in pairs if a and b],
                         [(i, i) for i in range(39)])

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

    def test_legacy_selection_and_format_warning(self):
        a = export('a', [str(i) for i in range(12)], input_format='md')
        b = export('b', [str(i) for i in range(12)], input_format='docx')
        for doc in (a, b):
            doc['sections'] = [{'id': 's', 'title': '<script>alert(1)</script>'}]
            for p in doc['paragraphs']:
                p.update(section_id='s', word_count=10)
        save(self.root, a, '')
        save(self.root, b, '')
        # Simulate summaries created before review fields existed.
        summary = self.root / 'runs/a/summary.json'
        data = json.loads(summary.read_text())
        for k in ('series_count', 'selected_words', 'selected_share_pct'):
            del data[k]
        summary.write_text(json.dumps(data))
        first = next(x for x in history(self.root) if x['run_id'] == 'a')
        self.assertEqual((first['series_count'], first['selected_words'], first['selected_share_pct']), (1, 40, 100 / 3))
        d = diff(self.root, 'a', 'b')
        self.assertIn('format', d['warnings'][0])
        self.assertEqual(d['review_counts']['retained'], 4)
        from jsa.history import render_diff
        html = render_diff(d)
        self.assertIn('&lt;script&gt;', html)
        self.assertNotIn('<script>', html)

    def test_history_preserves_summaries_with_broken_optional_full_records(self):
        for name in ('complete', 'legacy', 'valid'):
            save(self.root, export(name, ['A']), '')
        legacy = self.root / 'runs/legacy/summary.json'
        row = json.loads(legacy.read_text())
        del row['selected_words']
        legacy.write_text(json.dumps(row))
        for name in ('complete', 'legacy'):
            (self.root / 'runs' / name / 'full.json').write_text('{broken')
        rows = {r['run_id']: r for r in history(self.root)}
        self.assertEqual(set(rows), {'complete', 'legacy', 'valid'})
        self.assertEqual(rows['complete']['selected_words'], 0)
        self.assertIsNone(rows['legacy']['selected_words'])
        self.assertEqual(rows['legacy']['series_count'], row['series_count'])
