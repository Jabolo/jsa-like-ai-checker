"""Synthetic-only integration tests. No user files or network required."""

from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jsa.cli import main
from jsa.research import (
    auxiliary,
    cohort,
    experiment as exp,
    measurements as ms,
    quality,
    reader,
    registry as reg,
    trial,
    workflow,
)


def body(i):
    if i % 2:
        return " ".join(f"w{j} z tekstu{i} oraz obiekt{i}." for j in range(18))
    return " ".join(
        f"Wartość{i} to symbol{j}, który {i + j} oznacza próbkę {i}." for j in range(10)
    )


def source(i, **changes):
    return dict(
        dict(
            id=f"doc-{i}",
            author_id=f"a{i}",
            family_id=f"f{i}",
            year=2018,
            label="machine" if i % 2 else "historical",
            generator="model-a" if i % 2 else "human",
            independence=False,
            provenance="synthetic",
            license="synthetic",
            source="fixture",
            permissions={"local_analysis": True},
            language="pl",
            degree="master",
            discipline="engineering",
            institution="campus",
        ),
        **changes,
    )


def add(db, i, *, text=None, scope="thesis", **changes):
    t = text or body(i)
    meta = reg._metadata(dict(source(i, **changes), sha256=reg.digest(t.encode())), scope=scope)
    reg.insert(db, meta)
    reg.attach(db, meta, auxiliary.fragment(t))
    reg.approve(db, meta["id"], meta["prepared_sha"], "fixture")
    return reg.get(db, meta["id"])


