"""Public fixtures are synthetic. No network or thesis is required."""

import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from docx import Document
from docx.oxml import OxmlElement

from jsa import cli, extract_v2, model, passages, v2


def raw_doc(moved=False):
    doc = Document()
    doc.add_heading("Próba", level=1)

    def picture():
        doc.add_paragraph().add_run()._r.append(OxmlElement("w:drawing"))

    if not moved:
        picture()
    for i in range(36):
        if moved and i == 19:
            picture()
        doc.add_paragraph(("kalka " if i in (18, 19, 20) else "zdanie ") * 50 + str(i))
    doc.add_paragraph("Krótka treść " * 10)
    doc.add_paragraph("Wykres 2. Przykład", style="Caption")
    doc.add_table(rows=1, cols=1).cell(0, 0).text = "Dane poufne"
    doc.add_heading("Inny temat", level=2)
    doc.add_paragraph("Ostatni tekst " * 50)
    stream = io.BytesIO()
    doc.save(stream)
    return stream.getvalue()


def simulated(folder, data):
    rows = data["rows"]
    sections = [{"id": k} for k in dict.fromkeys(p["section_id"] for p in rows)]

    def signals(text, *_):
        for i, m in enumerate(re.finditer(r"\S+", text)):
            loss = 0.1 if m[0] == "kalka" else 1.1 + (i // 51 % 8) * 0.04
            yield m.span(), (loss, 1.0, 0.2, 0.4)

    with patch.object(model, "compute_section_token_signals", signals):
        model.score_paragraphs_neural(sections, rows, None, None, "sekcja", True)
    return dict(
        rows=rows,
        meta=dict(
            model_id=model.MODEL_ID,
            model_revision=model.MODEL_REVISION,
            gpu="test T4",
            precision="NF4",
            model_ran=True,
            tokenizer_revision=model.MODEL_REVISION,
            max_tokens=model.MAX_TOKENS,
            stride=model.WINDOW_STRIDE,
            min_scored_tokens=model.MIN_SCORED_TOKENS,
        ),
    )


class V2(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, JSA_HOME=str(self.root))
        env.start()
        self.addCleanup(env.stop)
        self.doc = self.root / "private.docx"
        self.doc.write_bytes(raw_doc())

    def call(self, *args, status=0):
        with redirect_stdout(io.StringIO()) as out:
            code = cli.main([*map(str, args), "--json"])
        self.assertEqual(code, status, out.getvalue())
        return json.loads(out.getvalue())

    @patch("jsa.remote._run", side_effect=simulated)
    def test_graphic_does_not_change_results_or_input(self, run):
        self.call("v2", self.doc, "--preview")
        run.assert_not_called()
        first = self.call("v2", self.doc)
        self.assertGreater(first["selected_words"], 0)
        self.assertEqual(first["scored_words"], first["total_words"])
        self.assertEqual(first["window_words"], first["total_words"] - 100)
        self.assertEqual(first["computed_groups"], 2)
        data = v2.read_run(self.root, first["run_id"])
        self.assertNotIn("poufne", str(run.call_args.args[1]))
        self.assertNotIn("Wykres", str(run.call_args.args[1]))
        for marker in ("kalka", "Próba", "private.docx", "poufne", "zdanie", "evidence"):
            self.assertNotIn(marker, Path(first["metrics"]).read_text())
        self.doc.write_bytes(raw_doc(True))
        second = self.call("v2", self.doc)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(second["cached_groups"], 2)
        other = v2.read_run(self.root, second["run_id"])
        self.assertEqual(other["summary"], data["summary"])
        self.assertEqual(
            [p["spans"] for p in data["paragraphs"] if p["neural"]],
            [p["spans"] for p in other["paragraphs"] if p["neural"]],
        )
        unique = set()
        for w in data["windows"]:
            self.assertEqual(sum(b - a for _, a, b in w["parts"]), w["size"])
            self.assertEqual(w["section_id"], data["sections"][0]["id"])
            if w["selected"]:
                unique.update((pid, i) for pid, a, b in w["parts"] for i in range(a, b))
        self.assertEqual(len(unique), first["passage_words"])
        for p in data["paragraphs"]:
            if p["individual"]:
                unique.update((p["id"], i) for i in range(p["word_count"]))
                self.assertFalse(p["short_paragraph"])
        self.assertEqual(len(unique), first["selected_words"])
        self.assertTrue(any(p["short_paragraph"] and p["window_words"] for p in data["paragraphs"]))
        self.assertEqual(len(self.call("history")), 2)
        diff = self.call("diff", first["run_id"], second["run_id"])
        self.assertEqual(diff["review_counts"]["retained"], first["selected_paragraphs"])
        self.call(
            "report",
            Path(first["report"]).with_name("full.json"),
            "--output",
            self.root / "copy.html",
        )
        self.assertEqual((self.root / "copy.html").read_bytes(), Path(first["report"]).read_bytes())
        self.call("v2", self.doc, "--reference", second["run_id"], status=1)
        self.assertEqual(run.call_count, 1)

    def test_field_and_caption(self):
        doc = Document()
        p = doc.add_paragraph("Wykres 2 przedstawia zmianę ")
        field = OxmlElement("w:sdt")
        props = OxmlElement("w:sdtPr")
        props.append(OxmlElement("w:citation"))
        field.append(props)
        content = OxmlElement("w:sdtContent")
        r = OxmlElement("w:r")
        t = OxmlElement("w:t")
        t.text = "(12)"
        r.append(t)
        content.append(r)
        field.append(content)
        p._p.append(field)
        doc.add_paragraph("Wykres 2. Ilustracja")
        doc.add_paragraph("Schemat", style="Caption")
        out = io.BytesIO()
        doc.save(out)
        _, rows, _ = extract_v2.extract(out.getvalue(), ".docx")
        self.assertEqual([p["kind"] for p in rows], ["prose", "caption", "caption"])
        self.assertIn("(12)", rows[0]["original"])
        self.assertNotIn("(12)", rows[0]["text"])
        self.assertEqual(rows[0]["citations"], 1)

    def test_legacy_baseline_and_mismatch(self):
        rows = [
            dict(
                id=str(i),
                section_id="s",
                excluded=False,
                word_count=50,
                is_caption=False,
                review_series=1 if i < 3 else None,
                neural=dict(ppl=i + 1, top10_rate=100 - i, fast_detect_z=-i),
            )
            for i in range(20)
        ]
        data = dict(
            meta=dict(run_id="old", schema_version=3, report_mode="full", source_sha256="a"),
            sections=[dict(id="s", level=1)],
            paragraphs=rows,
        )
        stats = v2.legacy(data, "a")
        self.assertEqual((stats["series_words"], stats["extra_words"]), (150, 50))
        with self.assertRaises(ValueError):
            v2.legacy(data, "b")

    def test_exact_token_accounting_and_union(self):
        row = dict(
            text="A b",
            word_count=2,
            neural=dict(token_count=4, nll_sum=10),
            evidence=[[0, 1, 1], [0, 1, 2], [1, 2, 3], [2, 3, 4]],
        )
        self.assertEqual(passages.word_losses(row), [(3, 2), (7, 2)])
        row["evidence"].pop()
        with self.assertRaises(ValueError):
            passages.word_losses(row)
        self.assertEqual(passages.merge([(1, 4), (2, 8), (10, 12), (8, 9)]), [[1, 9], [10, 12]])

    def test_insufficient_or_flat_distribution(self):
        for count in (5, 40):
            windows = [dict(size=150, opening=False, nll_mean=1.0) for _ in range(count)]
            self.assertFalse(passages.distributions([dict(paragraphs=[], windows=windows)]))

    def test_administrative_graphic_and_hidden_text(self):
        for placement in [0, 6]:
            doc = Document()
            doc.add_heading("Strona formalna", level=1)
            for i in range(7):
                if i == placement:
                    doc.add_paragraph().add_run()._r.append(OxmlElement("w:drawing"))
                doc.add_paragraph("Oświadczenie autora" if i == 4 else "Fragment")
            doc.add_heading("Wstęp", level=1)
            p = doc.add_paragraph("Jawne")
            p.add_run("prywatne").font.hidden = True
            moved = OxmlElement("w:moveFrom")
            moved.append(p.add_run("przeniesione")._r)
            p._p.append(moved)
            b = io.BytesIO()
            doc.save(b)
            _, rows, _ = extract_v2.extract(b.getvalue(), ".docx")
            self.assertEqual([p["text"] for p in rows if not p["excluded"]], ["Jawne"])
            self.assertEqual(rows[-1]["original"], "Jawne")

    @patch("jsa.remote._run", side_effect=simulated)
    def test_short_cache_miss_and_reference_validation(self, run):
        md = self.root / "test.md"
        text = "# Test\n\n" + "zdanie " * 80
        md.write_text(text)
        one = self.call("v2", md)
        md.write_text(text + "\n\n# Koniec\n\ntak")
        two = self.call("v2", md)
        self.assertEqual(two["cached_groups"], 1)
        self.assertEqual(two["scored_words"], 80)
        self.assertEqual(two["eligible_words"], 0)
        ref = one["run_id"]
        self.assertEqual(self.call("v2", md, "--preview", "--reference", ref)["reference_count"], 1)
        self.call("v2", md, "--reference", ref, "--reference", ref, status=1)
        path = self.root / "runs" / ref / "full.json"
        data = json.loads(path.read_text())
        data["meta"]["context_mode"] = "akapit"
        path.write_text(json.dumps(data))
        self.call("v2", md, "--reference", ref, status=1)
        md.write_text("# Koniec\n\ntak")
        self.call("v2", md, status=1)
        self.assertEqual(run.call_count, 2)

    def test_matched_narrative_requires_exact_mapping(self):
        rows = [
            dict(
                id=str(i),
                section_id="s",
                excluded=False,
                word_count=50,
                is_caption=False,
                review_series=None,
                text="tekst " + str(i),
                neural=dict(ppl=i + 1, top10_rate=100 - i, fast_detect_z=-i),
            )
            for i in range(10)
        ]
        data = dict(
            meta=dict(run_id="old", schema_version=3, report_mode="full", source_sha256="a"),
            sections=[dict(id="s", level=1)],
            paragraphs=rows,
        )
        updated = [dict(p, excluded=p["id"] == "9") for p in rows]
        baseline = v2.legacy(data, "a", updated)
        self.assertEqual(baseline["on_narrative"]["scored_words"], 450)
        self.assertEqual(baseline["scored_words"], 500)
        updated[2]["text"] = "other"
        self.assertNotIn("on_narrative", v2.legacy(data, "a", updated))
        del rows[0]["is_caption"]
        with self.assertRaises(ValueError):
            v2.legacy(data, "a")

    def test_inherited_hidden_text_and_visible_override(self):
        for style in ("Normal", "Default Paragraph Font"):
            doc = Document()
            doc.styles[style].font.hidden = True
            paragraph = doc.add_paragraph("SECRET " * 45)
            paragraph.add_run("public").font.hidden = False
            b = io.BytesIO()
            doc.save(b)
            _, rows, _ = extract_v2.extract(b.getvalue(), ".docx")
            self.assertEqual([(p["text"], p["original"]) for p in rows], [("public", "public")])

    def test_h2_graphic_and_outline_change(self):
        for before in (True, False):
            doc = Document()

            def picture():
                doc.add_paragraph().add_run()._r.append(OxmlElement("w:drawing"))

            if before:
                picture()
            doc.add_heading("Spis treści", level=2)
            doc.add_paragraph("spis")
            doc.add_heading("Wprowadzenie", level=2)
            doc.add_paragraph("słowo " * 80)
            if not before:
                picture()
            b = io.BytesIO()
            doc.save(b)
            sections, rows, _ = extract_v2.extract(b.getvalue(), ".docx")
            self.assertEqual(sum(p["word_count"] for p in rows if not p["excluded"]), 80)
            old = dict(
                meta=dict(run_id="old", schema_version=3, report_mode="full", source_sha256="a"),
                sections=[dict(id="sec_1", level=1, title="B")],
                paragraphs=[
                    dict(
                        id="p_1",
                        section_id="sec_1",
                        word_count=4,
                        review_series=None,
                        is_caption=False,
                        neural=None,
                        excluded=False,
                    )
                ],
            )
            self.assertFalse(v2.legacy(old, "a", rows, sections)["chapters"])
