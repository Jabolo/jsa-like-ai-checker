"""The isolated transfer adapter must never accept a thesis or an unpinned corpus."""

from contextlib import ExitStack
from pathlib import Path
import json
import os
from subprocess import CompletedProcess
import tempfile
import unittest
from unittest.mock import patch

from jsa.remote import _run as _REAL_TRANSPORT
from jsa.research import auxiliary, benchmark, cohort, measurements, pilot, registry as reg
from tests.test_batch import simulated


class Pilot(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.remote = stack.enter_context(patch("jsa.remote._run", side_effect=simulated))
        self.who = stack.enter_context(
            patch(
                "jsa.research.pilot.subprocess.run",
                return_value=CompletedProcess([], 0, "Email:   account@example.invalid\n", ""),
            )
        )
        stack.enter_context(patch.dict(os.environ, JSA_COLAB_ACCOUNT="account@example.invalid"))

    def fixture(self):
        selected = []
        with reg.database(self.root, write=True) as db:
            for i in range(6):
                text = (f"przykład{i} " + "element ") * 28
                meta = reg._metadata(
                    dict(
                        id=f"public-{i}",
                        author_id=f"u{i}",
                        family_id=f"f{i}",
                        sha256=reg.digest(text.encode()),
                        label="human" if i % 2 == 0 else "machine",
                        generator="generator",
                        permissions={"local_analysis": True},
                        source=benchmark.SOURCE,
                        license=benchmark.LICENSE,
                        provenance="fixture",
                        partition=reg.SPLITS[i // 2],
                    ),
                    scope="benchmark",
                )
                reg.insert(db, meta)
                reg.attach(db, meta, auxiliary.fragment(text), trusted_fixture=True)
                selected.append((meta, text, 0))
        mock = patch.object(pilot, "select", return_value=selected)
        mock.start()
        self.addCleanup(mock.stop)
        frozen = pilot.stage(self.root, "test", "public", freeze=True)
        return frozen["input_sha"]

    def test_refuse_real_scope_before_touching_source(self):
        with (
            patch.object(cohort, "load", return_value=({"scope": "thesis"}, [])),
            patch.object(
                benchmark, "_integrity", side_effect=AssertionError("unexpected file read")
            ),
        ):
            with self.assertRaises(ValueError):
                pilot.execute(self.root, "wrong", "case", confirm_sha="0" * 64)
        self.who.assert_not_called()
        self.remote.assert_not_called()

    def test_changed_public_bytes_are_never_sent(self):
        catalog = self.root / "sources/benchmark/smigiel"
        catalog.mkdir(parents=True)
        (catalog / "sample.jsonl").write_text("different")
        with (
            patch.object(
                cohort, "load", return_value=({"scope": "benchmark", "study": "smigiel-main"}, [])
            ),
            patch.object(benchmark, "_integrity"),
        ):
            with self.assertRaisesRegex(ValueError, "publiczny"):
                pilot.stage(self.root, "wrong", "case")
        self.remote.assert_not_called()

    def test_deidentification(self):
        text = "W pracy omówiono tekst. " * 16
        clean, count = pilot.screen(text + " Jan Nowak")
        self.assertNotIn("Jan", clean)
        self.assertNotIn("Nowak", clean)
        self.assertEqual(count, 2)
        for risk in (
            "Jan@example.net",
            "telefon 123 456 789",
            "numer albumu 321456",
            "https://example.net",
            "ORCID",
            "PESEL 11111110000",
            "prof. A",
            "/Users/path",
        ):
            self.assertIsNone(pilot.screen(text + risk))
        self.assertIsNone(pilot.screen("Jan Kowalski " * 40))

    def test_only_digest_matched_session_and_no_stored_remote_grant(self):
        digest = self.fixture()
        plan = pilot.execute(self.root, "test", "public")
        self.assertEqual((plan["plan"]["batches"], plan["plan"]["documents"]), (1, 6))
        with self.assertRaises(PermissionError):
            pilot.execute(self.root, "test", "public", confirm_sha="wrong")
        self.who.assert_not_called()
        self.remote.assert_not_called()
        with patch.dict(os.environ, JSA_COLAB_ACCOUNT="other@example.invalid"):
            with self.assertRaises(PermissionError):
                pilot.execute(self.root, "test", "public", confirm_sha=digest)
        self.remote.assert_not_called()
        result = pilot.execute(self.root, "test", "public", confirm_sha=digest)
        self.assertEqual(result["result"]["computed"], 6)
        sent = self.remote.call_args.args[1]
        self.assertNotIn("public-", json.dumps(sent))
        self.assertNotIn("label", json.dumps(sent))
        self.assertEqual(len({r["section_id"] for r in sent["rows"]}), 6)
        with reg.database(self.root) as db:
            self.assertTrue(all(not r["permissions"]["remote_inference"] for r in reg.all_meta(db)))
        self.assertEqual(
            pilot.execute(self.root, "test", "public", confirm_sha=digest)["plan"]["batches"], 0
        )
        self.remote.assert_called_once()
        receipts = "".join(p.read_text() for p in (self.root / "transfers").glob("*.json"))
        self.assertNotIn("example.invalid", receipts)
        self.assertNotIn("element", receipts)
        measured = measurements.measure(self.root, "test", backend="bielik")
        self.assertEqual(sum(r["covered_words"] for r in measured["partitions"]), plan["words"])
        self.remote.assert_called_once()

    def test_permission_lost_before_masked_upload(self):
        digest = self.fixture()
        actions = []

        def command(name, action, *args, **kwargs):
            actions.append(action)
            if action == "new":
                with reg.database(self.root, write=True) as db:
                    reg.withdraw(db, reg.all_meta(db)[-1]["id"])
            elif action == "upload":
                raise AssertionError("A revoked upload was attempted")
            return ""

        with (
            patch("jsa.remote._run", _REAL_TRANSPORT),
            patch("jsa.remote._cli", side_effect=command),
            self.assertRaises((ValueError, PermissionError)),
        ):
            pilot.execute(self.root, "test", "public", confirm_sha=digest)
        self.assertEqual(actions, ["new", "stop"])
        self.assertFalse(any((self.root / "transfers").glob("*-finished.json")))

    def test_no_retry_if_transfer_interrupted(self):
        digest = self.fixture()
        self.remote.side_effect = RuntimeError("simulated failure")
        with self.assertRaises(RuntimeError):
            pilot.execute(self.root, "test", "public", confirm_sha=digest)
        with self.assertRaises(FileExistsError):
            pilot.execute(self.root, "test", "public", confirm_sha=digest)
        self.remote.assert_called_once()

    def test_budget_and_broken_identity(self):
        digest = self.fixture()
        with patch.object(pilot, "MAX_WORDS", 30):
            with self.assertRaises(PermissionError):
                pilot.execute(self.root, "test", "public", confirm_sha=digest)
        with patch.dict(os.environ, JSA_COLAB_ACCOUNT=""):
            with self.assertRaises(PermissionError):
                pilot.verify_account()
        self.remote.assert_not_called()