class Laboratory(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base = Path(d.name)
        self.root = self.base / "research"
        self.data = self.base / "input"
        self.data.mkdir()
        self.env = patch.dict(os.environ, JSA_HOME=str(self.base))
        self.env.start()
        self.addCleanup(self.env.stop)
        self.no_remote = patch("jsa.remote.score", side_effect=AssertionError("unexpected network"))
        self.no_remote.start()
        self.addCleanup(self.no_remote.stop)

    def cli(self, *args, ok=True):
        stream = StringIO()
        err = StringIO()
        with redirect_stdout(stream), redirect_stderr(err):
            code = main([*map(str, args), "--json"])
        self.assertEqual(code, 0 if ok else 1, stream.getvalue() + err.getvalue())
        return json.loads(stream.getvalue())

    def seed(self, name="technical", n=36, scope="thesis"):
        with reg.database(self.root, write=True) as db:
            rows = [add(db, i, scope=scope) for i in range(n)]
            return cohort.freeze(db, name, rows)

    def manifest(self, r):
        path = self.base / "manifest.jsonl"
        path.write_text(json.dumps(r))
        return path

    def test_inventory_ingest_review_private_profile_and_revoke(self):
        item = self.data / "sample.md"
        data = ("# Wyniki badań\n\n" + body(2)).encode()
        item.write_bytes(data)
        with patch.object(Path, "read_bytes", side_effect=AssertionError("contents read")):
            plan = self.cli(
                "corpus", "import", self.data, "--dry-run", "--template", self.base / "draft"
            )
        self.assertFalse(plan["contents_read"])
        self.assertFalse(self.root.exists())
        record = source(2, path=item.name, development_only=True)
        invalid = dict(record, permissions=dict(local_analysis=False))
        self.assertEqual(
            self.cli("corpus", "import", self.data, "--manifest", self.manifest(invalid), ok=False)[
                "error"
            ],
            "PermissionError",
        )
        self.assertFalse(self.root.exists())
        self.cli("corpus", "import", self.data, "--manifest", self.manifest(record))
        item.write_bytes(data + b" changed")
        self.cli("corpus", "prepare", ok=False)
        item.write_bytes(data)
        state = self.cli("corpus", "prepare")["items"][0]
        self.assertEqual(state["quality"], "pending")
        self.assertEqual(self.cli("corpus", "prepare")["prepared"], 0)
        self.cli("corpus", "split", "--dataset", "case", ok=False)
        review = self.cli(
            "corpus", "review", "--id", "doc-2", "--private-preview", self.base / "private"
        )
        self.assertNotIn("Wartość", reg.encode(review).decode())
        self.assertEqual((self.base / "private").stat().st_mode & 0o777, 0o600)
        for sha, ok in (("bad", False), (state["prepared_sha"], True)):
            self.cli(
                "corpus",
                "review",
                "--id",
                "doc-2",
                "--confirm-privacy",
                "--prepared-sha",
                sha,
                "--evidence",
                "fixture",
                ok=ok,
            )
        self.cli("corpus", "split", "--dataset", "case", "--development-only")
        self.cli("corpus", "score", "--dataset", "case")
        self.cli("calibrate", "reference", "--dataset", "case")
        self.cli("calibrate", "fit", "--dataset", "case", ok=False)
        r = self.cli(
            "v3",
            item,
            "--dataset",
            "case",
            "--discipline",
            "engineering",
            "--output",
            self.base / "reader.html",
        )
        self.assertTrue(r["abstained"])
        self.assertEqual((r["matched"], r["selected"]), (0, None))
        self.assertNotIn("Wartość", (self.base / "reader.html").read_text())
        r = self.cli("calibrate", "report", "--dataset", "case")
        self.assertTrue(Path(r["report"]).is_file())
        self.cli("corpus", "withdraw", "--id", "doc-2", "--confirm-withdrawal")
        self.cli("calibrate", "report", "--dataset", "case", ok=False)
        self.assertEqual(self.cli("corpus", "audit")["withdrawn"], 1)

    def test_reject_unsafe_metadata_and_files(self):
        dest = self.base / "outside.txt"
        dest.write_text("Synthetic only")
        (self.data / "alias.txt").symlink_to(dest)
        for path in ("../outside.txt", str(dest), "alias.txt"):
            with self.assertRaises(ValueError):
                reg.safe_source(self.data, path)
        for change in (
            dict(permissions={"local_analysis": 1}),
            dict(label="historical", year=2023),
            dict(license="unknown"),
            dict(author_id="unknown"),
            dict(permissions={"external": True}),
            dict(id="../bad"),
            dict(independence=1),
        ):
            with self.assertRaises((ValueError, PermissionError)):
                reg._metadata(dict(source(0, **change), sha256="0" * 64))
        for spans in ([[-1, 2]], [[0, 5], [4, 6]], [[0, 0]], [[1, True]]):
            with self.assertRaises(ValueError):
                reg.validate_spans(spans, 7)

    def test_narrative_duplicates_author_and_near_copy_link_across_snapshots(self):
        with reg.database(self.root, write=True) as db:
            a = add(db, 0, partition="test")
            b = add(db, 1, author_id="a0")
            c = add(db, 2, family_id="f1")
            d = add(db, 3, text=body(2).upper())
            first = cohort.freeze(db, "one", [a, b, c, d])
            self.assertEqual(first["groups"], 1)
            self.assertEqual(first["partitions"], {"test": 4})
            e = add(db, 4, text=body(0).replace("symbol2", "XYZ"))
            second = cohort.freeze(db, "two", [e])
            self.assertEqual(second["partitions"], {"test": 1})
            self.assertGreater(second["near_pairs"], 0)
            x = add(db, 5, text=body(0).replace("symbol5", "XYZ"), development_only=True)
            with self.assertRaises(ValueError):
                cohort.freeze(db, "three", [x])
        self.cli(
            "corpus", "split", "--dataset", "dev", "--development-only", "--id", e["id"], ok=False
        )
        with reg.database(self.root) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM datasets WHERE name='dev'").fetchone())

    def test_holdout_transitive_and_model_size_is_not_a_new_family(self):
        with reg.database(self.root, write=True) as db:
            a = add(db, 0)
            b = add(db, 1, author_id="a0", generator="llama-lg")
            c = add(db, 2, discipline="law")
            cohort.freeze(db, "tech", [a, b, c], holdout=("generator_family=llama", "law"))
            _, rows = cohort.load(db, "tech")
            self.assertEqual({r["partition"] for r in rows}, {"test"})
            p = quality.holdouts([*rows, dict(b, generator="small-llama", partition="development")])
            self.assertEqual(p["generator"], ["llama-lg"])
            self.assertEqual(p["generator_family"], [])

    def test_missing_rights_no_network_or_checkpoint(self):
        self.seed()
        plan = ms.measure(self.root, "technical", backend="bielik", remote=True, dry_run=True)
        self.assertEqual(sum(r["neural"]["blocked"] for r in plan["partitions"]), 36)
        with self.assertRaises(PermissionError):
            ms.measure(self.root, "technical", backend="bielik", remote=True)
        self.assertFalse((self.root / "checkpoints").exists())
        with self.assertRaises(ValueError):
            ms.measure(
                self.root, "technical", backend="bielik", reuse={"absent": self.base / "bad"}
            )

    def test_numeric_measurement_and_tamper(self):
        self.seed()
        ms.measure(self.root, "technical", roles=("development", "calibration"))
        model = exp.fit(self.root, "technical")
        folder = Path(model["model"]).parent
        self.assertFalse((folder / "test").exists())
        file = folder / "development" / "windows.parquet"
        self.assertNotIn("Wartość".encode(), file.read_bytes())
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            exp.fit(self.root, "technical", target_fpr=0.05)
        with file.open("ab") as f:
            f.write(b"x")
        with self.assertRaises(ValueError):
            exp.fit(self.root, "technical")
        with self.assertRaises(ValueError):
            ms.measure(self.root, "technical")

    def test_reserved_joint_study_replay_and_new_rules_locked(self):
        self.seed()
        with reg.database(self.root, write=True) as db:
            cohort.freeze(db, "other", reg.all_meta(db))
        arms = [("technical", "local"), ("other", "local")]
        output = self.base / "reports"
        plan = workflow.run(self.root, arms, output)
        self.assertTrue(plan["dry_run"])
        self.assertFalse(output.exists())
        self.assertFalse((self.root / "studies").exists())
        result = workflow.run(self.root, arms, output, execute=True, compare=True)
        self.assertTrue(Path(result["report"]).is_file())
        for r in result["evaluations"]:
            self.assertFalse(r["reader_ready"])
            self.assertEqual(r["layout"]["changed"], 0)
        repeat = workflow.run(self.root, arms, self.base / "new", execute=True, compare=True)
        self.assertEqual(result["protocol"], repeat["protocol"])
        self.assertEqual(
            (output / "receipt.json").read_bytes(), (self.base / "new/receipt.json").read_bytes()
        )
        with self.assertRaises(ValueError):
            trial.reserve(self.root, [arms[0]])
        with reg.database(self.root, write=True) as db:
            cohort.freeze(db, "renamed", reg.all_meta(db))
        ms.measure(self.root, "renamed")
        exp.fit(self.root, "renamed", target_fpr=0.1)
        with self.assertRaises(ValueError):
            exp.evaluate(self.root, "renamed")
        with self.assertRaises(ValueError):
            trial.fit(self.root, "renamed", "local")

    def test_scope_and_withdrawal_block_unrelated_views(self):
        self.seed(scope="demo")
        item = self.data / "sample.md"
        item.write_text(body(8))
        with self.assertRaises(ValueError):
            reader.view(self.root, "technical", "local", item)
        with self.assertRaises(PermissionError):
            ms.measure(self.root, "technical", backend="bielik", remote=True)
        with reg.database(self.root, write=True) as db:
            add(db, 44, parent_id="doc-1")
            add(db, 46, parent_id="doc-44")
            self.assertEqual(reg.withdraw(db, "doc-1")["withdrawn"], 3)
            with self.assertRaises(ValueError):
                cohort.load(db, "technical")

    def test_audit_no_inferred_approval(self):
        self.assertEqual(self.cli("corpus", "audit")["documents"], 0)
        self.assertFalse(self.root.exists())
        self.cli("corpus", "discover")
        self.assertFalse(self.root.exists())

    def test_atomic_no_replace(self):
        file = self.base / "store"
        reg.publish(file, "one")
        with self.assertRaises(FileExistsError):
            reg.publish(file, "two")
        self.assertEqual(file.read_text(), "one")
