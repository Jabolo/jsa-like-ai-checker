"""Synthetic aggregate views. Optional interaction checks run in headless Chromium."""

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from jsa.research.reader_ui import render_reader


def fixture(blocked=True):
    sections = [
        ("Wstęp", "introduction", 500, 485, 3, 0, 0),
        ("Przegląd literatury", "literature", 2000, 2000, 19, 17, 150),
        ("Wyniki", "results", 2500, 2500, 22, 22, 450),
        ("Dyskusja", "discussion", 1000, 1000, 7, 5, 0),
    ]
    return dict(
        dataset="synthetic-pl",
        backend="bielik",
        words=6000,
        covered=5985,
        windows=51,
        matched=44,
        selected=None if blocked else 600,
        chapters=[
            dict(
                title=title,
                chapter_type=kind,
                words=n,
                covered=k,
                windows=w,
                matched=m,
                selected=None if blocked else s,
            )
            for title, kind, n, k, w, m, s in sections
        ],
        reasons=[
            "Za mała liczba niezależnych prac w zbiorze kontrolnym.",
            "Nie potwierdzono poziomu błędu na odłożonym teście.",
        ]
        if blocked
        else [],
        reference_families=32,
        v2_covered=5200,
        v2_selected=740,
        validation=dict(
            control_families=22 if blocked else 310,
            false_positives=0,
            fpr_upper95=0.127 if blocked else 0.00962,
            target_fpr=0.01,
            target_supported=not blocked,
        ),
        metrics=[
            dict(
                label="Mediana PPL",
                value=3.12,
                unit="",
                detail="Przewidywalność tekstu dla modelu.",
            ),
            dict(
                label="Długość zdań",
                value="17,3",
                unit="słów",
                detail="Średnia dla ocenionych fragmentów.",
            ),
        ],
    )


class ReaderUI(unittest.TestCase):
    def test_strip_unknown_fields_and_escape(self):
        view = fixture()
        view.update(
            author="private-name",
            filename="private-document",
            source_sha="private-hash",
            paragraphs=[dict(text="private-paragraph")],
            dataset="/Users/private-user/files",
        )
        view["chapters"][0]["text"] = "private-excerpt"
        view["chapters"][1]["title"] = r"C:\private-dir\source.docx"
        view["validation"]["records"] = ["private-training-id"]
        view["metrics"][0]["detail"] = "private-file.txt"
        view["reasons"].append("Brak pomiaru dla /vol/private-folder")
        view["reasons"].append("https://private-url.example.com")
        view["reasons"].append("private-address@example.com")
        view["metrics"][0]["raw"] = "private-feature"
        view["metrics"][1]["value"] = "</script><img src=x onerror=alert(1)>"
        view["reasons"].append("A < B & C")
        html = render_reader(view)
        self.assertNotIn("private-", html)
        self.assertNotIn("<img", html)
        self.assertIn("A &lt; B &amp; C", html)
        self.assertIn("default-src 'none'", html)
        self.assertEqual(html.count("</script>"), 1)

    def test_abstention_masks_accidental_selection(self):
        view = fixture()
        view.update(selected=478)
        view["chapters"][0]["selected"] = 278
        html = render_reader(view)
        self.assertIn("Wybór fragmentów wstrzymany", html)
        self.assertNotIn("478", html)
        self.assertNotIn("278", html)
        self.assertNotIn('value="selected"', html)
        self.assertIn("740", html)
        self.assertIn("99,8%", html)
        self.assertIn("86,3%", html)
        self.assertIn("12,7%", html)

    def test_zero_and_absent_are_distinct(self):
        html = render_reader({})
        self.assertIn("Brak wyniku wyboru", html)
        self.assertNotIn("Wcześniejszy przegląd v2", html)
        self.assertNotIn('value="selected"', html)
        view = fixture(False)
        view["selected"] = 0
        view["covered"] = 5999
        html = render_reader(view)
        self.assertIn("Słowa do lektury w v3</h2>\n      <strong>0</strong>", html)
        self.assertIn("99,98%", html)
        self.assertNotIn("Wybór fragmentów wstrzymany", html)

    def test_denominators_and_validation_labels(self):
        view = fixture(False)
        view["covered"] = 4800
        view["selected"] = 600
        html = render_reader(view)
        self.assertIn("80,0%", html)
        self.assertIn("12,5% słów z pomiarem", html)
        self.assertIn("Cel potwierdzony w teście", html)
        self.assertIn("0,962%", html)
        view["validation"]["fpr_upper95"] = None
        html = render_reader(view)
        self.assertIn("Brak potwierdzenia celu", html)
        self.assertNotIn("Cel potwierdzony w teście", html)

    @unittest.skipUnless(shutil.which("node"), "requires Node")
    def test_interactions(self):
        if subprocess.run(
            [
                "node",
                "-e",
                """try {
          process.exit(require('fs').existsSync(process.env.JSA_TEST_CHROMIUM || require('playwright').chromium.executablePath()) ? 0 : 1)
        } catch { process.exit(1) }""",
            ],
            timeout=10,
        ).returncode:
            self.skipTest("No Playwright Chromium installed")
        held = fixture()
        held["chapters"][0]["title"] = "</summary><img src=x onerror=alert(1)>"
        held["metrics"][0]["unit"] = "</script><script>alert(1)</script>"
        with tempfile.TemporaryDirectory() as tmp:
            urls = []
            for n, data in enumerate((held, fixture(False), {})):
                path = Path(tmp) / f"preview-{n}.html"
                path.write_text(render_reader(data), encoding="utf-8")
                urls.append(path.as_uri())
            subprocess.run(["node", "-e", _UI, *urls], check=True, timeout=45)


_UI = r"""
const assert=require('node:assert/strict'),{chromium}=require('playwright');
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.JSA_TEST_CHROMIUM,headless:true});
 try {
  const page=await browser.newPage(),errors=[];
  page.setDefaultTimeout(4000);
  page.on('dialog',dlg=>{errors.push(dlg.message());dlg.dismiss()});
  page.on('pageerror',err=>errors.push(err.message));
  page.on('request',req=>{if(!req.url().startsWith('file:')) errors.push('not offline')});
  const count=()=>page.locator('.chapter:visible').count();
  await page.goto(process.argv[1]);
  assert.equal(await page.locator('img').count(),0);
  assert.match(await page.innerText('#status'),/wstrzymany/);
  assert.equal(await count(),4);
  const overall=await page.innerText('.stats');
  await page.selectOption('#type','results');
  assert.equal(await count(),1);
  await page.click('#toggle');
  assert.match(await page.innerText('.chapter:visible'),/22/);
  await page.selectOption('#filter','gap');
  assert.equal(await count(),0);
  assert.ok(await page.isVisible('#empty'));
  await page.click('#reset');
  await page.selectOption('#filter','missing');
  assert.equal(await count(),3);
  assert.equal(await page.innerText('.stats'),overall);
  await page.goto(process.argv[2]);
  assert.doesNotMatch(await page.innerText('#status'),/wstrzymany/);
  await page.selectOption('#filter','selected');
  assert.equal(await count(),2);
  await page.click('#reset');
  await page.click('#toggle');
  assert.equal(await page.locator('details[open]').count(),4);
  for(const width of [320,375,780,1050,1440]){
    await page.setViewportSize({width,height:810});
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'width '+width);
  }
  await page.goto(process.argv[3]);
  assert.ok(await page.isVisible('#empty'));
  assert.doesNotMatch(await page.innerText('body'),/undefined|NaN|Infinity/);
  assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exit(1)});
"""
