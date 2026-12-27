"""Offline-only benchmark contract, no downloaded material or network."""

import argparse
from collections import Counter
import csv
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jsa.research import benchmark as b


def text(s):
    return " ".join(f"próba{s}x{i}" for i in range(50))


def sources():
    files = {}
    for split in b.SPLITS:
        files[split + ".meta"] = (
            "1\thuman\thuman\tplsc\n2\tgemma\tdbs\tplsc\n3\thuman\thuman\twiki\n"
        )
        files[split + ".key"] = "0\n1\n0\n"
        files[split + ".txt"] = (
            "\n".join([text(split + "h"), text(split + "m"), text(split + "w")]) + "\n"
        )
    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(["dataset", "model", "text", "gen", "strategy"])
    for row in [
        ("plsc", "llama-lg", text("pairh"), text("pairm"), "greedy"),
        ("plsc", "llama-lg", text("dropped"), text("dropped2") + " name@example.com", "greedy"),
        ("plsc", "llama-lg", text("trainingh"), text("dropped3"), "greedy"),
        ("wiki", "llama-lg", text("wiki1"), text("wiki2"), "greedy"),
    ]:
        writer.writerow(row)
    files["RAW_testbeta.csv"] = buf.getvalue()
    return files


class BenchmarkTests(unittest.TestCase):
    def test_isolated_views_and_authorship_limits(self):
        main, pairs = b.sample(sources().__getitem__)
        self.assertEqual(len(main), 6)
        self.assertEqual({r["source"] for r in main + pairs}, {"plsc"})
        self.assertEqual({r["model"] for r in pairs}, {"llama-lg", "human"})
        self.assertEqual(len(pairs), 2)
        self.assertEqual(pairs[0]["family_id"], pairs[1]["family_id"])
        self.assertEqual(pairs[1]["strategy"], "greedy")
        self.assertFalse(any(r["author_id"] for r in main + pairs))
        self.assertEqual({r["family_id"] for r in main}, {None})
        for upstream, split in b.SPLITS.items():
            subset = [r for r in main if r["split"] == split]
            self.assertEqual(Counter(r["key"] for r in subset), {0: 1, 1: 1})
            self.assertEqual({r["upstream_split"] for r in subset}, {upstream})

    def test_mismatch_and_unavailable_stratum_abort(self):
        for value in ("0\n", "1\n1\n0\n"):
            files = sources()
            files["training.key"] = value
            with self.assertRaises(ValueError):
                b.sample(files.__getitem__)
        files = sources()
        files["testA.txt"] = files["training.txt"]
        with self.assertRaises(ValueError):
            b.sample(files.__getitem__)

    def test_deterministic_order_and_length_bands(self):
        short = [
            b._fragment(
                "train",
                "training",
                i,
                text(str(i)),
                i % 2,
                "gemma" if i % 2 else "human",
                "dbs" if i % 2 else "human",
            )
            for i in range(12)
        ]
        long = b._fragment(
            "train", "training", 15, text("m") + " " + text("long"), 1, "gemma", "dbs"
        )
        one = b._balanced([long, *short], set(), 4)
        two = b._balanced([*reversed(short), long], set(), 4)
        self.assertEqual(one, two)
        self.assertEqual(len(one), 8)
        self.assertNotIn(long, one)

    def test_untrusted_download(self):
        with (
            patch.object(b, "urlopen", return_value=BytesIO(b"wrong")),
            self.assertRaises(ValueError),
        ):
            b._download("training.meta")

    def test_cli_no_accidental_network_or_overwrite(self):
        parser = argparse.ArgumentParser()
        b.register(parser.add_subparsers())

        def call(*args):
            parsed = parser.parse_args(["benchmark", "--json", *args])
            return parsed.handler(parsed, root)

        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "private"
            with patch.object(b, "sample", return_value=b.sample(sources().__getitem__)) as mock:
                self.assertEqual(call("--dry-run")["status"], "planned")
                self.assertFalse(root.exists())
                with self.assertRaises(ValueError):
                    call("--offline")
                mock.assert_not_called()
                first = call()
                self.assertEqual(first["status"], "imported")
                self.assertEqual(call("--offline")["status"], "verified")
                self.assertEqual(call()["status"], "verified")
                for name in ("manifest", "sample", "paired_beta"):
                    path = Path(first[name])
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
                path = Path(first["sample"])
                path.write_bytes(b"edited")
                with self.assertRaises(ValueError):
                    call()
                self.assertEqual(path.read_bytes(), b"edited")
                mock.assert_called_once()
