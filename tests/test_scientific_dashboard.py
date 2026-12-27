"""Static and optional headless checks with aggregate synthetic examples only."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from jsa.research.dashboard import render_report


def fixture():
    item = {
        "documents": 30,
        "families": 18,
        "positive_documents": 10,
        "human_documents": 20,
        "true_positives": 6,
        "false_positives": 1,
        "true_negatives": 19,
        "false_negatives": 4,
        "positive_families": 8,
        "control_families": 10,
        "family_fpr": 0.1,
        "family_tpr": 0.5,
        "fpr": 0.05,
        "tpr": 0.6,
        "threshold": 0.724,
        "target_fpr": 0.05,
        "independence": True,
        "precision": 6 / 7,
        "coverage": 0.94,
        "abstained": 0,
        "covered_words": 9400,
        "total_words": 10000,
        "unknown_documents": 0,
        "roc_auc": 0.78,
        "average_precision": 0.65,
    }
    meta = {"median": 18, "mad": 1.5, "q05": 15, "q95": 22.9}
    groups = [
        {
            "chapter_type": c,
            "families": 9 - i,
            "discipline": None,
            "opening": None,
            "size": size,
            "units": 31 - i,
            "stats": {"sentence_length_mean": meta},
        }
        for i, (size, c) in enumerate([("150", None), ("300", None), ("150", "results")])
    ]
    return dict(
        dataset="demo-v1",
        backend="local",
        scope="demo",
        status="Próba procedury",
        discovered=100,
        warnings=["Dane testowe."],
        inventory=dict(
            documents=180,
            approved=175,
            words=100000,
            families=60,
            by_label=dict(human=65, historical=20, machine=55, mixed=40),
            by_partition=dict(development=110, calibration=35, test=35),
            by_discipline=dict(engineering=140, economics=40),
            by_year={"2018": 60, "2019": 80, "2020": 40},
            by_permission=dict(local_analysis=180, remote_inference=30),
            by_intervention=dict(A2=20, A4=20),
            by_generator=dict(G1=20, G2=35),
        ),
        reference=dict(
            family_count=25,
            document_count=48,
            min_families=5,
            features=["sentence_length_mean"],
            groups=groups,
        ),
        model=dict(
            target_fpr=0.05,
            threshold=0.724,
            partition_keys=["private-hash"],
            calibration=dict(
                item,
                roc=[[0, 0], [0.05, 0.60], [0.2, 0.9], [1, 1]],
                pr=[[0, 1], [0.6, 6 / 7], [0.9, 0.65], [1, 0.33]],
            ),
            sensitivity=[
                dict(
                    item,
                    target_fpr=0.01,
                    threshold=1.255,
                    tpr=0.4,
                    fpr=0,
                    true_positives=4,
                    false_positives=0,
                    family_fpr=0,
                ),
                item,
            ],
        ),
        evaluation=dict(
            item,
            trial_ids=["private-cases"],
            baseline=dict(item),
            fpr_upper95=0.35,
            target_supported=False,
            fpr_ci95=[0.001, 0.4],
            tpr_ci95=[0.1, 0.85],
            localization=dict(
                annotated_documents=30,
                truth_words=300,
                selected_words=200,
                overlap_words=130,
                precision=0.65,
                recall=130 / 300,
                iou=130 / 370,
            ),
            subgroups=dict(
                discipline={"engineering": item},
                intervention={"A2": item},
                generator={"G1": item},
                institution={"U1": item},
            ),
        ),
        robustness=[
            dict(label="Rozłączność rodzin", passed=True, detail="Oddzielne grupy."),
            dict(label="Zmiana układu", passed=False, detail="Wymaga sprawdzenia."),
        ],
    )


class ScientificDashboard(unittest.TestCase):
    def test_only_aggregate_data(self):
        obj = fixture()
        obj.update(raw_text="private-prose", documents=["private-document"])
        obj["evaluation"].update(roc=[[0.0, 1.0]], sensitivity=[{"private-detail": 3}])
        obj["inventory"]["authors"] = ["private-id"]
        obj["reference"]["groups"][0]["stats"]["sentence_length_mean"]["example"] = (
            "private-passage"
        )
        obj["reference"]["groups"][0]["text"] = "private-title"
        obj["dataset"] = "id</script><img src=x onerror=alert(1)>"
        page = render_report(obj)
        self.assertNotIn("private-", page)
        self.assertNotIn("<img", page)
        self.assertEqual(page.count("</script>"), 2)
        payload = json.loads(page.split('type="application/json">')[1].split("</script>")[0])
        self.assertEqual(payload["dataset"], obj["dataset"])
        self.assertNotIn("sensitivity", payload["evaluation"])
        self.assertNotIn("roc", payload["evaluation"])
        self.assertIn("roc", payload["model"]["calibration"])
        self.assertEqual(payload["evaluation"]["subgroups"]["intervention"]["A2"]["tpr"], 0.6)
        self.assertIn("default-src 'none'", page)

    def test_partial_summary_and_refuse_nonfinite_metrics(self):
        page = render_report({})
        self.assertIn('"scope":"unknown"', page)
        self.assertIn('"model":null', page)
        with self.assertRaises(ValueError):
            render_report(dict(evaluation=dict(tpr=float("nan"))))

    @unittest.skipUnless(shutil.which("node"), "requires Node")
    def test_js_syntax(self):
        js = render_report({}).split("<script>")[-1].split("</script>")[0]
        subprocess.run(["node", "--check"], input=js, check=True, text=True, timeout=10)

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
        synthetic = fixture()
        attack = "</script><img src=x onerror=alert(1)>"
        synthetic.update(warnings=[attack], dataset=attack)
        synthetic["inventory"]["by_discipline"][attack] = 5
        synthetic["evaluation"]["subgroups"]["intervention"][attack] = dict(tpr=0)
        synthetic["robustness"].append(dict(label=attack, detail=attack, passed=None))
        gap = dict(scope="thesis", inventory=dict(documents=0, approved=0), discovered=120)
        gap.update(
            discovery=dict(
                by_year={"2017": 80, "2018": 40},
                by_license={"CC BY": 22, "unknown": 98},
                by_source={"repository": 120},
                by_institution={attack: 50},
            )
        )
        aux = fixture()
        aux.update(
            scope="benchmark",
            stress=[
                dict(
                    percent=percent,
                    pairs=10,
                    flagged=percent // 10,
                    words=1000,
                    exposed=percent * 10,
                    selected=percent * 7,
                    overlap=percent * 6,
                )
                for percent in (0, 5, 10, 25, 50, 75, 100)
            ],
        )

        aux["evaluation"].update(target_supported=True, fpr_upper95=0.0099)
        with tempfile.TemporaryDirectory() as tmp:
            urls = []
            for i, data in enumerate((synthetic, gap, aux)):
                path = Path(tmp) / f"dashboard-{i}.html"
                path.write_text(render_report(data), encoding="utf-8")
                urls.append(path.as_uri())
            subprocess.run(["node", "-e", _UI, *urls], check=True, timeout=60)


_UI = r"""
const {chromium}=require('playwright'),assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({headless:true,executablePath:process.env.JSA_TEST_CHROMIUM});
 try{
  const p=await browser.newPage({viewport:{width:1370,height:890}}),errors=[];
  p.setDefaultTimeout(4000);
  p.on('pageerror',err=>errors.push(err.message));
  p.on('dialog',dlg=>{errors.push(dlg.message());dlg.dismiss()});
  p.on('request',req=>{if(!req.url().startsWith('file:')) errors.push('network')});
  const go=id=>p.click('nav [data-go="'+id+'"]');
  const pages=['corpus','reference','changes','quality','threshold','stability'];
  await p.goto(process.argv[1]);
  assert.equal(await p.locator('nav button').count(),6);
  await p.selectOption('#inventory-view','year');
  assert.equal(await p.locator('.year').count(),3);
  await go('reference');
  assert.equal(await p.locator('.range').count(),2);
  await p.selectOption('#level','1');
  assert.equal(await p.locator('.range').count(),1);
  await p.selectOption('#window','300');
  assert.match(await p.innerText('#reference-table'),/Brak grupy/);
  await go('changes');
  await p.selectOption('#compare','generator');
  assert.match(await p.innerText('#groups'),/G1/);
  await go('quality');
  const original=await p.innerText('#body');
  assert.match(original,/60%/);
  await go('threshold');
  assert.equal(await p.locator('svg.chart').count(),2);
  const preset=await p.innerText('#choice');
  await p.focus('#cut');await p.keyboard.press('Home');
  assert.notEqual(await p.innerText('#choice'),preset);
  assert.match(await p.innerText('#sim'),/40%/);
  await p.click('#reset');assert.equal(await p.innerText('#choice'),preset);
  await go('quality');
  assert.equal(await p.innerText('#body'),original);
  await go('stability');await p.selectOption('#dimension','institution');
  assert.match(await p.innerText('#strata'),/U1/);
  for (const width of [320,768,1150,1440]){
   await p.setViewportSize({width,height:800});
   for (const id of pages){
    await go(id);
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),width+' '+id);
    assert.equal(await p.locator('img').count(),0);
   }
  }
  await p.goto(process.argv[2]);
  assert.equal(await p.locator('#metadata .year').count(),2);
  await p.selectOption('#metadata-view','license');
  assert.match(await p.innerText('#metadata'),/CC BY/);
  await p.selectOption('#metadata-view','institution');
  assert.equal(await p.locator('img').count(),0);
  assert.equal(await p.innerText('#credit'),'');
  for (const id of pages){
   await go(id);assert.ok((await p.innerText('#body')).length>30,id);
   assert.doesNotMatch(await p.innerText('#body'),/undefined|NaN|Infinity|0%/);
   assert.equal(await p.locator('#cut').count(),0);
  }
  await p.goto(process.argv[3]);
  assert.match(await p.innerText('#credit'),/Strebeyko.*CC BY 4.0/);
  assert.equal(await p.locator('#metadata-view').count(),0);
  assert.equal(await p.locator('a[href="https://zenodo.org/records/18919631"]').count(),1);
  await go('changes');
  assert.equal(await p.locator('[aria-label="Wyniki kontrolowanych podmian"] tbody tr').count(),7);
  assert.match(await p.innerText('#body'),/100% podmiany/);
  await p.setViewportSize({width:320,height:740});
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await go('quality');
  assert.match(await p.innerText('#notice'),/innego gatunku/);
  assert.doesNotMatch(await p.innerText('#body'),/cel dla rodzin kontrolnych potwierdzony/i);
  assert.deepEqual(errors,[]);
 }finally{await browser.close()}
})().catch(err=>{console.error(err);process.exit(1)});
"""
