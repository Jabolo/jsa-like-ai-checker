"""Synthetic-only tests for the predeclared gradient-boosted comparator."""

from copy import deepcopy
import json
import unittest

import numpy as np
from sklearn.ensemble import GradientBoostingClassifier

from jsa.research import boost, statistics as stats


def _unit(a, b, start=0, end=100):
    return dict(start=start, end=end, values=dict(x=a, y=b))


def _records(split):
    rows = []
    for i in range(64):
        key = f"{split}-{i}"
        tag = i % 2
        # The second coordinate separates a subgroup only after a split.
        a = tag + (i % 7) / 12 - (i % 3) * 0.25
        b = (i % 5) / 3 + tag * (i % 3)
        rows.append(
            dict(
                id=key,
                partition=split,
                sha256=key,
                author_id=key,
                family_id=f"{split}-{i // 4}",
                independence=False,
                scope="demo",
                word_count=100,
                label="machine" if tag else "human",
                units=[_unit(a, b, 0, 65), _unit(a - 0.24, b + 0.11, 30, 100)],
            )
        )
    return rows


class BoostTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dev, cls.cal = _records("development"), _records("calibration")
        cls.model = boost.fit(cls.dev, cls.cal)

    def test_numeric_equivalence_across_split_boundaries(self):
        names, x, y, weights, _ = stats._training(
            self.dev, stats._partition(self.dev, "development")[0]
        )
        trained = GradientBoostingClassifier(**boost.PARAMETERS).fit(x, y, sample_weight=weights)
        restored = json.loads(json.dumps(self.model, allow_nan=False))
        self.assertEqual(restored["features"], names)
        self.assertEqual(len(restored["trees"]), 64)
        samples = np.vstack((x, np.random.default_rng(42).normal(size=(120, 2)))).tolist()
        seen = set()
        for estimator in trained.estimators_[:, 0]:
            tree = estimator.tree_
            for i, split in zip(tree.feature, tree.threshold):
                if i < 0 or (i, split) in seen:
                    continue
                seen.add((i, split))
                center = np.float32(split)
                for value in (
                    split,
                    center,
                    np.nextafter(center, np.float32(-np.inf)),
                    np.nextafter(center, np.float32(np.inf)),
                ):
                    item = [0.2, 0.7]
                    item[i] = float(value)
                    samples.append(item)
        self.assertTrue(seen)
        predictions = boost.predict(
            restored, dict(word_count=100, units=[_unit(*row) for row in samples])
        )
        np.testing.assert_allclose(
            predictions["unit_scores"], trained.decision_function(samples), atol=1e-12, rtol=0.0
        )
        # Repeated windows always count each selected word only once.
        self.assertEqual(predictions["covered_words"], 100)
        self.assertLessEqual(predictions["selected_words"], 100)

    def test_tied_cutoff_frozen_and_held_out(self):
        copy = deepcopy(self.model)
        test = _records("test")
        result = boost.evaluate(copy, test)
        self.assertEqual(copy, self.model)
        self.assertEqual(result["coverage"], 1.0)
        self.assertEqual(result["model_fingerprint"], copy["fingerprint"])
        self.assertEqual(result["families"], 16)
        self.assertIsNone(result["fpr_upper95"])
        self.assertNotIn("sensitivity", result)
        self.assertNotIn("roc", result)
        for key in ["fpr", "tpr", "roc_auc", "average_precision"]:
            self.assertTrue(0 <= result[key] <= 1)
        self.assertEqual(copy["calibration"]["family_fpr"], 0)
        self.assertEqual(copy["calibration"]["control_families"], 16)
        for row in copy["sensitivity"]:
            self.assertLessEqual(row["family_fpr"], row["target_fpr"])
        self.assertTrue(copy["calibration"]["roc"])
        json.dumps(result, allow_nan=False)

    def test_partition_and_no_calibration_tuning(self):
        cal = deepcopy(self.cal)
        for r in cal:
            if r["label"] == "machine":
                r["units"] = [_unit(-1e5, -1e5)]
        other = boost.fit(self.dev, cal)
        self.assertEqual(other["trees"], self.model["trees"])
        self.assertEqual(other["threshold"], self.model["threshold"])
        self.assertEqual(other["fingerprint"], self.model["fingerprint"])
        cal[0]["author_id"] = self.dev[-1]["author_id"]
        with self.assertRaisesRegex(ValueError, "leakage"):
            boost.fit(self.dev, cal)
        bad = dict(_records("test")[0], sha256=self.cal[0]["sha256"])
        with self.assertRaisesRegex(ValueError, "leakage"):
            boost.evaluate(self.model, [bad])
        with self.assertRaisesRegex(ValueError, "test"):
            boost.evaluate(self.model, self.cal)

    def test_malformed_models_rejected_even_with_recomputed_hash(self):
        malformed = [
            dict(version="unsupported"),
            dict(parameters=dict(boost.PARAMETERS, random_state=8)),
            dict(partition_keys=[]),
            dict(threshold=True),
            dict(features=["x", "x"]),
            dict(trees=self.model["trees"][:-1]),
        ]
        for bad_node in (
            [2, 0.2, 0.1, 0.9],
            [-1, 0.1, 0.2, 0.3],
            [True, 0.1, 0.2, 0.3],
            [0, 0.5, [1, 0.2, [0, 0.2, 0.1, 0.2], 0], 0],
            [1, 0.1, 0.2],
            "2.0",
            True,
        ):
            malformed.append(dict(trees=[bad_node, *self.model["trees"][1:]]))
        for patch in malformed:
            model = dict(self.model, **patch)
            model["fingerprint"] = boost._fingerprint(model)
            with self.assertRaises(ValueError):
                boost.validate_model(model)
        with self.assertRaises(ValueError):
            boost.evaluate(dict(self.model, threshold=1e4), _records("test"))
        with self.assertRaises(ValueError):
            boost.validate_model(dict(self.model, threshold=float("inf")))

    def test_non_numeric_incomplete_and_empty_inputs(self):
        r = _records("test")[0]
        for unit in (
            _unit(float("nan"), 1),
            _unit(1e80, 1),
            dict(start=0, end=50, values={"x": 1}),
            _unit(1, 2, -1, 50),
        ):
            with self.assertRaises(ValueError):
                boost.predict(self.model, dict(r, units=[unit]))
        self.assertTrue(boost.predict(self.model, dict(r, units=[]))["abstained"])
        self.assertIsNone(boost.evaluate(self.model, [])["fpr"])
        with self.assertRaises(ValueError):
            boost.fit(self.dev[::2], self.cal)
        with self.assertRaises(ValueError):
            boost.fit(self.dev, self.cal[1::2])
