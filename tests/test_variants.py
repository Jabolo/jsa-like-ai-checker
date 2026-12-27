"""Private-data gates and exact intervention traces, without a model or server."""

from copy import deepcopy
from hashlib import sha256
import json
import unittest
from unittest.mock import patch

from jsa.extract_v2 import extract
from jsa.parser import WORD_RE
from jsa.research import variants as v


def fixture(content=None):
    if content is None:
        content = "# Wstęp\n\n" + ("Polski tekst wymaga starannej redakcji. " * 10)
        content += "\n\nTabela 1. Opis poufny\n\n" + ("Kolejny akapit dotyczy stylu tekstu. " * 10)
        content += "\n\n# Wyniki\n\n" + ("Łącznie omówiono pięć przykładowych zjawisk. " * 20)
    raw = content.encode()
    sections, rows, _ = extract(raw, ".md")
    return dict(
        id="d1",
        family_id="f1",
        author_id="a1",
        partition="calibration",
        sha256=sha256(raw).hexdigest(),
        permissions=dict(
            local_analysis=True,
            remote_inference=False,
            ai_transformation=True,
            redistribution=False,
        ),
        quality="approved",
        privacy="cleared",
        label="historical",
        sections=sections,
        paragraphs=rows,
    )


def prepare(doc, intervention="A3", percent=25, placement="contiguous", seed=42):
    return v.plan(doc, intervention=intervention, percent=percent, placement=placement, seed=seed)


def apply(doc, proposal, transform):
    return v.run(doc, proposal, transform=transform, generator="example", revision="r1")


def narrative(doc):
    return [
        word for p in doc["paragraphs"] if not p["excluded"] for word in WORD_RE.findall(p["text"])
    ]


