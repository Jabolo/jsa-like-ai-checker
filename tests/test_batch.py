"""Private batch invariants with an entirely synthetic, offline scorer."""

from copy import deepcopy
import gzip
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from jsa import cache, extract_v2, model, passages, v2
from jsa.research import batch


def document(key, word="przykład"):
    raw = (
        "# Prywatny tytuł\n\n"
        + (word + " ") * 15
        + "\n\n"
        + "krótki\n\n"
        + "Tabela 1. wyłączona\n\n"
        + "## Inny temat\n\n"
        + ("inne " * 12)
    ).encode()
    sections, rows, _ = extract_v2.extract(raw, ".md")
    return dict(
        id=key,
        sha256=cache.digest(raw),
        permissions=dict(
            local_analysis=True,
            remote_inference=True,
            ai_transformation=False,
            redistribution=False,
        ),
        quality="approved",
        privacy="cleared",
        sections=sections,
        paragraphs=rows,
    )


def simulated(folder, data, upload_guard=None):
    rows = data["rows"]
    sections = [{"id": k} for k in dict.fromkeys(p["section_id"] for p in rows)]

    def signals(text, *_):
        # The value exposes cross-context contamination without actual inference.
        for m in re.finditer(r"\S+", text):
            yield m.span(), (len(text) / 100, 1.0, 0.2, 0.4)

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


class BatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.directory = self.root / "private"
        mock = patch("jsa.remote._run", side_effect=simulated)
        self.runner = mock.start()
        self.addCleanup(mock.stop)
        self.docs = [document("anon-AA"), document("anon-BB", "obserwacja")]

    def full(self):
        doc = deepcopy(self.docs[0])
        meta = extract_v2.measure(self.root, doc["sections"], doc["paragraphs"])
        meta.update(
            source_sha256=doc["sha256"],
            schema_version=4,
            analyst_release=v2.RELEASE,
            report_mode="full",
            context_mode="sekcja",
        )
        self.runner.reset_mock()
        return dict(meta=meta, sections=doc["sections"], paragraphs=doc["paragraphs"])

    def test_isolated_contexts_and_resume(self):
        original = deepcopy(self.docs)
        plan = batch.score(self.docs, self.directory)
        self.assertEqual(self.docs, original)
        self.assertEqual((plan["batches"], plan["missing"], plan["computed"]), (1, 2, 0))
        self.assertFalse(self.directory.exists())
        self.runner.assert_not_called()
        result = batch.score(self.docs, self.directory, execute=True)
        self.assertEqual(result["computed"], 2)
        self.runner.assert_called_once()
        data = self.runner.call_args.args[1]
        self.assertEqual([p["section_id"] for p in data["rows"]], [0, 0, 1, 2, 2, 3])
        self.assertTrue(all(p["evidence"] and not p["short_paragraph"] for p in data["rows"]))
        for word in ("anon-AA", "anon-BB", "Prywatny", "Tabela", "wyłączona", "privacy", "sha256"):
            self.assertNotIn(word, str(data))
        for d in self.docs:
            first, short, caption, other = d["paragraphs"]
            self.assertAlmostEqual(
                first["neural"]["nll_mean"], len(first["text"] + "\n\n" + short["text"]) / 100
            )
            self.assertAlmostEqual(other["neural"]["nll_mean"], len(other["text"]) / 100)
            self.assertIsNone(short["neural"])
            self.assertIn("Za mało", short["reason"])
            self.assertIsNone(caption["neural"])
            self.assertEqual(caption["kind"], "caption")
            self.assertEqual(len(passages.word_losses(first)), first["word_count"])
        self.assertEqual(self.directory.stat().st_mode & 0o777, 0o700)
        files = list(self.directory.iterdir())
        self.assertEqual(len(files), 2)
        for f in files:
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)
            text = gzip.decompress(f.read_bytes()).decode()
            for word in (
                "anon-",
                "Prywatny",
                "przykład",
                "obserwacja",
                "inne",
                "tokens",
                "privacy",
            ):
                self.assertNotIn(word, text)
            self.assertEqual(json.loads(text)["signature"], result["signature"])
        for d in original:
            d["permissions"]["remote_inference"] = False
        resume = batch.score(original, self.directory, execute=True, cache_only=True)
        self.assertEqual((resume["cached"], resume["computed"]), (2, 0))
        self.assertEqual(
            json.dumps([p["paragraphs"] for p in self.docs], sort_keys=True),
            json.dumps([p["paragraphs"] for p in original], sort_keys=True),
        )
        self.runner.assert_called_once()

    def test_preflight_has_no_side_effects(self):
        for key, value in (
            ("privacy", "pending"),
            ("quality", "pending"),
            ("permissions", {"local_analysis": 1, "remote_inference": True}),
            ("permissions", {"local_analysis": True, "remote_inference": 1}),
            ("permissions", {"local_analysis": True}),
        ):
            docs = deepcopy(self.docs)
            docs[-1][key] = value
            self.assertEqual(batch.score(docs, self.directory)["blocked"], 1)
            with self.assertRaises(PermissionError):
                batch.score(docs, self.directory, execute=True, batch_size=1)
        with self.assertRaises(PermissionError):
            batch.score(self.docs, self.directory, execute=True, cache_only=True)
        for opts in (
            dict(batch_size=0),
            dict(max_words=20),
            dict(execute="false"),
            dict(reuse={"unknown": "invalid"}),
        ):
            with self.assertRaises(ValueError):
                batch.score(self.docs, self.directory, **opts)
        with self.assertRaises(ValueError):
            batch.score(self.docs * 2, self.directory, execute=True)
        self.runner.assert_not_called()
        self.assertFalse(self.directory.exists())

    def test_resume_after_second_batch_fails(self):
        self.docs.append(document("anon-CC", "kolejny"))
        original = deepcopy(self.docs)

        def fail_second(*args):
            if self.runner.call_count == 2:
                raise RuntimeError("offline")
            return simulated(*args)

        self.runner.side_effect = fail_second
        with self.assertRaisesRegex(RuntimeError, "offline"):
            batch.score(self.docs, self.directory, execute=True, max_words=56)
        self.assertEqual(len(list(self.directory.iterdir())), 2)
        self.assertEqual(self.docs, original)
        resume = batch.score(self.docs, self.directory, execute=True, batch_size=1)
        self.assertEqual((resume["cached"], resume["computed"]), (2, 1))
        self.assertEqual(self.runner.call_count, 3)
        self.assertIn("kolejny", str(self.runner.call_args))
        self.assertNotIn("przykład", str(self.runner.call_args))

    def test_corrupt_checkpoint_does_not_trigger_upload(self):
        batch.score(self.docs, self.directory, execute=True)
        f = next(self.directory.iterdir())
        record = json.loads(gzip.decompress(f.read_bytes()))
        record["scores"][0]["neural"]["ppl"] = 1.0
        f.write_bytes(gzip.compress(json.dumps(record).encode()))
        with self.assertRaisesRegex(ValueError, "uszkodzony"):
            batch.score(self.docs, self.directory, execute=True)
        self.runner.assert_called_once()

    def test_signature_and_input_invalidation(self):
        batch.score(self.docs, self.directory, execute=True)
        with patch.object(model, "MODEL_REVISION", "new"):
            self.assertEqual(batch.score(self.docs, self.directory)["missing"], 2)
        self.docs[0]["paragraphs"][1]["text"] = "zmieniony"
        self.docs[1]["paragraphs"][1]["section_id"] = self.docs[1]["sections"][1]["id"]
        self.assertEqual(batch.score(self.docs, self.directory)["missing"], 2)
        with self.assertRaises(PermissionError):
            batch.score(self.docs, self.directory, execute=True, cache_only=True)
        self.runner.assert_called_once()

    def test_verified_local_reuse(self):
        full = self.full()
        path = self.root / "full.json"
        doc = self.docs[0]
        doc["permissions"]["remote_inference"] = False
        reuse = {doc["id"]: path}
        for fields in (
            {"source_sha256": "0" * 64},
            {"model_revision": "wrong"},
            {"mixed_runtime": True},
            {"context_mode": "akapit"},
            {"report_mode": "aggregate"},
            {"schema_version": 3},
            {"stride": 1},
        ):
            candidate = deepcopy(full)
            candidate["meta"].update(fields)
            path.write_text(json.dumps(candidate))
            with self.assertRaises(ValueError):
                batch.score([doc], self.directory, reuse=reuse, execute=True)
        for key, value in (("text", "zmiana"), ("section_id", doc["sections"][1]["id"])):
            candidate = deepcopy(full)
            candidate["paragraphs"][1][key] = value
            path.write_text(json.dumps(candidate))
            with self.assertRaises(ValueError):
                batch.score([doc], self.directory, reuse=reuse, execute=True)
        for key, value in (("ppl", 3), ("top10_rate", 101), ("nll_sum", 0), ("token_count", 50)):
            candidate = deepcopy(full)
            candidate["paragraphs"][0]["neural"][key] = value
            path.write_text(json.dumps(candidate))
            with self.assertRaises(ValueError):
                batch.score([doc], self.directory, reuse=reuse, execute=True)
        self.assertFalse(self.directory.exists())
        path.write_text(json.dumps(full))
        result = batch.score([doc], self.directory, reuse=reuse, execute=True, cache_only=True)
        self.assertEqual((result["cached"], result["reused"], result["computed"]), (0, 1, 0))
        self.assertEqual(doc["paragraphs"][0]["neural"], full["paragraphs"][0]["neural"])
        doc["permissions"]["local_analysis"] = False
        with self.assertRaises(PermissionError):
            batch.score([doc], self.directory, execute=True, cache_only=True)
        self.runner.assert_not_called()

    def test_explicit_reuse_not_ignored_on_cache_hit(self):
        full = self.full()
        path = self.root / "full.json"
        doc = self.docs[0]
        reuse = {doc["id"]: path}
        path.write_text(json.dumps(full))
        batch.score([doc], self.directory, reuse=reuse, execute=True)
        self.assertEqual(batch.score([doc], self.directory, reuse=reuse)["cached"], 1)
        full["paragraphs"][0]["neural"]["top10_rate"] = 0
        path.write_text(json.dumps(full))
        with self.assertRaisesRegex(ValueError, "Rozbieżne"):
            batch.score([doc], self.directory, reuse=reuse, execute=True)
        self.runner.assert_not_called()

    def test_reuse_rejects_runtime_change_or_collapsed_positions(self):
        full = self.full()
        path = self.root / "full.json"
        doc = self.docs[0]
        reuse = {doc["id"]: path}
        full["meta"]["runtime"] = {"torch": "simulated-1"}
        path.write_text(json.dumps(full))
        batch.score([doc], self.directory, reuse=reuse, execute=True)
        for runtime in ("simulated-2", "simulated-1"):
            altered = deepcopy(full)
            altered["meta"]["runtime"] = {"torch": runtime}
            if runtime == "simulated-1":
                paragraph = altered["paragraphs"][0]
                paragraph["evidence"] = [[0, 1, token[2]] for token in paragraph["evidence"]]
            path.write_text(json.dumps(altered))
            with self.assertRaises(ValueError):
                batch.score([doc], self.directory, reuse=reuse, execute=True)
        self.runner.assert_not_called()

    def test_invalid_remote_measurements_never_published(self):
        def bad(*args):
            result = simulated(*args)
            result["rows"][-1]["neural"]["evidence"][0] = [0, 999, 1.0]
            return result

        self.runner.side_effect = bad
        with self.assertRaises(ValueError):
            batch.score(self.docs, self.directory, execute=True)
        self.assertFalse(list(self.directory.iterdir()))
        self.assertTrue(all(not p["neural"] for d in self.docs for p in d["paragraphs"]))
