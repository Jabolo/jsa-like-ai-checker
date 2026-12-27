"""Synthetic tests for the optional, uncalibrated reading workspace."""

from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from jsa import model, passages, v2
from jsa.cli import main
from jsa.research import batch, cohort, experiment as exp, measurements as ms
from jsa.research import pilot, prepare, priorities as pr, reader, reader_ui, registry as reg
from jsa.research import statistics as stats, trial
from tests.test_research_workflow import source


def rule():
    params = dict(
        version=stats._VERSION,
        features=pr.SIGNALS,
        coefficients=[1, 0, 0, 0],
        center=[0] * 4,
        scale=[1] * 4,
        threshold=0,
        intercept=0,
        target_fpr=0.01,
        independence=False,
        partition_keys=[],
        baseline=None,
    )
    return dict(params, fingerprint=stats._fingerprint(params))


def signals(p, delta, loss=1.0):
    tokens = [(*m.span(), (loss, 1, delta, 1)) for m in re.finditer(r"\S+", p["text"])]
    p["neural"] = model.summarize_token_signals(tokens)
    p["evidence"] = [[a, b, values[0]] for a, b, values in tokens] if p["neural"] else []


def row(i, n, section, spans, delta=0, lang="pl"):
    phrase = (
        "w pracy jest to ważne dla badania " if lang == "pl" else "it is the subject of the study "
    )
    text = " ".join((phrase * n).split()[:n])
    p = dict(
        id=f"p_{i}",
        chapter_id="sec_1",
        section_id=section,
        word_count=n,
        text=text,
        citations=0,
        window_words=n,
        excluded=False,
        kind="measurement" if i == 1 else "prose",
        chapter_type="results",
        priority=0.5 if n >= 45 else None,
        eligible_words=n,
        individual=False,
        spans=spans,
        selected_words=passages.length(spans),
        passage_words=passages.length(spans),
    )
    signals(p, delta)
    return p


def replay():
    items = [
        row(1, 50, "a", [[10, 50]], 0.1),
        row(2, 45, "a", [[0, 20]]),
        row(3, 500, "a", [], 0.1),
        row(4, 44, "b", [[1, 44]], 0.1),
        row(5, 501, "b", [], 0.1),
        row(6, 70, "b", [], 0.1, "en"),
        row(7, 1, "b", []),
        row(8, 70, "b", [], -0.1),
        row(9, 55, "b", []),
    ]
    items[-1].update(priority=None, chapter_id="sec_2", chapter_type="methods")
    return dict(paragraphs=items, summary=passages.summarize(items))


def workspace(excerpts=None):
    data = pr.build(replay(), rule(), excerpts=excerpts)
    return dict(
        priorities=data,
        reasons=["Brak walidacji na pracach."],
        selected=None,
        chapters=[
            dict(chapter_type=t, words=s["words"], v2_selected=s["v2"])
            for t, s in zip(("results", "methods"), data["chapters"], strict=True)
        ],
        words=data["total"]["words"],
        v2_selected=data["total"]["v2"],
    )


