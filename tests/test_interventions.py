"""Registry integration with synthetic records. No model or network access."""

import argparse
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import yaml

from jsa.research import cohort, interventions, registry as reg, variants
from jsa.research.prepare import prepare


_BASE = "Próba językowa dotyczy słownictwa spotykanego w polskich esejach. " * 12
_EDIT = "Redakcja tekstu zmienia sposób opisu zagadnienia."
_SPEC = dict(intervention="A2", percent=100, generator="test-model", revision="fixture-v1")


class InterventionsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "research"
        self.path = Path(tmp.name) / "pilot.yaml"
        self.parser = argparse.ArgumentParser()
        self.parser.add_argument("--json", action="store_true")
        interventions.register(self.parser.add_subparsers(required=True))
        self.recipe = dict(dataset="pilot", base_id="base", variants=[dict(_SPEC)])
        self.save()
        # Any attempt to contact even the local runtime fails the test.
        transport = patch.object(variants, "_loopback", side_effect=AssertionError("network"))
        transport.start()
        self.addCleanup(transport.stop)

    def save(self):
        self.path.write_text(yaml.safe_dump(self.recipe), encoding="utf-8")

    def submit(self, *flags):
        args = self.parser.parse_args(["--json", "variants", "--plan", str(self.path), *flags])
        self.assertTrue(args.json)
        self.assertIs(args.handler, interventions.handler)
        return args.handler(args, self.root)

    def source(self, key="base", text=_BASE, *, approval=True, permission=True, partition=None):
        raw = ("# Wyniki\n\n" + text.rstrip()).encode()
        record = reg._metadata(
            dict(
                id=key,
                family_id="f-" + key,
                author_id="a-" + key,
                label="historical",
                year=2020,
                source="fixture",
                license="synthetic",
                provenance="fixture",
                language="pl",
                discipline="language",
                sha256=reg.digest(raw),
                partition=partition,
                permissions=dict(
                    local_analysis=True,
                    remote_inference=True,
                    ai_transformation=permission,
                    redistribution=True,
                ),
            )
        )
        with reg.database(self.root, write=True) as db:
            reg.insert(db, record)
            reg.attach(db, record, prepare(raw, ".md"))
            if approval:
                reg.approve(db, key, record["prepared_sha"], "fixture")
        return record

    def split(self, ratios=(1, 0, 0), name="pilot"):
        with reg.database(self.root, write=True) as db:
            cohort.freeze(db, name, reg.all_meta(db), ratios=ratios)

    def respond(self, value=_EDIT, *, bound=True, index=0):
        payload = {"replacements": {"s1": value}}
        if bound:
            payload["plan_id"] = self.submit()["plans"][index]["plan_id"]
        path = self.path.with_name(f"response-{index}.json")
        path.write_bytes(reg.encode(payload))
        self.recipe["variants"][index]["responses"] = path.name
        self.save()
        return path

    def test_preview_commit_review_inheritance_and_withdrawal(self):
        base = self.source()
        self.split()
        report = self.submit()
        self.assertEqual(self.submit("--dry-run", "--json"), report)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["plans"][0]["segments"], ["s1"])
        self.assertNotIn("Próba", str(report))
        with reg.database(self.root) as db:
            self.assertEqual(len(reg.all_meta(db)), 1)
        with self.assertRaises(ValueError):
            self.submit("--execute")
        file = self.respond()
        report = self.submit("--execute")
        self.assertEqual(report["created"], 1)
        self.assertNotIn("Redakcja", str(report))
        key = report["items"][0]["id"]
        with reg.database(self.root, write=True) as db:
            saved = reg.get(db, key, full=True)
            self.assertEqual(saved["partition"], "development")
            self.assertEqual(saved["parent_id"], "base")
            self.assertTrue(saved["development_only"])
            for name in ("family_id", "author_id", "discipline", "year", "language", "license"):
                self.assertEqual(saved[name], base[name])
            self.assertFalse(saved["independence"])
            self.assertEqual([saved["quality"], saved["privacy"]], ["pending"] * 2)
            self.assertEqual(
                saved["permissions"], {p: p == "local_analysis" for p in reg.PERMISSIONS}
            )
            trace = saved["experiment_trace"]
            self.assertEqual(
                trace["condition"]["responses"], reg.digest(json.loads(file.read_bytes()))
            )
            self.assertEqual(trace["source_prepared_sha"], base["prepared_sha"])
            self.assertEqual(saved["provenance"], "trace:" + reg.digest(trace))
            self.assertEqual(trace["recipe_sha"], report["recipe_sha"])
            self.assertEqual(saved["spans"], [trace["trace"][0]["output_span"]])
            self.assertTrue(saved["changed_spans"])
            self.assertEqual(reg.get(db, "base")["prepared_sha"], base["prepared_sha"])
            self.assertEqual(len(cohort.load(db, "pilot")[1]), 1)
            with self.assertRaises(PermissionError):
                cohort.freeze(db, "pending", reg.all_meta(db))
            reg.approve(db, key, saved["prepared_sha"], "fixture")
            cohort.freeze(db, "paired", reg.all_meta(db), ratios=(0, 0, 1))
            self.assertEqual(
                {m["partition"] for m in cohort.load(db, "paired")[1]}, {"development"}
            )
            self.assertEqual(reg.withdraw(db, "base")["withdrawn"], 2)

    def test_source_guard_precedes_file_access(self):
        self.source(approval=False)
        self.source("no-rights", permission=False)
        self.recipe["variants"][0]["responses"] = "absent.json"
        for key in ("base", "no-rights"):
            self.recipe["base_id"] = key
            self.save()
            with self.assertRaises(PermissionError):
                self.submit("--execute", "--freeze-recipe")

    def test_hidden_test_without_predeclaration_is_unavailable(self):
        self.source()
        self.split((0, 0, 1))
        for flags in ((), ("--execute",), ("--execute", "--export-prompts")):
            with self.assertRaises(PermissionError):
                self.submit(*flags)
        with self.assertRaises(ValueError):
            self.submit("--execute", "--freeze-recipe")
        self.recipe["dataset"] = "new"
        self.save()
        with self.assertRaises(ValueError):
            self.submit("--execute", "--freeze-recipe")

    def test_predeclared_replay_checks_all_conditions_and_inputs(self):
        self.source()
        file = self.respond(bound=False)
        preview = self.submit("--freeze-recipe")
        self.assertIsNone(preview["partition"])
        self.assertIsNone(preview["plans"][0]["plan_id"])
        initial = self.submit("--execute", "--freeze-recipe")
        self.assertEqual(initial["recipe_sha"], preview["recipe_sha"])
        self.assertTrue(initial["predeclared"])
        self.recipe["dataset"] = "alternative"
        self.save()
        with self.assertRaises(PermissionError):
            self.submit("--execute", "--freeze-recipe")
        self.recipe["dataset"] = "pilot"
        self.save()
        self.split((0, 0, 1))
        with self.assertRaises(PermissionError):
            self.submit("--execute", "--export-prompts")
        self.recipe["variants"][0]["seed"] = 14
        self.save()
        with self.assertRaises(PermissionError):
            self.submit("--execute")
        del self.recipe["variants"][0]["seed"]
        self.save()
        initial_bytes = file.read_bytes()
        file.write_bytes(reg.encode({"replacements": {"s1": "Inna podmiana."}}))
        with self.assertRaises(PermissionError):
            self.submit("--execute")
        file.write_bytes(initial_bytes)
        result = self.submit("--execute")
        self.assertEqual(result["recipe_sha"], initial["recipe_sha"])
        with reg.database(self.root) as db:
            variant = reg.get(db, result["items"][0]["id"], full=True)
            self.assertEqual(variant["partition"], "test")
            self.assertFalse(variant["development_only"])
            self.assertEqual(variant["experiment_trace"]["plan"]["partition"], "test")
        with self.assertRaises(ValueError):
            self.submit("--execute")

    def test_preregistered_response_with_development_allocation(self):
        self.source()
        self.respond(bound=False)
        self.submit("--execute", "--freeze-recipe")
        self.split()
        self.assertEqual(self.submit("--execute")["partition"], "development")

    def test_opened_evaluation_blocks_generation(self):
        self.source()
        self.respond(bound=False)
        self.submit("--execute", "--freeze-recipe")
        self.split((0, 1, 0))
        self.assertEqual(self.submit()["partition"], "calibration")
        with reg.database(self.root, write=True) as db:
            token = cohort.load(db, "pilot")[0]["items"][0]["links"][0]
            db.execute(
                "INSERT INTO evaluations VALUES(?,?,?,?)", (token, "model", "pilot", reg.now())
            )
        with self.assertRaises(PermissionError):
            self.submit("--execute")

    def test_private_export_requires_execution_and_never_overwrites(self):
        self.source()
        self.split()
        self.submit("--export-prompts")
        self.assertFalse((self.root / "requests").exists())
        result = self.submit("--execute", "--export-prompts")
        target = Path(result["requests"])
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("Próba", str(result))
        self.assertIn("Próba", json.loads(target.read_bytes())[0][0]["prompt"])
        with self.assertRaises(FileExistsError):
            self.submit("--execute", "--export-prompts")

    def test_atomic_cross_partition_guard(self):
        self.source()
        self.source("other", _EDIT, partition="test")
        self.split()
        self.recipe["variants"].insert(0, dict(intervention="H0", percent=0))
        self.save()
        self.respond(index=1)
        with self.assertRaisesRegex(ValueError, "koliduje"):
            self.submit("--execute")
        with reg.database(self.root) as db:
            self.assertEqual(len(reg.all_meta(db)), 2)
            self.assertFalse(
                db.execute("SELECT id FROM audit WHERE action='generate-variants'").fetchall()
            )

    def test_reject_near_copy_from_another_partition(self):
        self.source()
        text = " ".join(f"Wyraz{index}" for index in range(150))
        self.source("other", text, partition="test")
        self.split()
        self.respond(text + " uzupełnienie")
        with self.assertRaisesRegex(ValueError, "niemal kopią"):
            self.submit("--execute")
        with reg.database(self.root) as db:
            self.assertEqual(len(reg.all_meta(db)), 2)

    def test_integrated_cli_preview_and_private_review(self):
        from jsa.cli import main

        self.source()
        self.split()
        self.respond()
        output = StringIO()
        with patch.dict(os.environ, {"JSA_HOME": str(self.root.parent)}), redirect_stdout(output):
            self.assertEqual(
                main(["corpus", "variants", "--plan", str(self.path), "--execute", "--json"]), 0
            )
            report = json.loads(output.getvalue())
            target = self.root / "private-review.json"
            self.assertEqual(
                main(
                    [
                        "corpus",
                        "review",
                        "--id",
                        report["items"][0]["id"],
                        "--private-preview",
                        str(target),
                        "--json",
                    ]
                ),
                0,
            )
        self.assertNotIn("Redakcja", output.getvalue())
        private = json.loads(target.read_bytes())
        self.assertEqual(private["info"]["format"], "variant")
        self.assertEqual(private["experiment_trace"]["recipe_sha"], report["recipe_sha"])

    def test_revalidate_before_commit(self):
        self.source()
        self.split()
        path = self.respond()
        run = variants.run

        def tamper(*args, **kwargs):
            path.write_bytes(reg.encode({"replacements": {}}))
            return run(*args, **kwargs)

        with patch.object(variants, "run", side_effect=tamper), self.assertRaises(ValueError):
            self.submit("--execute")
        with reg.database(self.root) as db:
            self.assertEqual(len(reg.all_meta(db)), 1)

    def test_control_and_editor_do_not_assert_additional_human_labels(self):
        self.source()
        self.split()
        self.recipe["variants"] = [
            dict(intervention="H0", percent=0),
            dict(_SPEC, intervention="H1"),
        ]
        self.save()
        self.respond(index=1)
        saved = self.submit("--execute")["items"]
        self.assertEqual([r["label"] for r in saved], ["historical", "unknown"])
        with reg.database(self.root) as db:
            base = reg.get(db, "base")
            control = reg.get(db, saved[0]["id"])
            self.assertEqual(control["normalized_sha256"], base["normalized_sha256"])
            self.assertTrue(reg.permits(db, base, "remote_inference"))
            self.assertFalse(reg.permits(db, control, "remote_inference"))

    def test_no_next_ollama_segment_after_withdrawal(self):
        self.source(text=_BASE + "\n\n" + _BASE)
        self.split()
        spec = self.recipe["variants"][0]
        spec.update(provider="ollama", generator="fixture:local", revision="a" * 64)
        self.save()
        calls = []

        def generate(path, payload):
            self.assertEqual(path, "/api/generate")
            if not calls:
                with reg.database(self.root, write=True) as db:
                    reg.withdraw(db, "base")
            calls.append(path)
            return dict(model="fixture:local", done=True, done_reason="stop", response=_EDIT)

        with (
            patch.object(variants, "_verify_local"),
            patch.object(variants, "_loopback", side_effect=generate),
            self.assertRaises((PermissionError, ValueError)),
        ):
            self.submit("--execute", "--ollama-offline")
        self.assertEqual(calls, ["/api/generate"])

    def test_model_requires_explicit_offline_confirmation_and_pinned_identity(self):
        self.source()
        self.split()
        spec = self.recipe["variants"][0]
        spec.update(provider="ollama", generator="fixture:local", revision="a" * 64)
        self.save()
        self.submit()
        with self.assertRaises(PermissionError):
            self.submit("--execute")
        spec["generator"] = "fixture:cloud"
        self.save()
        with self.assertRaises(ValueError):
            self.submit("--execute", "--ollama-offline")
        spec["generator"] = "fixture:local"
        self.save()
        with patch.object(variants, "ollama", return_value=lambda text, seg: _EDIT):
            result = self.submit("--execute", "--ollama-offline")
        with reg.database(self.root) as db:
            saved = reg.get(db, result["items"][0]["id"], full=True)
            self.assertTrue(saved["generator"].startswith("model-"))
            self.assertEqual(saved["experiment_trace"]["generator"], "fixture:local")

    def test_strict_files_and_unbound_payloads(self):
        self.source()
        self.split()
        file = self.respond(bound=False)
        with self.assertRaises(ValueError):
            self.submit("--execute")
        link = file.with_name("link.json")
        link.symlink_to(file)
        for name in (str(file), "../x.json", link.name):
            self.recipe["variants"][0]["responses"] = name
            self.save()
            with self.assertRaises(ValueError):
                self.submit()
        for bad in ("a: 1\na: 2", "id: &text hasło\nname: *text", "id: [hasło"):
            self.path.write_text(bad)
            with self.assertRaises(ValueError) as error:
                self.submit()
            self.assertNotIn("hasło", str(error.exception))

    def test_paired_material_is_mandatory(self):
        self.source()
        self.split()
        self.recipe["variants"][0]["intervention"] = "A5"
        self.save()
        self.respond()
        with self.assertRaises(ValueError):
            self.submit("--execute")
        path = self.path.with_name("inputs.json")
        path.write_bytes(reg.encode({"s1": "Opis dotyczy polskich esejów."}))
        self.recipe["variants"][0]["inputs"] = path.name
        self.save()
        self.assertEqual(self.submit("--execute")["items"][0]["label"], "machine")

    def test_derivative_alias_cannot_expand_permissions_or_partition(self):
        self.source()
        self.split()
        text = (_EDIT + " ") * 12
        self.respond(value=text)
        original = self.submit("--execute")["items"][0]["id"]
        self.source(key="reimported", text=text)
        with reg.database(self.root, write=True) as db:
            alias = reg.get(db, "reimported")
            self.assertEqual(reg.get(db, original)["normalized_sha256"], alias["normalized_sha256"])
            self.assertFalse(reg.permits(db, alias, "remote_inference"))
            self.assertFalse(reg.permits(db, alias, "ai_transformation"))
            with self.assertRaises(ValueError):
                cohort.freeze(db, "new", [alias], holdout=("discipline=language",))

    def test_preregistration_rejects_near_copy_of_assigned_work(self):
        text = " ".join(f"Wyraz{i}" for i in range(150))
        self.source(text=text)
        self.split((0, 0, 1))
        self.source(key="near_copy", text=text + " uzupełnienie")
        self.recipe.update(base_id="near_copy", dataset="copy_retest")
        self.respond(bound=False)
        with self.assertRaises(ValueError):
            self.submit("--execute", "--freeze-recipe")


if __name__ == "__main__":
    unittest.main()