class Variants(unittest.TestCase):
    def test_denominators_placements_and_no_input_mutation(self):
        doc = fixture()
        original = deepcopy(doc)
        for placement in v.PLACEMENTS:
            for percent in v.PROPORTIONS[1:]:
                with self.subTest(placement=placement, percent=percent):
                    if (placement == "paragraph" or placement == "chapter") and percent > 50:
                        with self.assertRaises(ValueError):
                            prepare(doc, "A3", percent, placement)
                        continue
                    proposal = prepare(doc, "A3", percent, placement)
                    self.assertEqual(proposal["source_words"], 200)
                    self.assertNotIn("Polski", json.dumps(proposal))
                    self.assertEqual(proposal, prepare(doc, "A3", percent, placement))
                    self.assertEqual(
                        proposal["segments"], prepare(doc, "A2", percent, placement)["segments"]
                    )
                    positions = [
                        i for s in proposal["segments"] for i in range(s["start"], s["end"])
                    ]
                    self.assertEqual(positions, sorted(set(positions)))
                    self.assertEqual(
                        len(positions), 100 if placement == "whole_chapter" else percent * 2
                    )
                    self.assertEqual(len(positions), proposal["treated_source_words"])

                    def expand(text, s):
                        self.assertNotIn("poufny", text)
                        self.assertEqual(
                            WORD_RE.findall(text), narrative(doc)[s["start"] : s["end"]]
                        )
                        return "Opis " + text + " zmieniono."

                    result = apply(doc, proposal, expand)
                    self.assertEqual(len(narrative(result)), 200 + 2 * len(proposal["segments"]))
                    expected = 0
                    for segment in result["provenance"]["trace"]:
                        a, b = segment["output_span"]
                        self.assertEqual(a, segment["start"] + expected)
                        self.assertEqual(b, segment["end"] + expected + 2)
                        self.assertEqual(narrative(result)[a], "Opis")
                        self.assertEqual(narrative(result)[b - 1], "zmieniono")
                        expected += 2
                    self.assertEqual(result["quality"], "pending")
                    self.assertEqual(result["privacy"], "pending")
                    self.assertFalse(any(result["permissions"].values()))
                    for key in ("partition", "family_id", "author_id"):
                        self.assertEqual(result[key], doc[key])
        self.assertEqual(doc, original)

    def test_authorization_and_revalidation(self):
        doc = fixture()
        proposal = prepare(doc)
        for k, bad in (
            ("local_analysis", False),
            ("ai_transformation", 1),
            ("privacy", "pending"),
            ("quality", "pending"),
        ):
            source = deepcopy(doc)
            if k in source["permissions"]:
                source["permissions"][k] = bad
            else:
                source[k] = bad
            with self.assertRaises(PermissionError):
                prepare(source)
            with self.assertRaises(PermissionError):
                v.prompt_requests(source, proposal)
            with self.assertRaises(PermissionError):
                apply(source, proposal, lambda *_: self.fail())
        doc["paragraphs"][0]["text"] += "!"
        with self.assertRaises(ValueError):
            apply(doc, proposal, lambda *_: self.fail())
        proposal["segments"][0]["end"] += 1
        with self.assertRaises(ValueError):
            apply(fixture(), proposal, lambda *_: self.fail())

    def test_invalid_plan_and_model_inputs(self):
        doc = fixture()
        for args in [
            ("A1", 0),
            ("H0", 5),
            ("A0", 25),
            ("A2", 101),
            ("A2", True),
            ("A1", 25, "unknown"),
            ("A1", 5, "chapter", False),
        ]:
            with self.assertRaises(ValueError):
                prepare(doc, *args)
        with self.assertRaises(ValueError):
            prepare(dict(doc, partition="pending"))
        with self.assertRaises(ValueError):
            prepare(fixture("Tabela 1. Nagłówek"))
        with self.assertRaises(ValueError):
            prepare(fixture("Wstęp do pracy."), "A1", 100, "chapters")
        with self.assertRaises(ValueError):
            apply(doc, prepare(doc), None)
        for bad in (None, 1, "", "!!!", "bad\x00"):
            with self.assertRaises(ValueError):
                apply(doc, prepare(doc), lambda *_: bad)

    def test_control_labels_provenance_and_no_change(self):
        doc = fixture()
        for intervention in v.INTERVENTIONS:
            proposal = prepare(doc, intervention, 0 if intervention == "H0" else 100)
            result = apply(doc, proposal, lambda text, _: text)
            self.assertEqual(narrative(result), narrative(doc))
            self.assertFalse(result["changed_spans"])
            if intervention == "H0":
                self.assertEqual(result["label"], doc["label"])
                self.assertEqual(result["spans"], [])
                self.assertEqual(v.prompt_requests(doc, proposal), [])
            else:
                self.assertIn("unchanged_segment", result["quality_flags"])
                self.assertIn("no_new_lexical_material", result["quality_flags"])
                self.assertNotIn(result["label"], ("human", "historical"))

    def test_edit_trace_and_clear_stale_scores(self):
        doc = fixture("Żółta długa ławka.")
        doc["paragraphs"][0].update(neural={"ppl": 1.1}, priority=3, spans=[[0, 3]], tokens=[["x"]])
        proposal = prepare(doc, percent=100)
        changed = apply(doc, proposal, lambda *_: "Żółta ławka!")
        row = changed["paragraphs"][0]
        self.assertIsNone(row["neural"])
        self.assertFalse(any(k in row for k in ("tokens", "priority", "spans")))
        self.assertEqual(changed["spans"], [[0, 2]])
        self.assertEqual(changed["changed_spans"], [])
        edit = changed["provenance"]["trace"][0]
        self.assertEqual(edit["word_edits"], [[1, 2, 1, 1]])
        before = doc["paragraphs"][0]["text"]
        for a, b, c, d in reversed(edit["char_edits"]):
            before = before[:a] + row["text"][c:d] + before[b:]
        self.assertEqual(before, row["text"])
        punct = apply(doc, proposal, lambda text, _: text[:-1] + "!")
        self.assertIn("nonlexical_edit", punct["quality_flags"])
        self.assertFalse(punct["changed_spans"])

    def test_supplied_and_request_binding(self):
        doc = fixture("Wprowadzono drobne zmiany w dokumencie.")
        plan = prepare(doc, percent=100)
        payload = dict(plan_id=plan["plan_id"], replacements={"s1": "Inny krótki tekst."})
        transform = v.supplied(plan, payload)
        result = apply(doc, plan, transform)
        self.assertEqual(result["changed_spans"], [[0, 3]])
        self.assertEqual(result["provenance"]["treated_output_percent"], 100)
        self.assertEqual(result, apply(doc, plan, transform))
        with self.assertRaises(ValueError):
            apply(doc, prepare(doc, "A2", 100), transform)
        for bad in [
            dict(payload, plan_id="bad"),
            dict(payload, replacements={}),
            dict(payload, replacements={"s1": "a", "s2": "b"}),
        ]:
            with self.assertRaises(ValueError):
                v.supplied(plan, bad)
        for code in ("A4", "A5", "A6"):
            p = prepare(doc, code, 100)
            with self.assertRaises(ValueError):
                v.prompt_requests(doc, p)
            prompts = v.prompt_requests(doc, p, inputs={"s1": "Notatka testowa"})
            self.assertIn("Notatka testowa", prompts[0]["prompt"])
            self.assertNotIn("Wprowadzono", prompts[0]["prompt"])

    def test_derivative_recomputed_pii_and_equivalent_normalization(self):
        from jsa.research.prepare import prepare as prepare_document

        content = "Kontakt do redakcji na redakcja@example.org."
        doc = fixture("Zaproponowano edycję akapitu.")
        updated = apply(doc, prepare(doc, percent=100), lambda *_: content)
        comparison = prepare_document(content.encode(), ".md")
        for key in ("normalized_sha256", "pii_counts", "word_count"):
            self.assertEqual(updated[key], comparison[key])
        self.assertIn("pii_detected", updated["quality_flags"])
        self.assertFalse(updated["independence"])


