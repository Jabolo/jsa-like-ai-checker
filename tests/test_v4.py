"""Offline v4 regression tests. No real documents or remote jobs."""

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from jsa.research import v4, ui4, registry as reg
from tests.test_priorities import row, rule


class Combined(unittest.TestCase):
    def test_scored_as_one_passage(self):
        rows = [row(i, n, "a", []) for i, n in enumerate([20, 30, 110])]
        tokens = [
            [[a, b, [loss, 1, 1, 1]] for a, b, loss in p["evidence"]] for p in rows
        ]
        v4.apply_tokens(rows, tokens)
        checks = v4.combine(rows, tokens, rule())
        self.assertEqual(len(checks), 1)
        self.assertEqual(checks[0]["indices"], [0, 1])
        self.assertTrue(checks[0]["flag"])
        self.assertEqual(checks[0]["words"], 50)
        self.assertAlmostEqual(checks[0]["signals"]["fast_detect_z100"], 10)
        tokens[0][0][2][3] = -1
        with self.assertRaises(ValueError):
            v4.apply_tokens(rows, tokens)

    def test_lopsided(self):
        rows = [row(i, n, "a", []) for i, n in enumerate([480, 10, 20, 480])]
        self.assertEqual(list(v4.bundles(rows)), [range(0, 2), range(2, 4)])

    def test_truncated_short(self):
        rows = [row(i, n, "a", []) for i, n in enumerate([40, 8])]
        tokens = [
            [[a, b, [loss, 1, 1, 1]] for a, b, loss in p["evidence"]] for p in rows
        ]
        tokens[1] = tokens[1][:1]
        with self.assertRaises(ValueError):
            v4.apply_tokens(rows, tokens)

    def test_boundaries(self):
        rows = [row(i, n, str(i), []) for i, n in enumerate([20, 30, 110])]
        self.assertFalse(list(v4.bundles(rows)))
        rows[1]["section_id"] = "2"
        rows[2]["chapter_id"] = "different"
        self.assertFalse(list(v4.bundles(rows)))
        rows[2]["chapter_id"] = rows[1]["chapter_id"]
        self.assertEqual(list(v4.bundles(rows)), [range(1, 3)])

    def test_overlap_and_privacy(self):
        r = dict(
            n=150,
            id="p_10",
            m="M0",
            short=False,
            eligible=True,
            combined=True,
            measured=True,
            old=[[0, 60, "contextual"]],
            fresh=[[45, 60, "high"]],
            context=[[0, 150]],
        )
        s = v4.summarize([r])
        self.assertEqual(
            (s["baseline"], s["new"], s["added"], s["selected"]), (60, 0, 90, 150)
        )
        text = "prywatny </script><script> " + "tekst " * 147
        r["parts"] = v4.parts(text, r)
        self.assertEqual("".join(p[0] for p in r["parts"]), text)
        data = dict(focus=0, private=False, chapters=[dict(label="Wyniki", rows=[r])])
        self.assertNotIn("prywatny", ui4.render(data))
        data["private"] = True
        self.assertNotIn("</script><script>", ui4.render(data))

    def test_one_shot(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "source"
            source.write_bytes(b"synthetic")
            reg.private(root / "v4")
            args = SimpleNamespace(file=source, confirm_t4=None)
            job = SimpleNamespace(inputs=[(0, "sample")])
            sha = reg.digest(source.read_bytes())
            with (
                patch.object(
                    reg,
                    "publish_report",
                    return_value=__import__("contextlib").nullcontext(),
                ),
                patch.object(v4, "validate_result"),
                patch.object(v4.pilot, "verify_account", return_value="test"),
                patch.object(v4.remote, "_run", return_value={"tokens": []}) as run,
            ):

                def call():
                    return v4.measure(root, args, 1, sha, job)

                sig, empty = call()
                self.assertIsNone(empty)
                run.assert_not_called()
                args.confirm_t4 = sig
                self.assertEqual(call()[1]["tokens"], [])
                with self.assertRaises(PermissionError):
                    call()
                args.confirm_t4 = None
                self.assertEqual(call()[1]["tokens"], [])
                self.assertEqual(run.call_count, 1)
                path = next((root / "v4").glob("*.gz"))
                path.write_bytes(v4.gzip.compress(json.dumps({"fake": True}).encode()))
                with self.assertRaises(ValueError):
                    call()
