"""Synthetic reference controls and token evidence, with no external model."""

import json
import math
import unittest
from copy import deepcopy
from statistics import pstdev

from jsa.parser import WORD_RE
from jsa.research import features as f


def paragraph(text, section="s", chapter="results", **kwargs):
    return dict(
        text=text,
        word_count=len(WORD_RE.findall(text)),
        section_id=section,
        chapter_type=chapter,
        **kwargs,
    )


def scored(n, value, **kwargs):
    row = paragraph("dane " * n, **kwargs)
    row["neural"] = dict(token_count=n, nll_sum=n * value)
    row["evidence"] = [[m.start(), m.end(), float(value)] for m in WORD_RE.finditer(row["text"])]
    return row


def doc(*rows):
    return {"paragraphs": rows}


def record(i, words=150, **kwargs):
    rows = doc(paragraph(("ż" * i + " ") * words))
    return dict(
        dict(
            partition="development",
            label="human",
            family_id=f"family{i}",
            discipline="engineering",
            units=f.extract(rows),
        ),
        **kwargs,
    )


class Measurements(unittest.TestCase):
    def test_multi_scale_deduplication_sections_and_layout(self):
        a, b = paragraph("miasto " * 300), paragraph("ulica " * 323)
        c = paragraph("Droga " * 42, section="second", chapter="discussion")
        graphic = paragraph("DANE WYLACZONE", excluded=True)
        with_gaps = f.extract(doc(a, graphic, b, c))
        self.assertEqual(with_gaps, f.extract(doc(graphic, a, b, c)))
        for size in (150, 300, 600):
            spans = [(u["start"], u["end"]) for u in with_gaps if u["end"] - u["start"] == size]
            self.assertEqual(spans[0], (0, size))
            self.assertEqual(spans[-1], (623 - size, 623))
            self.assertEqual(len(set(spans)), len(spans))
            self.assertTrue(all(b[0] - a[0] == size // 2 for a, b in zip(spans, spans[1:-1])))
        self.assertEqual((with_gaps[-1]["start"], with_gaps[-1]["end"]), (623, 665))
        self.assertTrue(with_gaps[-1]["opening"])
        result = f.compare(dict(units=with_gaps), f.fit_reference([]))
        self.assertEqual(result["measured_words"], 665)
        self.assertEqual(result["matched_words"], 0)
        self.assertEqual(sum(r["measured_words"] for r in result["chapters"]), 665)

    def test_short_empty_and_exact_edges(self):
        for n in (0, 1, 2, 30, 44, 45, 89, 90, 149, 150, 151, 225, 300, 450, 600, 675):
            with self.subTest(n=n):
                rows = f.extract(doc(paragraph("Łódź " * n)))
                covered = set()
                for w in rows:
                    self.assertTrue(0 <= w["start"] < w["end"] <= n)
                    covered.update(range(w["start"], w["end"]))
                    self.assertFalse(
                        any(
                            isinstance(v, bool) or not math.isfinite(v)
                            for v in w["values"].values()
                        )
                    )
                    self.assertEqual(tuple(w["values"]), f.LOCAL_FEATURES)
                self.assertEqual(covered, set(range(n)))
                if n <= 150:
                    self.assertEqual(len(rows), int(n > 0))
        self.assertIsNone(f.compare(dict(units=[]), f.fit_reference([]))["coverage_pct"])

    def test_polish_measurements_abbreviations_and_citations(self):
        text = "Np. podano 3.14 kg, a także 6,5 kg [1]. Tak."
        row = paragraph(text)
        result = f.extract(doc(row))[0]["values"]
        self.assertEqual(result["sentence_length_mean"], row["word_count"] / 2)
        self.assertEqual(result["comma_rate"], 1 / row["word_count"])
        self.assertEqual(result["measurement_rate"], 2 / row["word_count"])
        self.assertEqual(result["citation_rate"], 1 / row["word_count"])
        self.assertEqual(result["numeric_rate"], 5 / row["word_count"])
        self.assertEqual(result["function_word_rate"], 2 / row["word_count"])

    def test_no_metadata_leakage_or_mutation(self):
        d = doc(paragraph("Zastrzeżone słowo " * 35))
        original = deepcopy(d)
        units = f.extract(d)
        self.assertEqual(d, original)
        d.update(id="SECRET", label="machine", discipline="SECRET", spans=[[0, 12]])
        d["paragraphs"][0].update(
            author="SECRET",
            citations=20,
            original="SECRET",
            id="SECRET",
            chapter_type="unclassified",
        )
        altered = f.extract(d)
        self.assertEqual(altered[0]["values"], units[0]["values"])
        self.assertEqual(altered[0]["chapter_type"], "other")
        self.assertNotIn("SECRET", json.dumps(altered))
        self.assertNotIn("Zastrzeżone", json.dumps(altered, ensure_ascii=False))

    def test_exact_token_accounting_and_gaps(self):
        a, b = scored(75, 1.0), scored(75, 3.0)
        a["evidence"].append([0, 2, 2.0])
        a["neural"].update(token_count=76, nll_sum=77.0)
        c = scored(40, 1.5)
        units = f.extract(doc(a, b, paragraph("i o"), c), neural=True)
        self.assertEqual(
            [(u["start"], u["end"], u["opening"]) for u in units],
            [(0, 150, True), (152, 192, False)],
        )
        values = units[0]["values"]
        self.assertEqual(tuple(values), f.LOCAL_FEATURES + f.NEURAL_FEATURES)
        self.assertEqual(values["tokens_per_word"], 151 / 150)
        self.assertAlmostEqual(values["nll_mean"], 302 / 151)
        self.assertAlmostEqual(values["token_loss_sd"], pstdev([1] * 75 + [2] + [3] * 75))
        self.assertEqual(f.compare(dict(units=units), f.fit_reference([]))["measured_words"], 190)
        self.assertEqual(f.extract(doc(paragraph("x")), neural=True), [])
        a["neural"]["nll_sum"] += 1
        with self.assertRaises(ValueError):
            f.extract(doc(a), neural=True)

    def test_partial_window_exact_evidence(self):
        row = scored(300, 0.0)
        for index, token in enumerate(row["evidence"]):
            token[2] = index
        row["neural"]["nll_sum"] = sum(range(300))
        units = f.extract(doc(row), neural=True)
        for w in units:
            values = w["values"]
            self.assertEqual(values["nll_mean"], (w["start"] + w["end"] - 1) / 2)
            self.assertAlmostEqual(values["token_loss_sd"], pstdev(range(w["start"], w["end"])))


class References(unittest.TestCase):
    def test_development_only_and_family_balance(self):
        controls = [record(i, label="historical" if i % 2 else "human") for i in range(1, 6)]
        extra = [
            record(40, partition="test"),
            record(41, partition="calibration"),
            record(42, label="machine"),
            record(43, label="mixed"),
            record(44, label="unknown"),
        ]
        profile = f.fit_reference(controls)
        self.assertEqual(profile, f.fit_reference(controls + extra))
        self.assertEqual(profile["family_count"], 5)
        self.assertEqual(profile["document_count"], 5)
        self.assertNotIn("family1", json.dumps(profile))
        weighted = f.fit_reference(controls + [controls[-1]] * 50)
        self.assertEqual(weighted["family_count"], 5)
        for g in weighted["groups"]:
            self.assertEqual(g["families"], 5)
            self.assertEqual(g["units"], 55)
            self.assertAlmostEqual(g["stats"]["word_length_mean"]["median"], 3)
            self.assertAlmostEqual(g["stats"]["word_length_mean"]["mad"], 1)
        repeated = f.fit_reference([controls[0]] * 50)
        self.assertEqual(repeated["groups"], [])

    def test_fallback_quantiles_and_sparse_reference(self):
        profile = json.loads(json.dumps(f.fit_reference(record(i) for i in range(1, 6))))
        sample = record(7)
        exact = f.compare(sample, profile)
        self.assertEqual(exact["units"][0]["level"], "exact")
        self.assertEqual(exact["units"][0]["families"], 5)
        self.assertAlmostEqual(exact["units"][0]["z"]["word_length_mean"], 4 / 1.4826)
        self.assertNotIn("numeric_rate", exact["units"][0]["z"])
        self.assertEqual(exact["coverage_pct"], 100)
        sample["units"][0]["opening"] = False
        self.assertEqual(f.compare(sample, profile)["units"][0]["level"], "chapter_discipline")
        sample["discipline"] = "law"
        self.assertEqual(f.compare(sample, profile)["units"][0]["level"], "chapter")
        sample["units"][0]["chapter_type"] = "discussion"
        self.assertEqual(f.compare(sample, profile)["units"][0]["level"], "size")
        sample = record(7, words=30)
        self.assertEqual(f.compare(sample, profile)["matched_words"], 0)
        no_variation = f.fit_reference(record(1, family_id=f"F{i}") for i in range(5))
        self.assertEqual(f.compare(record(7), no_variation)["matched_words"], 0)

    def test_overlap_counted_once_and_missing_support(self):
        profile = f.fit_reference(record(i, words=600) for i in range(1, 6))
        sample = dict(
            units=f.extract(doc(paragraph("słowo " * 625), paragraph("koniec " * 4, section="e")))
        )
        result = f.compare(sample, profile)
        self.assertEqual(result["measured_words"], 629)
        self.assertEqual(result["matched_words"], 625)
        self.assertAlmostEqual(result["coverage_pct"], 100 * 625 / 629)

    def test_no_missing_families_or_mixed_schemas(self):
        with self.assertRaises(ValueError):
            f.fit_reference([record(7, family_id="")])
        bad = record(7)
        bad["units"][0]["values"]["label"] = 1.0
        with self.assertRaises(ValueError):
            f.fit_reference([bad])
        neural = record(7, units=f.extract(doc(scored(150, 1.0)), neural=True))
        with self.assertRaises(ValueError):
            f.fit_reference([record(1), neural])
        with self.assertRaises(ValueError):
            f.compare(neural, f.fit_reference([record(1)]))

    def test_transitive_family_author_or_content_support(self):
        controls = [
            record(1, author_id="PRIVATE_AUTHOR", sha256="PRIVATE_HASH"),
            record(2, author_id="private_author", normalized_sha256="SAME_BYTES"),
            record(3, normalized_sha256="same_bytes"),
            record(4, sha256="private_hash"),
            record(5, family_id="FAMILY3"),
            *(record(i) for i in range(6, 10)),
        ]
        profile = f.fit_reference(controls)
        self.assertEqual(profile["family_count"], 5)
        self.assertEqual(profile["document_count"], 9)
        self.assertEqual(f.fit_reference(reversed(controls)), profile)
        for marker in ("PRIVATE_AUTHOR", "PRIVATE_HASH", "SAME_BYTES", "FAMILY3"):
            self.assertNotIn(marker, json.dumps(profile).upper())

    def test_reject_ambiguous_controls_and_paths(self):
        with self.assertRaises(ValueError):
            f.fit_reference([record(1, spans=[[0, 1]])])
        with self.assertRaises(ValueError):
            f.fit_reference([record(1, discipline="/private/source.docx")])