class Loopback(unittest.TestCase):
    def setUp(self):
        self.doc = fixture("Zbadano jakość tekstu.")
        self.p = prepare(self.doc, percent=100)
        self.identity = dict(generator="przyklad:1", revision="b" * 64)
        self.entry = dict(digest="b" * 64, name="przyklad:1", size=500, details={"format": "gguf"})
        self.answer = dict(
            done=True, done_reason="stop", response="Oceniono jakość tekstu.", model="przyklad:1"
        )

    def adapter(self):
        return v.ollama(self.doc, self.p, offline_confirmed=True, **self.identity)

    @patch.object(v, "HTTPConnection")
    def test_offline_confirmation_and_pinned_digest(self, connect):
        with self.assertRaises(PermissionError):
            v.ollama(self.doc, self.p, **self.identity)
        for bad in (
            dict(generator="model:cloud"),
            dict(generator="http://example.org"),
            dict(revision="latest"),
        ):
            with self.assertRaises(ValueError):
                v.ollama(self.doc, self.p, offline_confirmed=True, **{**self.identity, **bad})
        adapter = self.adapter()
        with self.assertRaises(ValueError):
            apply(self.doc, self.p, adapter)
        self.doc["privacy"] = "pending"
        with self.assertRaises(PermissionError):
            adapter("Zbadano jakość tekstu.", self.p["segments"][0])
        connect.assert_not_called()

    @patch.object(v, "_loopback")
    def test_local_checks_precede_generation(self, request):
        for bad in (
            dict(self.entry, digest="x"),
            dict(self.entry, remote_host="remote"),
            dict(self.entry, size=0),
        ):
            request.return_value = {"models": [bad]}
            with self.assertRaises(RuntimeError):
                v.run(self.doc, self.p, transform=self.adapter(), **self.identity)
            request.assert_called_once_with("/api/tags")
            request.reset_mock()
        request.side_effect = [
            {"models": [self.entry]},
            self.entry,
            dict(self.answer, done_reason="length"),
        ]
        with self.assertRaises(RuntimeError):
            v.run(self.doc, self.p, transform=self.adapter(), **self.identity)

    @patch.object(v, "HTTPConnection")
    def test_fixed_address_prompt_provenance_and_no_redirects(self, connect):
        conn = connect.return_value
        response = conn.getresponse.return_value
        response.status = 307
        with self.assertRaises(RuntimeError):
            v.run(self.doc, self.p, transform=self.adapter(), **self.identity)
        conn.request.assert_called_once()
        response.status = 200
        response.read.side_effect = [
            json.dumps(x).encode()
            for x in (
                {"models": [self.entry]},
                self.entry,
                self.answer,
                {"models": [self.entry]},
                self.entry,
            )
        ]
        result = v.run(self.doc, self.p, transform=self.adapter(), **self.identity)
        self.assertEqual(result["paragraphs"][0]["text"], self.answer["response"])
        self.assertEqual(connect.call_count, 6)
        self.assertTrue(all(c.args == ("127.0.0.1", 11434) for c in connect.call_args_list))
        self.assertEqual(conn.close.call_count, 6)
        self.assertNotIn("Zbadano", json.dumps(result["provenance"]))
        self.assertIn("prompt_sha256", json.dumps(result["provenance"]))

    @patch.object(v, "_loopback")
    def test_abort_if_alias_changes_during_generation(self, request):
        request.side_effect = [
            {"models": [self.entry]},
            self.entry,
            self.answer,
            {"models": [dict(self.entry, digest="c" * 64)]},
        ]
        with self.assertRaises(RuntimeError):
            v.run(self.doc, self.p, transform=self.adapter(), **self.identity)
