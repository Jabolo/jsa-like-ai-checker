"""Integration boundaries for the frozen technical reader."""

from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from jsa.research import reader_ui, results31
from tests.test_priorities import workspace, replay
from tests.test_budget import sample


class TechnicalReader(unittest.TestCase):
    def test_overlay_and_freeze(self):
        view = workspace()
        plan = view["priorities"]
        spec = json.loads(results31.LOCK.read_bytes())
        self.assertEqual(
            sha256(Path("docs/results31.md").read_bytes()).hexdigest(),
            spec["protocol_doc"],
        )
        with self.assertRaises(ValueError):
            results31.enrich(plan, replay())
        plan["rule"] = spec["rule"]
        before = json.dumps(plan["total"])
        results31.enrich(plan, replay())
        self.assertEqual(before, json.dumps(plan["total"]))
        self.assertFalse(plan["validated"])
        self.assertEqual(len(plan["reviews"]), 3)
        html = reader_ui.render_reader(view)
        self.assertIn('id="r-budget"', html)
        self.assertNotIn("w pracy jest to ważne", html)
        self.assertIn("Checker v3.1", html)

    def test_statistics_file(self):
        case = sample()
        for row in case["rows"]:
            row.update(measured=True, m=case["original_m"][row["id"]])
            row.setdefault("gap", None)
        control = dict(case, arm="H0", targets={})
        with TemporaryDirectory() as tmp:
            args = SimpleNamespace(file=Path(tmp) / "trial.json")
            data = dict(protocol=results31.protocol(), cases=[case, control])
            args.file.write_text(json.dumps(data))
            result = results31.evaluate_file(args, None)
            self.assertFalse(result["validated"])
            self.assertEqual(result["measurement_audit"]["macro_f1"], 1)
            self.assertEqual(result["paired_fraction"], 0.99)
            self.assertEqual(len(result["budgets"]), 4)
            self.assertNotIn("original_m", json.dumps(result))
            data["protocol"] = "wrong"
            args.file.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                results31.evaluate_file(args, None)
