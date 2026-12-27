"""Synthetic gate exercises. These examples supply no evidence of real accuracy."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from jsa.research import cohort, experiment as exp, measurements, prepare, reader, registry as reg
from tests.test_research_workflow import source


def prose(i, generated):
    # Equal-sized, distinct tokens. A small fixed set of formatting patterns.
    key = "abc" + str(10000 + i) + "a" * (i % 3)
    if generated:
        sentence = f"w pracy {key} jest używane oraz {key} jest wzorem."
    else:
        sentence = f"Dla próbki {key}, która {key} opisuje, stosujemy wartość {key}."
    return ("# Wyniki\n\n" + " ".join([sentence] * 8)).encode()


class ReaderGates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        mock = patch("jsa.remote.score", side_effect=AssertionError("network"))
        mock.start()
        self.addCleanup(mock.stop)

    def simulate(self, n, *, independent=True):
        records = []
        with reg.database(self.root, write=True) as db:
            i = 0
            for role, controls, targets in (
                ("development", 18, 18),
                ("calibration", 9, 9),
                ("test", n, 30),
            ):
                for j in range(controls + targets):
                    generated = j >= controls
                    raw = prose(i, generated)
                    generator = (
                        ("gen-beta" if role == "test" else "gen-alpha") if generated else "human"
                    )
                    record = source(
                        i,
                        independence=independent,
                        label="machine" if generated else "historical",
                        generator=generator,
                        partition=role,
                        sha256=reg.digest(raw),
                        institution="u2" if role == "test" else "u1",
                    )
                    meta = reg._metadata(record)
                    reg.insert(db, meta)
                    reg.attach(db, meta, prepare.prepare(raw, ".md"))
                    reg.approve(db, meta["id"], meta["prepared_sha"], "fixture")
                    records.append(reg.get(db, meta["id"]))
                    i += 1
            cohort.freeze(db, "sim", records)
        measurements.measure(self.root, "sim")
        exp.fit(self.root, "sim")
        return exp.evaluate(self.root, "sim")

    def read(self, ident=2000, **changes):
        p = self.root / "synthetic.md"
        p.write_bytes(prose(ident, True))
        args = dict(author="unseen", family="unseen", discipline="engineering")
        args.update(changes)
        return reader.view(self.root, "sim", "local", p, **args)

    def test_exact_fpr_limit_and_unrelated_qualified_source(self):
        result = self.simulate(299)
        self.assertTrue(result["reader_ready"], result)
        self.assertEqual(result["false_positives"], 0)
        self.assertLess(result["fpr_upper95"], 0.01)
        view = self.read()
        self.assertFalse(view["reasons"], view["reasons"])
        self.assertEqual(view["selected"], view["words"])
        self.assertEqual(view["chapters"][0]["ranges"], [[1, view["words"]]])
        for changes in (
            dict(author="a1"),
            dict(family="F2"),
            dict(author=None),
            dict(discipline="law"),
            dict(discipline=None),
        ):
            self.assertIsNone(self.read(**changes)["selected"])
        self.assertIsNone(self.read(20)["selected"])

    def test_indirect_author_never_counts_as_independent(self):
        from tests.test_research_workflow import add

        with reg.database(self.root, write=True) as db:
            prior = add(db, 8000, family_id="f0", author_id="outside", development_only=True)
            cohort.freeze(db, "prior", [prior], ratios=(1, 0, 0))
        result = self.simulate(299)
        self.assertTrue(result["reader_ready"])
        for author in ("outside", "OUTSIDE", "UNKNOWN", "pending"):
            self.assertIsNone(self.read(author=author)["selected"])
        self.assertIn("powiązana", self.read(author="outside")["reasons"][0])

    def test_withdrawn_bridge_retains_archived_author_exclusion(self):
        from tests.test_research_workflow import add

        self.assertTrue(self.simulate(299)["reader_ready"])
        with reg.database(self.root, write=True) as db:
            add(db, 8000, family_id="f0", author_id="outside", development_only=True)
            cohort.freeze(db, "later", [reg.get(db, "doc-0")])
        self.assertIsNone(self.read(author="outside")["selected"])
        with reg.database(self.root, write=True) as db:
            reg.withdraw(db, "doc-8000")
        self.assertIsNone(self.read(author="outside")["selected"])
        self.assertIsNotNone(self.read()["selected"])

    def test_later_author_link_and_development_constraint(self):
        from tests.test_research_workflow import add

        self.assertTrue(self.simulate(299)["reader_ready"])
        with reg.database(self.root, write=True) as db:
            add(db, 8000, family_id="f0", author_id="outside", development_only=True)
        self.assertIsNone(self.read(author="outside")["selected"])
        self.assertIsNotNone(self.read()["selected"])
        with reg.database(self.root, write=True) as db:
            add(db, 8001, author_id="a55", development_only=True)
        with self.assertRaises(ValueError):
            exp.evaluate(self.root, "sim")
        with self.assertRaises(ValueError):
            self.read()

    def test_support_fails_closed_for_wrong_language_or_missing_origins(self):
        base = source

        def wrong(*a, **kw):
            return dict(base(*a, **kw), language="EN")

        with patch(__name__ + ".source", side_effect=wrong):
            self.assertFalse(self.simulate(299)["reader_ready"])
            self.assertIsNone(self.read()["selected"])

    def test_298_clean_controls_are_insufficient(self):
        result = self.simulate(298)
        self.assertEqual(result["false_positives"], 0)
        self.assertGreater(result["fpr_upper95"], 0.01)
        self.assertFalse(result["reader_ready"])
        self.assertIsNone(self.read()["selected"])

    def test_no_independence_or_invalid_artifact(self):
        result = self.simulate(20, independent=False)
        self.assertFalse(result["target_supported"])
        self.assertIsNone(result["fpr_upper95"])
        self.assertTrue(self.read()["reasons"])
        file = self.root / "studies/sim/local/test/windows.parquet"
        with file.open("ab") as f:
            f.write(b"x")
        with self.assertRaises(ValueError):
            self.read()
        with self.assertRaises(ValueError):
            exp.panel(self.root, "sim", "local")

    def test_duplicate_rejected_even_with_different_metadata(self):
        self.simulate(12)
        p = self.root / "unrelated-heading.md"
        p.write_bytes(prose(20, True).replace(b"Wyniki", b"Wyniki 1"))
        view = reader.view(
            self.root, "sim", "local", p, family="fresh", author="new", discipline="engineering"
        )
        self.assertEqual(view["matched"], 0)
        self.assertIn("powiązana", view["reasons"][0])

    def test_no_network_by_default_for_neural_reporting(self):
        p = self.root / "item.md"
        p.write_bytes(prose(44, False))
        with self.assertRaisesRegex(ValueError, "reuse-v2"):
            reader.view(self.root, "sim", "bielik", p)