class WordPriorities(unittest.TestCase):
    def test_every_small_mask_matches_independent_word_sets(self):
        for mask in itertools.product((True, False), repeat=7):
            v2_set = {i for i, hit in enumerate(mask) if hit}
            spans = passages.merge((i, i + 1) for i in v2_set)
            for flag in (None, False, True):
                intervals = pr.partition(len(mask), spans, flag)
                expected = {
                    "high": v2_set if flag else set(),
                    "contextual": v2_set if flag is False else set(),
                    "additional": set(range(len(mask))) - v2_set if flag else set(),
                    "outside": v2_set if flag is None else set(),
                }
                union = set()
                for key, want in expected.items():
                    got = [i for a, b, k in intervals if key == k for i in range(a, b)]
                    self.assertFalse(union.intersection(got))
                    self.assertEqual(len(got), len(want))
                    self.assertEqual(set(got), want)
                    union.update(got)
        for spans in ([[-1, 2]], [[1, 1]], [[0, 5], [2, 8]], [[1, 9]]):
            with self.assertRaises(ValueError):
                pr.partition(8, spans, True)

    def test_mixed_priority_strict_tie_and_comparison_gaps(self):
        data = pr.build(replay(), rule())
        total, rows = data["total"], data["rows"]
        self.assertEqual(total["high"], 40)
        self.assertEqual(total["contextual"], 20)
        self.assertEqual(total["additional"], 510)
        self.assertEqual(total["queue"], 570)
        self.assertEqual(total["v2"], 103)
        self.assertEqual(total["outside"], 43)
        self.assertEqual(total["queue_paragraphs"], 3)
        self.assertEqual(total["paired_paragraphs"], 4)
        self.assertEqual(total["measurement_queue"], 1)
        self.assertEqual(rows[0]["spans"], [[0, 10, "additional"], [10, 50, "high"]])
        self.assertEqual(rows[0]["runs"], [["p_1", "p_2", 60]])
        self.assertEqual(rows[1]["score"], 0)
        self.assertIs(rows[1]["flag"], False)
        self.assertEqual(
            [r["gap"] for r in rows],
            [None, None, None, "short", "long", "language", "unmeasured", None, "reference"],
        )
        for r in rows:
            if r["gap"]:
                for field in ("score", "flag", "values", "terms", "screened"):
                    self.assertIsNone(r[field])
            else:
                self.assertAlmostEqual(r["score"], sum(r["terms"].values()) + data["intercept"])

    def test_distinct_sections_and_malformed_evidence(self):
        data = replay()
        data["paragraphs"][1]["section_id"] = "elsewhere"
        self.assertNotIn("runs", pr.build(data, rule())["rows"][0])
        for k, v in (("nll_smooth_std", 0.9), ("top10_rate", 99.5)):
            changed = deepcopy(data)
            changed["paragraphs"][0]["neural"][k] = v
            with self.assertRaisesRegex(ValueError, "Niespójne sygnały"):
                pr.build(changed, rule())
        data["summary"]["selected_words"] += 1
        with self.assertRaises(ValueError):
            pr.build(data, rule())

    def test_screen_is_a_diagnostic_only(self):
        with patch.object(pilot, "screen", return_value=None):
            data = pr.build(replay(), rule())
        self.assertEqual(data["total"]["screened"], 0)
        self.assertEqual(data["total"]["paired"], 665)

    def test_study_overview_distinguishes_unavailable_comparison_from_zero(self):
        from jsa.research import overview

        view = workspace()
        view.update(covered=0, reference_families=0)
        for chapter in view["chapters"]:
            chapter["covered"] = 0
        view["priorities"]["total"] = pr.summarize([view["priorities"]["rows"][3]])
        html = overview._reader(view)
        self.assertIn("Brak akapitów do porównania", html)
        self.assertIn("43", html)
        self.assertNotIn("wysoki 0", html)

    def test_clean_html_only_embeds_selected_text_on_request(self):
        snippets = {}
        view = workspace(snippets)
        self.assertEqual(set(snippets), {"p_1", "p_2", "p_3", "p_4"})
        private = "Łódź, 😀 żółć </script><script>window.injected=true</script> & ę."
        parts = pr._excerpt(private, [[1, 2, "high"]])
        self.assertEqual(parts[1], ["high", "żółć"])
        self.assertEqual("".join(p[1] for p in parts), private)
        snippets["p_1"] = parts
        view["chapters"][0]["text"] = "private-secret"
        view["priorities"]["source"] = "private-secret"
        view["priorities"]["rows"][0]["text"] = "private-secret"
        view["priorities"]["chapters"][0]["title"] = "private-secret"
        aggregate = reader_ui.render_reader(view)
        self.assertNotIn("private-secret", aggregate)
        self.assertNotIn("w pracy jest to ważne", aggregate)
        self.assertNotIn("injected", aggregate)
        self.assertIn("Wybór skalibrowany wstrzymany", aggregate)
        html = reader_ui.render_reader(view, excerpts=snippets)
        self.assertEqual(html.count("</script>"), 2)
        self.assertNotIn("</script><script>window", html)
        self.assertIn("default-src 'none'", html)
        self.assertIn("Łódź", html)
        self.assertIn("z tekstem", html)


