"""Regression cases for permission changes, plan drift and study acceptance."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jsa.remote import _run as _REAL_TRANSPORT
from jsa.research import batch, cohort, measurements as ms, quality, registry as reg, workflow
from tests.test_batch import simulated
from tests.test_research_workflow import add, body, source


class Safeguards(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        mock = patch("jsa.remote._run", side_effect=simulated)
        self.dispatch = mock.start()
        self.addCleanup(mock.stop)
        verify = patch("jsa.research.pilot.verify_account", return_value="approved")
        self.account = verify.start()
        self.addCleanup(verify.stop)
        self.permission = dict(local_analysis=True, remote_inference=True)

    def seed(self):
        with reg.database(self.root, write=True) as db:
            rows = [add(db, i, permissions=self.permission) for i in [1, 3]]
            cohort.freeze(db, "approved", rows, ratios=(1, 0, 0))
        return rows

    def measure(self, budget=2, **options):
        return ms.measure(
            self.root,
            "approved",
            backend="bielik",
            remote=True,
            batch_size=1,
            max_batches=budget,
            **options,
        )

    def test_exact_or_normalized_alias_and_reimport(self):
        with reg.database(self.root, write=True) as db:
            a = add(db, 1, development_only=True)
            b = add(db, 3, text=body(1), permissions=self.permission)
            c = add(db, 5, text=body(1).upper(), permissions=self.permission)
            self.assertFalse(reg.permits(db, b, "remote_inference"))
            self.assertFalse(reg.permits(db, c, "remote_inference"))
            with self.assertRaises(ValueError):
                cohort.freeze(db, "wrong", [b], holdout=("campus",))
            cohort.freeze(db, "approved", [b])
            self.assertEqual(cohort.load(db, "approved")[1][0]["partition"], "development")
            self.assertEqual(reg.withdraw(db, a["id"])["withdrawn"], 3)
            with self.assertRaises(PermissionError):
                add(db, 7, text=body(1), permissions=self.permission)
            with self.assertRaises(PermissionError):
                add(db, 9, text=body(1) + "!", permissions=self.permission)
        with self.assertRaises(ValueError):
            self.measure()
        self.dispatch.assert_not_called()

    def test_locked_subset_when_unassigned_family_has_development_limit(self):
        with reg.database(self.root, write=True) as db:
            add(db, 0, development_only=True)
            add(db, 1, author_id="a0", family_id="linked")
            candidate = add(db, 2, family_id="linked")
            subset = cohort.freeze(db, "sub", [candidate])
            self.assertEqual(subset["partitions"], {"development": 1})
            self.assertIn(
                reg.digest(["author_id", "a0"]), cohort.load(db, "sub")[0]["items"][0]["links"]
            )

    def test_malformed_consent_rejected_before_io(self):
        manifest = self.root / "manifest.jsonl"
        manifest.write_text(
            json.dumps(source(1, path="missing.md")).replace(
                '"local_analysis": true',
                '"local_analysis": true, "remote_inference": false, "remote_inference": true',
            )
        )
        with patch.object(reg, "safe_source", side_effect=AssertionError("premature file access")):
            with self.assertRaisesRegex(ValueError, "Powtórzony"):
                reg.ingest(self.root, self.root, manifest)
        with self.assertRaises(ValueError):
            reg._metadata(dict(source(1, author_id="UNKNOWN"), sha256="0" * 64))

    def test_plan_changed_before_execute_never_exceeds_budget(self):
        self.seed()
        with reg.database(self.root) as db:
            _, rows = cohort.load(db, "approved")
            batch.score([cohort.doc(db, m) for m in rows], self.root / "checkpoints", execute=True)
        self.dispatch.reset_mock()
        original = ms._neural

        def disappear(*args, **kwargs):
            if kwargs["execute"]:
                (self.root / "checkpoints").rename(self.root / "unavailable")
            return original(*args, **kwargs)

        with patch.object(ms, "_neural", side_effect=disappear), self.assertRaises(PermissionError):
            self.measure(budget=1)
        self.dispatch.assert_not_called()

    def test_withdrawal_during_first_batch_stops_the_second_and_publication(self):
        self.seed()

        def revoke(*args):
            with reg.database(self.root, write=True) as db:
                reg.withdraw(db, "doc-3")
            return simulated(*args)

        self.dispatch.side_effect = revoke
        with self.assertRaises((ValueError, PermissionError)):
            self.measure()
        self.dispatch.assert_called_once()
        self.assertEqual(self.account.call_count, 1)
        self.assertFalse(any((self.root / "checkpoints").glob("*.gz")))
        self.assertFalse((self.root / "studies/approved/bielik/development").exists())

    def test_account_rechecked_and_completed_first_part_resumes(self):
        self.seed()
        self.account.side_effect = ["authorized", PermissionError("changed account")]
        with self.assertRaises(PermissionError):
            self.measure()
        self.assertEqual(self.account.call_count, 2)
        self.assertEqual(self.dispatch.call_count, 1)
        self.account.side_effect = None
        resumed = self.measure(budget=1)
        self.assertEqual(resumed["partitions"][0]["neural"]["cached"], 1)
        self.assertEqual(self.dispatch.call_count, 2)
        with self.assertRaises(FileNotFoundError):
            self.measure(reuse={"doc-1": self.root / "absent.json"})
        self.assertEqual(self.dispatch.call_count, 2)

    def _during_startup(self, intervene):
        from subprocess import CompletedProcess

        self.seed()
        actions = []

        def command(name, action, *args, **kwargs):
            actions.append(action)
            if action == "new":
                intervene()
            elif action == "upload":
                raise AssertionError("A revoked upload was attempted")
            return ""

        with (
            patch("jsa.remote._run", _REAL_TRANSPORT),
            patch("jsa.remote.subprocess.run", return_value=CompletedProcess([], 0, "", "")),
            patch("jsa.remote._cli", side_effect=command),
            self.assertRaises((ValueError, PermissionError)),
        ):
            self.measure()
        self.assertEqual(actions, ["new", "stop"])
        self.assertFalse(any((self.root / "checkpoints").glob("*.gz")))

    def test_withdraw_during_gpu_startup(self):
        def revoke():
            with reg.database(self.root, write=True) as db:
                reg.withdraw(db, "doc-1")

        self._during_startup(revoke)

    def test_switch_account_during_gpu_startup(self):
        def switch_account():
            self.account.side_effect = PermissionError("new account")

        self._during_startup(switch_account)

    def test_pending_development_source_is_restrictive(self):
        with reg.database(self.root, write=True) as db:
            meta = reg._metadata(
                dict(source(0, development_only=True), sha256=reg.digest(body(0).encode()))
            )
            reg.insert(db, meta)
            alias = add(db, 2, text=body(0))
            with self.assertRaises(ValueError):
                cohort.freeze(db, "restricted", [alias], holdout=("institution=campus",))
            cohort.freeze(db, "allowed", [alias])
            self.assertEqual(cohort.load(db, "allowed")[1][0]["partition"], "development")

    def test_pending_raw_identity_also_limits_normalized_copies(self):
        both = dict(self.permission, ai_transformation=True)
        with reg.database(self.root, write=True) as db:
            base = add(db, 1, permissions=both)
            copy = add(db, 3, text=body(1).upper(), permissions=both)
            pending = reg._metadata(dict(source(5, development_only=True), sha256=base["sha256"]))
            reg.insert(db, pending)
            self.assertFalse(reg.permits(db, base, "remote_inference"))
            self.assertFalse(reg.permits(db, copy, "remote_inference"))
            self.assertFalse(reg.permits(db, copy, "ai_transformation"))
            cohort.freeze(db, "approved", [copy])
        plan = self.measure(dry_run=True)["partitions"][0]["neural"]
        self.assertEqual((plan["batches"], plan["blocked"]), (0, 1))
        self.dispatch.assert_not_called()

    def test_later_family_link_cannot_reopen_an_evaluated_test(self):
        from jsa.research import experiment as exp, trial

        with reg.database(self.root, write=True) as db:
            cohort.freeze(db, "first", [add(db, i) for i in range(36)])
            cohort.freeze(db, "second", [add(db, i) for i in range(100, 136)])
            a, b = [
                next(
                    x
                    for x in cohort.load(db, k)[1]
                    if x["partition"] == "test" and x["label"] == "historical"
                )
                for k in ("first", "second")
            ]
        ms.measure(self.root, "first")
        exp.fit(self.root, "first")
        exp.evaluate(self.root, "first")
        with reg.database(self.root, write=True) as db:
            add(db, 1000, author_id=a["author_id"], family_id=b["family_id"])
            first, second = [cohort.load(db, k)[0] for k in ("first", "second")]
            self.assertTrue(trial._population(first) & trial._population(second))
        ms.measure(self.root, "second")
        exp.fit(self.root, "second", target_fpr=0.1)
        with self.assertRaises(ValueError):
            trial.fit(self.root, "second", "local")
        with self.assertRaises(ValueError):
            trial.reserve(self.root, [("second", "local")])
        with self.assertRaises(ValueError):
            exp.evaluate(self.root, "second")

    def _withdraw_in_fit(self, phase):
        from jsa.research import experiment as exp

        with reg.database(self.root, write=True) as db:
            cohort.freeze(db, "fitdata", [add(db, i) for i in range(36)])
            key = next(
                x["id"] for x in cohort.load(db, "fitdata")[1] if x["partition"] == "development"
            )
        ms.measure(self.root, "fitdata")
        obj, name = (exp.features, "fit_reference") if phase == "profile" else (exp.stats, "fit")
        real = getattr(obj, name)

        def withdraw(*a, **kw):
            result = real(*a, **kw)
            with reg.database(self.root, write=True) as db:
                reg.withdraw(db, key)
            return result

        with (
            patch.object(obj, name, side_effect=withdraw),
            self.assertRaises((ValueError, PermissionError)),
        ):
            exp.fit(self.root, "fitdata")
        self.assertFalse((self.root / "studies" / "fitdata" / "local" / (phase + ".json")).exists())

    def test_withdraw_in_profile(self):
        self._withdraw_in_fit("profile")

    def test_withdraw_in_model(self):
        self._withdraw_in_fit("model")

    def test_alias_chain_preserves_both_ends_for_any_input_order(self):
        from itertools import permutations

        edges = (("a", "b"), ("b", "c"), ("d", "e"), ("c", "d"), ("x", "y"))
        for records in permutations(edges):
            members = reg.linked_sets(records)
            for letter in "abcde":
                self.assertEqual(members[letter], set("abcde"))
            self.assertEqual(members["y"], set("xy"))

    def test_quality_holdout_needs_known_provenance(self):
        rows = [
            source(0, partition="development", institution="UNKNOWN"),
            source(1, partition="development", generator="unknown"),
            source(3, partition="test", institution="u2", generator="new", language="en"),
        ]
        different = quality.holdouts(rows)
        self.assertEqual(different["generator_family"], [])
        self.assertEqual(different["institution"], [])
        self.assertFalse(
            next(
                g["passed"]
                for g in quality.gates(
                    {"scope": "thesis"}, rows, dict(covered_words=0, total_words=0)
                )
                if g["label"] == "Zakres językowy"
            )
        )
        self.assertFalse(
            quality.holdouts([dict(rows[0], institution="U2"), rows[2]])["institution"]
        )

    def test_one_run_case_uses_just_evaluated_study(self):
        with reg.database(self.root, write=True) as db:
            cohort.freeze(db, "tech", [add(db, i) for i in range(36)])
        output = self.root / "report"
        source_path = self.root / "new.md"
        source_path.write_text("# Wyniki\n\n" + body(133))
        case = dict(
            name="tech",
            backend="local",
            source=source_path,
            discipline="engineering",
            author="unseen",
            family="unseen",
        )
        workflow.run(self.root, [("tech", "local")], output, case=case, execute=True)
        html = (output / "v3.html").read_text()
        self.assertIn("Test prac dyplomowych nie spełnia", html)
        self.assertNotIn("Brak niezależnego testu ustalonego", html)
        self.assertNotIn("potrzebne są kody autora", html)
        self.dispatch.assert_not_called()

    def test_no_read_of_withdrawn_queued_file(self):
        from jsa.research import prepare

        parse = prepare.prepare
        inputs = []
        with reg.database(self.root, write=True) as db:
            for i in (0, 1):
                path = self.root / f"d{i}.md"
                path.write_text("# Wyniki\n\n" + body(i))
                record = reg._metadata(dict(source(i), sha256=reg.digest(path.read_bytes())))
                reg.insert(db, record, path)

        def withdraw(raw, suffix):
            if not inputs:
                with reg.database(self.root, write=True) as db:
                    reg.withdraw(db, "doc-1")
            inputs.append(True)
            return parse(raw, suffix)

        with patch.object(prepare, "prepare", side_effect=withdraw), self.assertRaises(ValueError):
            reg.prepare_pending(self.root)
        self.assertEqual(len(inputs), 1)

    def test_revocation_during_render_prevents_final_export(self):
        from jsa.research import overview

        render = overview.render
        with reg.database(self.root, write=True) as db:
            cohort.freeze(db, "tech", [add(db, i) for i in range(36)])
        output = self.root / "report"

        def withdraw(*a, **kw):
            with reg.database(self.root, write=True) as db:
                reg.withdraw(db, "doc-2")
            return render(*a, **kw)

        with (
            patch.object(overview, "render", side_effect=withdraw),
            self.assertRaises((ValueError, PermissionError)),
        ):
            workflow.run(self.root, [("tech", "local")], output, execute=True)
        self.assertFalse(output.exists())
