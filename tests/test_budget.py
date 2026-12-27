"""Synthetic retrieval tests, including incomplete coverage and duplicate selections."""

import unittest

from jsa.research.budget import evaluate, replay


def chapter():
    return [
        dict(id="z", n=10, v2=4, spans=[[0, 4, "contextual"]]),
        dict(id="y", n=10, v2=5, spans=[[0, 5, "high"], [5, 10, "additional"]]),
        dict(id="x", n=4, v2=0, spans=[[0, 4, "additional"]]),
        dict(id="w", n=1, v2=1, spans=[[0, 1, "outside"]], gap="short"),
        dict(id="v", n=75, v2=0, spans=[]),
    ]


def sample(family="a"):
    return dict(
        family=family,
        arm="A7",
        rows=chapter(),
        original_m=dict(z="M1", y="M2", x="M2", w="M0", v="M0"),
        targets={"y": [[0, 6], [3, 10]], "w": [[0, 1]]},
    )


class Budget(unittest.TestCase):
    def test_strict_order_and_exhaustion(self):
        rows = chapter()
        self.assertEqual(replay(rows, 5, "v3"), [])
        self.assertEqual(replay(rows, 10, "v3"), ["y"])
        self.assertEqual(replay(rows, 10, "v2"), ["z"])
        self.assertEqual(replay(rows, 20, "v3"), ["y", "z"])
        self.assertEqual(replay(rows, 100, "v2"), ["z", "y", "w"])
        self.assertEqual(replay(rows, 100, "v3"), ["y", "z", "x"])
        self.assertEqual(replay([], 100, "v3"), [])
        rows[0]["spans"] = [[0, 4, "high"]]
        self.assertEqual(replay(rows, 10, "v3"), ["z"])

    def test_union_gaps_and_frozen_strata(self):
        case = sample()
        case["rows"][1]["m"] = "M0"
        result = evaluate([case])
        stats = result["by_arm"]["A7"]
        self.assertEqual(stats["all"]["delta"], 10 / 11)
        self.assertEqual(stats["M2"]["delta"], 1)
        self.assertEqual(stats["other"]["delta"], 0)
        self.assertIsNone(stats["all"]["ci95"])
        self.assertIsNone(result["proposed_gates"]["all"])

    def test_family_weighting_and_human_burden(self):
        human = dict(sample(), arm="H1", targets={})
        cases = [human, sample(), sample(), dict(sample("b"), targets={"z": [[0, 1]]})]
        result = evaluate(cases, draws=1000)
        self.assertEqual(result, evaluate(cases[::-1], draws=1000))
        stat = result["pooled"]["recall"]["all"]
        self.assertEqual(stat["families"], 2)
        self.assertAlmostEqual(stat["delta"], (10 / 11 - 1) / 2)
        self.assertEqual(stat["ci95"][0], -1)
        self.assertAlmostEqual(stat["ci95"][1], 10 / 11)
        self.assertFalse(result["proposed_gates"]["all"])
        self.assertFalse(result["proposed_gates"]["other"])
        cost = result["pooled"]["human_workload"]
        self.assertEqual(cost["all"]["v2"], 0.1)
        self.assertEqual(cost["M2"]["v3"], 10 / 14)

    def test_primary_budget_only(self):
        cases = [sample(), sample("b")]
        self.assertEqual(
            evaluate(cases, draws=1000)["proposed_gates"],
            {"all": True, "M2": True, "other": True},
        )
        self.assertIsNone(evaluate(cases, 20, draws=1000)["proposed_gates"]["all"])

    def test_inconsistent_high_or_gap(self):
        for change in (dict(v2=0), dict(gap="short")):
            rows = chapter()
            rows[1].update(change)
            with self.assertRaises(ValueError):
                replay(rows, 10, "v3")

    def test_bad_inputs(self):
        for changes in (
            dict(arm="H0"),
            dict(arm="A0"),
            dict(original_m={}),
            dict(targets={}),
            dict(targets={"y": [[0, 11]]}),
            dict(targets={"q": [[0, 1]]}),
            dict(rows=chapter() * 2),
            dict(family=""),
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                evaluate([dict(sample(), **changes)])