class RuleLocks(unittest.TestCase):
    def test_checked_trial_identity_and_contrast_required(self):
        m = dict(scope="benchmark", study=pilot.PROTOCOL, fingerprint="x", name="public")
        primary = dict(fingerprint="primary", target_fpr=0.01, training=dict(implementation="v1"))
        extra = dict(models=dict(bielik_signals=rule()))
        proof = trial.identity(m, "bielik", primary, extra)
        evaluation = dict(
            protocol=proof,
            measurements=dict(runtime="same"),
            contrasts=dict(
                bielik_signals=dict(model_fingerprint=rule()["fingerprint"], threshold=0)
            ),
        )
        with (
            patch.object(cohort, "load", return_value=(m, [])),
            patch.object(exp, "validated", return_value=(None, {"test": True})) as validation,
            patch.object(trial, "load_rules", return_value=(primary, extra)),
            patch.object(exp, "_load", return_value=evaluation),
        ):

            def load(runtime="same"):
                return pr.load(Path("."), None, "public", runtime)

            self.assertEqual(load(), rule())
            with self.assertRaises(ValueError):
                load("unrelated")
            for obj, k, bad in (
                (m, "scope", "thesis"),
                (m, "study", "unmasked"),
                (evaluation, "protocol", "changed"),
                (evaluation["contrasts"]["bielik_signals"], "threshold", 1),
                (evaluation["contrasts"]["bielik_signals"], "model_fingerprint", "changed"),
                (evaluation, "contrasts", {}),
                (extra, "models", {}),
            ):
                with patch.dict(obj, {k: bad}), self.assertRaises(ValueError):
                    load()
            validation.return_value = (None, None)
            with self.assertRaisesRegex(ValueError, "zakończ"):
                load()


