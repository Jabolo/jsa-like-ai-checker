"""Numerical, separation and provenance regressions over synthetic measurements."""

import json
import random
import unittest

from jsa.research import statistics as stats


def unit(value, start=0, end=100):
    return dict(
        start=start,
        end=end,
        chapter_type="results",
        opening=(start == 0),
        values={"sentence_length_cv": float(value), "density": 1.0},
    )


def entry(split, label, value, suffix="", **kwargs):
    key = f"{split}-{label}-{suffix}"
    record = dict(
        id=key,
        family_id="family-" + key,
        author_id="author-" + key,
        sha256="digest-" + key,
        partition=split,
        label=label,
        word_count=100,
        units=[unit(value)],
        spans=[],
        institution="example",
        scope="thesis",
        independence=True,
        intervention="H0" if label == "human" else "A5",
        discipline="engineering",
        generator="mock",
    )
    return dict(record, **kwargs)


def sample(split):
    return [
        entry(split, label, base + i / 10, i)
        for label, base in (("human", 0), ("machine", 2))
        for i in range(3)
    ]


def fit():
    return stats.fit(sample("development"), sample("calibration"))


class StatisticalCalibration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = fit()

    def test_exact_fpr_limit(self):
        for n in (1, 50, 100, 298, 299, 300, 1000):
            self.assertAlmostEqual(stats.upper_bound(0, n), 1 - 0.05 ** (1 / n), places=13)
        self.assertGreater(stats.upper_bound(0, 298), 0.01)
        self.assertLess(stats.upper_bound(0, 299), 0.01)
        self.assertAlmostEqual(stats.upper_bound(1, 2), 0.95**0.5)
        self.assertEqual(stats.upper_bound(4, 4), 1)
        self.assertIsNone(stats.upper_bound(0, 0))
        for counts in ((-1, 2), (3, 2), (0, 1.5), (True, 1)):
            with self.assertRaises(ValueError):
                stats.upper_bound(*counts)

    def test_serialization_and_frozen_operating_point(self):
        payload = json.dumps(self.model, allow_nan=False)
        self.assertNotIn("author-development-", payload)
        restored = json.loads(payload)
        reports = stats.evaluate(restored, sample("test"))
        self.assertEqual((reports["tpr"], reports["fpr"]), (1.0, 0.0))
        self.assertEqual(reports["roc_auc"], 1.0)
        self.assertEqual(reports["average_precision"], 1.0)
        self.assertEqual(reports["baseline"]["family_tpr"], 1.0)
        self.assertFalse(reports["target_supported"])
        self.assertEqual(reports["subgroups"]["intervention"]["A5"]["tpr"], 1.0)
        self.assertNotIn("sensitivity", reports)
        self.assertNotIn("roc", reports)
        self.assertEqual(restored, self.model)
        self.assertIsNone(self.model["calibration"]["fpr_upper95"])
        self.assertTrue(self.model["calibration"]["roc"])
        self.assertFalse(self.model["calibration"]["target_supported"])
        self.assertEqual(self.model["scale"][0], 1.0)
        for changes in (
            dict(threshold=100),
            dict(coefficients=[]),
            dict(partition_keys=[]),
            dict(version="other"),
        ):
            with self.assertRaises(ValueError):
                stats.evaluate(dict(restored, **changes), sample("test"))

    def test_fit_and_cut_use_correct_partitions(self):
        cal = sample("calibration")
        for record in cal:
            if record["label"] == "machine":
                record["units"] = [unit(-1e6)]
        changed = stats.fit(sample("development"), cal)
        self.assertEqual(self.model["coefficients"], changed["coefficients"])
        self.assertEqual(self.model["threshold"], changed["threshold"])
        self.assertEqual(changed["calibration"]["tpr"], 0)
        cal[0]["units"] = [unit(50)]
        unusual = stats.fit(sample("development"), cal)
        self.assertEqual(self.model["center"], unusual["center"])
        self.assertGreater(unusual["threshold"], self.model["threshold"])
        with self.assertRaises(ValueError):
            stats.fit(sample("test"), cal)
        with self.assertRaises(ValueError):
            stats.evaluate(self.model, cal)

    def test_cross_split_leakage(self):
        for source in ("development", "calibration"):
            for name in ("id", "author_id", "family_id", "sha256"):
                row = sample("test")[0]
                row[name] = sample(source)[0][name].upper()
                with self.assertRaisesRegex(ValueError, "leakage"):
                    stats.evaluate(self.model, [row])
        dev, cal = sample("development"), sample("calibration")
        cal[0]["author_id"] = dev[3]["author_id"]
        with self.assertRaisesRegex(ValueError, "leakage"):
            stats.fit(dev, cal)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            stats.evaluate(self.model, sample("test") * 2)

    def test_family_transitive_closure_and_guard(self):
        tests = [entry("test", "historical", v, i) for i, v in enumerate([0, 2, 0, 1])]
        tests[0]["family_id"] = tests[1]["family_id"]
        tests[1]["author_id"] = tests[2]["author_id"]
        tests[3]["sha256"] = tests[2]["sha256"]
        result = stats.evaluate(self.model, tests)
        self.assertEqual(result["families"], 1)
        self.assertEqual(result["human_documents"], 4)
        self.assertEqual(result["control_families"], 1)
        self.assertEqual(result["fpr"], 0.5)
        self.assertEqual(result["family_fpr"], 1.0)
        self.assertEqual(result["fpr_upper95"], 1.0)
        repeated = [entry("test", "human", 0, i, family_id="one") for i in range(300)]
        res = stats.evaluate(self.model, repeated)
        self.assertFalse(res["target_supported"])
        self.assertAlmostEqual(res["fpr_upper95"], 0.95)
        independent = [entry("test", "human", 0, i) for i in range(299)]
        self.assertTrue(stats.evaluate(self.model, independent)["target_supported"])
        self.assertFalse(stats.evaluate(self.model, independent[:-1])["target_supported"])

    def test_benchmark_independence_suppresses_intervals(self):
        test = sample("test")
        test[0]["independence"] = False
        for model, records in (
            (self.model, test),
            (
                stats.fit(
                    [dict(r, independence=False) for r in sample("development")],
                    sample("calibration"),
                ),
                sample("test"),
            ),
        ):
            metrics = stats.evaluate(model, records)
            self.assertEqual(metrics["tpr"], 1)
            for key in ("fpr_upper95", "tpr_ci95", "fpr_ci95"):
                self.assertIsNone(metrics[key])
            self.assertFalse(metrics["target_supported"])
            self.assertTrue(metrics["warnings"])

    def test_unavailable_evidence(self):
        unknown = entry("test", "unknown", 1)
        missing = entry("test", "human", 1, units=[])
        machine = entry("test", "machine", 1, units=[])
        report = stats.evaluate(self.model, [unknown, missing, machine])
        self.assertEqual(report["unknown_documents"], 1)
        self.assertEqual(report["abstained"], 2)
        self.assertEqual(report["human_documents"], 0)
        self.assertEqual(report["positive_documents"], 0)
        self.assertEqual(report["coverage"], 1 / 3)
        self.assertIsNone(report["fpr"])
        self.assertIsNone(report["fpr_upper95"])
        self.assertIsNone(report["roc_auc"])
        self.assertFalse(report["target_supported"])
        self.assertEqual(report["localization"]["recall"], 0.0)
        self.assertIsNone(stats.predict(self.model, missing)["selected"])
        json.dumps(stats.evaluate(self.model, []), allow_nan=False)
        with self.assertRaisesRegex(ValueError, "both classes"):
            stats.fit(sample("development")[:3], sample("calibration"))
        with self.assertRaisesRegex(ValueError, "controls"):
            stats.fit(sample("development"), sample("calibration")[3:])

    def test_mixed_annotations_and_union(self):
        r = entry(
            "test",
            "mixed",
            0,
            spans=[[10, 25], [20, 35], [60, 70], [80, 100]],
            units=[
                unit(3, 0, 30),
                unit(2, 10, 40),
                unit(2, 10, 35),
                unit(2, 50, 70),
                unit(-3, 75, 100),
            ],
        )
        pred = stats.predict(self.model, r)
        self.assertEqual(pred["spans"], [[0, 40], [50, 70]])
        self.assertEqual(pred["selected_words"], 60)
        self.assertEqual(pred["covered_words"], 85)
        extra = entry("test", "mixed", 3, suffix="missing-spans")
        metrics = stats.evaluate(self.model, [r, extra])
        self.assertEqual(metrics["positive_documents"], 2)
        loc = metrics["localization"]
        self.assertEqual(loc["annotated_documents"], 1)
        self.assertEqual(loc["truth_words"], 55)
        self.assertEqual(loc["overlap_words"], 35)
        self.assertEqual(loc["precision"], 35 / 60)
        self.assertEqual(loc["recall"], 35 / 55)
        self.assertEqual(loc["iou"], 35 / 80)
        # Only the single wholly annotated window should enter the fit.
        dev = [sample("development")[0], dict(r, partition="development")]
        self.assertEqual(
            stats.fit(dev, sample("calibration"))["development"]["training_windows"], 2
        )

    def test_ties_and_empirical_rate(self):
        dev = sample("development")
        for values in ([3, 2, 1, 1, 0], [3, 3, 2, 1, 0], [2] * 5):
            cal = [entry("calibration", "human", v, i) for i, v in enumerate(values)]
            calibrated = stats.fit(dev, cal, target_fpr=0.2)
            for row in calibrated["sensitivity"]:
                self.assertLessEqual(row["family_fpr"], row["target_fpr"])
            self.assertEqual(
                calibrated["calibration"]["false_positives"], int(values[0] > values[1])
            )
            self.assertFalse(stats.predict(calibrated, cal[1])["selected"])
        for alpha in (0, -1, 1, float("nan"), float("inf"), True):
            with self.assertRaises(ValueError):
                stats.fit(dev, cal, target_fpr=alpha)

    def test_weighting_overlaps_matches_brute_force(self):
        rng = random.Random(30)
        for _ in range(40):
            windows = []
            for i in range(rng.randrange(1, 20)):
                a = rng.randrange(100)
                windows.append(unit(i, a, rng.randrange(a + 1, 101)))
            counts = [sum(w["start"] <= i < w["end"] for w in windows) for i in range(100)]
            covered = sum(c > 0 for c in counts)
            for w, weight in zip(windows, stats._weights(windows), strict=True):
                expected = sum(1 / counts[i] for i in range(w["start"], w["end"])) / covered
                self.assertAlmostEqual(weight, expected)

    def test_duplicate_family_weight_invariance(self):
        base = sample("development")
        duplicate = dict(base[0], id="second", sha256="second", units=[unit(0)] * 500)
        updated = stats.fit(base + [duplicate], sample("calibration"))
        for k in ("center", "scale", "coefficients"):
            for a, b in zip(updated[k], self.model[k], strict=True):
                self.assertAlmostEqual(a, b, places=8)
        row = dict(base[0], units=[unit(0, 0, 10), unit(10, 10, 100)])
        _, _, _, weights, _ = stats._training([row, base[-1]], [1, 2])
        self.assertAlmostEqual(weights[0], 0.1)
        self.assertAlmostEqual(weights[1], 0.9)

    def test_invalid_records_are_rejected(self):
        record = sample("test")[0]
        for patch in (
            dict(units=[unit(float("nan"))]),
            dict(units=[unit(1, 30, 30)]),
            dict(word_count=99),
            dict(spans=[[1, 3]]),
            dict(units=[], spans=[[1, 101]]),
            dict(family_id=""),
            dict(label="something"),
        ):
            with self.assertRaises(ValueError):
                stats.evaluate(self.model, [dict(record, **patch)])
        record["units"][0]["values"]["spurious"] = 1.0
        with self.assertRaises(ValueError):
            stats.predict(self.model, record)

    def test_normalized_hash_and_proxy_scope(self):
        with self.assertRaisesRegex(ValueError, "normalized_sha256"):
            stats.fit(
                [dict(r, normalized_sha256=str(i)) for i, r in enumerate(sample("development"))],
                [dict(r, normalized_sha256=str(i)) for i, r in enumerate(sample("calibration"))],
            )
        report = stats.evaluate(self.model, [dict(r, scope="benchmark") for r in sample("test")])
        self.assertFalse(report["independence"])
        self.assertIsNone(report["fpr_upper95"])

    def test_predictions_do_not_require_or_use_labels(self):
        row = dict(units=[unit(1.0)], word_count=100)
        prediction = stats.predict(self.model, row)
        self.assertEqual(prediction, stats.predict(self.model, dict(row, label="human")))
        duplicated = dict(row, units=row["units"] * 100)
        self.assertEqual(prediction["score"], stats.predict(self.model, duplicated)["score"])
        self.assertTrue(prediction["selected"])