class LocalReports(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.root = home / "research"
        self.path = home / "thesis.md"
        self.saved = home / "full.json"
        self.out = home / "reader.html"
        for mock in (
            patch.dict(os.environ, JSA_HOME=str(home)),
            patch("jsa.remote.score", side_effect=AssertionError("network")),
            patch("jsa.research.batch._measure", side_effect=AssertionError("new inference")),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        text = "# Wyniki\n\n" + "\n\n".join(
            ("w pracy jest to ważne dla badania " * 7) + "syntetyczny" + str(i) for i in range(16)
        )
        self.path.write_text(text, encoding="utf-8")
        raw = self.path.read_bytes()
        doc = prepare.prepare(raw, ".md")
        sha = reg.digest(raw)
        with reg.database(self.root, write=True) as db:
            meta = reg._metadata(source(0, sha256=sha, development_only=True))
            reg.insert(db, meta)
            reg.attach(db, meta, doc)
            reg.approve(db, meta["id"], meta["prepared_sha"], "fixture")
            cohort.freeze(db, "sample", [reg.get(db, meta["id"])], ratios=(1, 0, 0))
        for i, p in enumerate(doc["paragraphs"]):
            if not p["excluded"]:
                signals(p, 0.1 if i % 2 else -0.1, loss=1 + i * 0.05)
        doc["meta"] = dict(
            **batch._settings(),
            gpu="test T4",
            source_sha256=sha,
            min_words=45,
            schema_version=4,
            analyst_release=v2.RELEASE,
            report_mode="full",
            context_mode="sekcja",
        )
        self.document = passages.analyze(doc)
        self.saved.write_bytes(reg.encode(self.document))
        ms.measure(self.root, "sample", backend="bielik", reuse={meta["id"]: self.saved})
        exp.reference(self.root, "sample", "bielik")
        self.opts = dict(previous=self.saved, priorities_from="masked", discipline="engineering")
        self.args = (self.root, "sample", "bielik", self.path)

    def cli(self, output, *extra):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(
                [
                    "v3",
                    str(self.path),
                    "--backend",
                    "bielik",
                    "--dataset",
                    "sample",
                    "--reuse-v2",
                    str(self.saved),
                    "--output",
                    str(output),
                    "--json",
                    *extra,
                ]
            )
        self.assertNotIn("syntetyczny", stdout.getvalue() + stderr.getvalue())
        self.assertEqual(code, 0, stdout.getvalue())
        return json.loads(stdout.getvalue())

    def test_explicit_private_html_and_unchanged_abstention(self):
        baseline = self.cli(self.out)
        self.assertNotIn("priorities", baseline)
        self.assertNotIn("reading-data", self.out.read_text())
        self.assertTrue(baseline["abstained"])
        args = ["--priorities-from", "masked"]
        with patch.object(pr, "load", return_value=rule()):
            for private in (True, False):
                path = self.out.with_name(f"reader-{private}.html")
                report = self.cli(path, *args, *(["--include-text"] if private else []))
                for k in (
                    "selected",
                    "reasons",
                    "abstained",
                    "v2_covered",
                    "v2_selected",
                    "chapters",
                ):
                    self.assertEqual(report[k], baseline[k])
                self.assertIsNone(report["selected"])
                self.assertTrue(report["priorities"]["total"]["queue"])
                self.assertNotIn("rows", report["priorities"])
                self.assertEqual("syntetyczny" in path.read_text(), private)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with self.assertRaisesRegex(ValueError, "include-text"):
            reader.run(*self.args, self.out, previous=self.saved, include_text=True)

    def test_pending_exact_source_cannot_borrow_approval_from_normalized_copy(self):
        raw = self.path.read_bytes().replace(b"syntetyczny", b"SYNTETYCZNY")
        doc = prepare.prepare(raw, ".md")
        self.assertEqual(doc["normalized_sha256"], self.document["normalized_sha256"])
        with reg.database(self.root, write=True) as db:
            meta = reg._metadata(source(2, sha256=reg.digest(raw), development_only=True))
            reg.insert(db, meta)
            reg.attach(db, meta, doc)
            self.assertEqual(meta["privacy"], "pending")
        for i, p in enumerate(doc["paragraphs"]):
            if not p["excluded"]:
                signals(p, 0.1 if i % 2 else -0.1, loss=1 + i * 0.05)
        doc["meta"] = dict(self.document["meta"], source_sha256=meta["sha256"])
        self.path.write_bytes(raw)
        self.saved.write_bytes(reg.encode(passages.analyze(doc)))
        with patch.object(pr, "load", return_value=rule()), self.assertRaises(PermissionError):
            reader.run(*self.args, self.out, include_text=True, **self.opts)
        self.assertFalse(self.out.exists())

    def test_approval_is_bound_to_the_extraction_as_well_as_raw_bytes(self):
        blocks = self.path.read_bytes().replace(b"syntetyczny", b"nowy").split(b"\n\n")
        blocks[2] = b"Wyniki znacznikproby\n" + blocks[2]
        raw = b"\n\n".join(blocks)
        with reg.database(self.root, write=True) as db:
            for i, fmt in ((50, "txt"), (52, "md")):
                doc = prepare.prepare(raw, "." + fmt)
                record = source(i, source_format=fmt, sha256=reg.digest(raw), development_only=True)
                meta = reg._metadata(record)
                reg.insert(db, meta)
                reg.attach(db, meta, doc)
                present = any(
                    "znacznikproby" in p["text"] for p in doc["paragraphs"] if not p["excluded"]
                )
                self.assertEqual(present, fmt == "md")
                if fmt == "txt":
                    reg.approve(db, meta["id"], meta["prepared_sha"], "fixture")
        for i, p in enumerate(doc["paragraphs"]):
            if not p["excluded"]:
                signals(p, 0.1 if i % 2 else -0.1, loss=1 + i * 0.05)
        doc["meta"] = dict(self.document["meta"], source_sha256=meta["sha256"])
        self.path.write_bytes(raw)
        self.saved.write_bytes(reg.encode(passages.analyze(doc)))
        with patch.object(pr, "load", return_value=rule()), self.assertRaises(PermissionError):
            reader.run(*self.args, self.out, include_text=True, **self.opts)
        self.assertFalse(self.out.exists())
        with reg.database(self.root, write=True) as db:
            reg.approve(db, meta["id"], meta["prepared_sha"], "second fixture")
        with patch.object(pr, "load", return_value=rule()):
            reader.run(*self.args, self.out, include_text=True, **self.opts)
        self.assertIn("znacznikproby", self.out.read_text())

    def test_review_checks_known_narratives_without_requiring_new_case_registration(self):
        raw = self.path.read_bytes()
        same_words = raw.replace(b"syntetyczny", b"SYNTETYCZNY")
        other = raw.replace(b"syntetyczny", b"odmienny")
        with reg.database(self.root) as db:
            self.assertEqual(
                pr.reviewed_sources(db, reg.digest(raw), prepare.prepare(raw, ".md")), ["doc-0"]
            )
            with self.assertRaises(PermissionError):
                pr.reviewed_sources(db, reg.digest(same_words), prepare.prepare(same_words, ".md"))
            self.assertEqual(
                pr.reviewed_sources(db, reg.digest(other), prepare.prepare(other, ".md")), []
            )

    def test_abbreviated_flag_never_enables_text(self):
        with patch.object(pr, "load", return_value=rule()), self.assertRaises(SystemExit) as exc:
            self.cli(self.out, "--priorities-from", "masked", "--i")
        self.assertEqual(exc.exception.code, 2)
        self.assertFalse(self.out.exists())

    def test_source_and_preflight_refuse_altered_input(self):
        with patch.object(pr, "load", return_value=rule()):
            plan = reader.view(*self.args, **self.opts, preflight=True)
            with self.assertRaisesRegex(ValueError, "Zmiana pracy"):
                reader.view(*self.args, previous=self.saved, expected=plan)
            changed = deepcopy(self.document)
            # A different valid top-10 count leaves v2 ranks intact.
            p = next(p for p in changed["paragraphs"] if not p["excluded"])
            p["neural"]["top10_rate"] = 0.0
            self.saved.write_bytes(reg.encode(changed))
            with self.assertRaisesRegex(ValueError, "Rozbieżne"):
                reader.run(*self.args, self.out, include_text=True, **self.opts)
        self.assertFalse(self.out.exists())

    def test_missing_study_nondefault_v2_or_wrong_backend(self):
        with self.assertRaises(ValueError):
            reader.view(*self.args, **dict(self.opts, priorities_from="sample"))
        with self.assertRaisesRegex(ValueError, "backend bielik"):
            reader.view(self.root, "sample", "local", self.path, **self.opts)
        self.document["meta"]["reference_ids"] = ["other"]
        self.saved.write_bytes(reg.encode(self.document))
        with self.assertRaisesRegex(ValueError, "domyślnego v2"):
            reader.view(*self.args, **self.opts)

    def test_withdrawal_before_publication_leaves_no_private_file(self):
        original = reader_ui.render_reader

        def withdraw(*a, **kw):
            html = original(*a, **kw)
            with reg.database(self.root, write=True) as db:
                reg.withdraw(db, "doc-0")
            return html

        with (
            patch.object(pr, "load", return_value=rule()),
            patch.object(reader_ui, "render_reader", side_effect=withdraw),
            self.assertRaises(PermissionError),
        ):
            reader.run(*self.args, self.out, include_text=True, **self.opts)
        self.assertFalse(self.out.exists())


class Browser(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "requires Node")
    def test_interactive_reader(self):
        if subprocess.run(
            [
                "node",
                "-e",
                """try {
            process.exit(require('fs').existsSync(process.env.JSA_TEST_CHROMIUM ||
                require('playwright').chromium.executablePath()) ? 0 : 1)
          } catch { process.exit(1) }""",
            ],
            timeout=10,
        ).returncode:
            self.skipTest("No Playwright Chromium installed")
        snippets = {}
        view = workspace(snippets)
        value = "</script><img src=x onerror=window.injected=true>"
        snippets["p_1"].append([None, value])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "view.html"
            path.write_text(reader_ui.render_reader(view, excerpts=snippets), encoding="utf-8")
            # A paragraph whose beginning and end belong to different runs.
            second = Path(tmp) / "separate.html"
            pieces = [
                row(1, 100, "s", [[0, 100]]),
                row(2, 250, "s", [[0, 50], [200, 250]], 0.1),
                row(3, 100, "s", [[0, 100]]),
            ]
            inputs = dict(paragraphs=pieces, summary=passages.summarize(pieces))
            snippets = {}
            view.update(
                priorities=pr.build(inputs, rule(), excerpts=snippets),
                chapters=[dict(chapter_type="results", words=450)],
            )
            second.write_text(reader_ui.render_reader(view, excerpts=snippets), encoding="utf-8")
            subprocess.run(
                ["node", "-e", _UI, path.as_uri(), second.as_uri()], check=True, timeout=45
            )


_UI = r"""
const assert = require("node:assert/strict"), {chromium} = require("playwright");
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.JSA_TEST_CHROMIUM,headless:true});
  try {
    const page=await browser.newPage(), errors=[];
    page.on("pageerror",e=>errors.push(String(e)));
    page.on("request",r=>{if (!r.url().startsWith("file:")) errors.push("external request")});
    page.setDefaultTimeout(5000);
    await page.goto(process.argv[1]);
    const id=()=>page.innerText("#r-pid");
    const count=()=>page.locator("#r-items button").count();
    assert.equal(await page.innerText("#r-title"),"Wyniki");
    assert.equal(await count(),3);
    assert.equal(await id(),"p_1");
    assert.equal(await page.locator("img").count(),0);
    assert.match(await page.innerText(".r-excerpt:visible"),/onerror=window.injected/);
    await page.click("#r-done");
    await page.click("#r-next");
    assert.equal(await id(),"p_2");
    await page.click("#r-prev");
    assert.equal(await page.getAttribute("#r-done","aria-pressed"),"true");
    await page.locator(".r-signals summary").first().click();
    assert.equal(await page.locator(".r-signals[open] .r-run").count(),2);
    await page.click('#r-cards [data-key="additional"]');
    assert.equal(await count(),2);
    assert.match(await page.innerText('#r-items [data-pid="p_1"]'),/10\/50/);
    await page.click('.r-mix [data-kind="prose"]');
    assert.equal(await count(),1);
    assert.equal(await id(),"p_3");
    await page.click('#r-map [data-pid="p_1"].high');
    assert.equal(await id(),"p_1");
    await page.click("#r-outside");
    assert.equal(await id(),"p_4");
    assert.match(await page.innerText("#r-evidence"),/mniej niż 45/);
    await page.selectOption("#r-filter","gap");
    assert.equal(await count(),4);
    await page.selectOption("#r-order","order");
    await page.click("#r-all");
    assert.equal(await page.innerText("#r-title"),"Cała praca");
    await page.click('#r-compare tr[data-chapter="2"] button');
    assert.equal(await count(),0);
    assert.match(await page.innerText("#r-cards"),/brak porównania/);
    await page.click("#r-evidence button");
    assert.equal(await id(),"p_9");
    await page.goto(process.argv[1]+"#p_3");
    await page.waitForFunction(()=>document.querySelector("#r-pid").textContent==="p_3");
    await page.click(".r-signals summary");
    assert.equal(await page.locator(".r-signals td").count(),12);
    for(const width of [320,375,780,840,1024,1440]){
      await page.setViewportSize({width,height:800});
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth),"width "+width);
    }
    assert.doesNotMatch(await page.innerText("body"),/undefined|NaN|Infinity/);
    await page.goto(process.argv[2]+"#p_2");
    const runs=page.locator(".r-signals").filter({hasText:"Ciągły zakres"});
    assert.equal(await runs.count(),2);
    for(const i of [0,1]){
      const run=runs.nth(i);
      await run.locator("summary").click();
      const bounds=await run.locator(".r-run").allTextContents();
      assert.equal(bounds[1-i],i ? "p_2 · v2 · 201–250" : "p_2 · v2 · 1–50");
      assert.equal(await run.locator("mark").count(),2);
      const marked=await run.locator("mark").allTextContents();
      assert.equal(marked.map(s=>s.trim().split(/\s+/).length).reduce((a,b)=>a+b),150);
    }
    assert.deepEqual(errors,[]);
  } finally {await browser.close()}
})().catch(err=>{console.error(err);process.exit(1)});
"""
