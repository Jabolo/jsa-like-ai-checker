"""Synthetic exports only. The optional interaction test needs Playwright Chromium."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from jsa.dashboard_v2 import render_report


def fixture():
    title = 'Rozdział </script><img src=x onerror=alert(1)>'
    meta = dict(source_file='Próba.docx', run_id='demo', min_words=45, report_mode='full',
                model_id='model', precision='NF4', context_mode='sekcja', extraction={})
    row = dict(id='p1', text='Łąka pełna ziół.', original='Łąka pełna ziół (1).',
               chapter_id='s', section_id='s', kind='prose', selected_words=2, word_count=3,
               individual=False, citations=1, spans=[[1,3]], short_paragraph=True,
               neural=dict(ppl=3.12, top10_rate=90, fast_detect_z=.2))
    other = dict(row,id='p2',chapter_id='t',section_id='t',text='Rys. 1 Test',original='Rys. 1 Test',kind='caption',
                 reason='Podpis',selected_words=0,citations=0,spans=[],neural=None)
    window = dict(id='w1',size=3,parts=[['p1',0,3]],selected=True,ppl=3.12)
    summary = dict(total_words=3,scored_words=3,selected_words=2,window_words=3,
                   selected_paragraphs=1,citations=1,excluded_words=3,individual_words=0,passage_words=2)
    return dict(meta=meta,chapters=[dict(summary,id='s',title=title),
                dict(id='t',title='Wykaz',total_words=0,scored_words=0,selected_words=0,window_words=0)],summary=summary,
                sections=[dict(id='s',title=title),dict(id='t',title='Wykaz')],paragraphs=[row,other],windows=[window],
                sensitivity=[dict(label='Próba',selected_words=2)],method='Metoda testowa')


class DashboardTest(unittest.TestCase):
    def test_json_cannot_close_script_tag(self):
        data = fixture()
        page = render_report(data)
        self.assertNotIn('<img src=x', page)
        self.assertEqual(page.count('</script>'), 2)
        payload = page.split('id="data">', 1)[1].split('</script>', 1)[0]
        self.assertEqual(json.loads(payload), data)
        data["meta"]["report_mode"] = "aggregate"
        with self.assertRaises(ValueError):
            render_report(data)

    @unittest.skipUnless(shutil.which('node'), 'Node.js required')
    def test_javascript(self):
        script = render_report(fixture()).split('<script>')[-1].split('</script>')[0]
        subprocess.run(['node', '--check'], input=script, check=True, text=True)

    @unittest.skipUnless(shutil.which('node'), 'Node.js required')
    def test_reader(self):
        if subprocess.run(['node','-e',"""try {
            process.exit(require('fs').existsSync(process.env.JSA_TEST_CHROMIUM || require('playwright').chromium.executablePath()) ? 0 : 1)
        } catch { process.exit(1) }"""]).returncode:
            self.skipTest("Playwright Chromium not installed")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'dashboard.html'
            path.write_text(render_report(fixture()), encoding='utf-8')
            subprocess.run(['node', '-e', _CHECK, path.as_uri()], check=True, timeout=40)


_CHECK = r"""
const {chromium}=require('playwright'), assert=require('node:assert/strict');
(async()=>{
  const browser=await chromium.launch({headless:true,executablePath:process.env.JSA_TEST_CHROMIUM});
  try {
    const page=await browser.newPage();
    const errors=[];
    page.setDefaultTimeout(5000);
    page.on('pageerror',err=>errors.push(err.message));
    page.on('dialog',dlg=>{errors.push(dlg.message());dlg.dismiss()});
    await page.goto(process.argv[1]);
    assert.equal(await page.locator('img').count(),0);
    assert.ok(!(await page.locator('[data-chapter="1"]').isVisible()));
    await page.click('#appendix summary');
    await page.click('[data-chapter="1"]');
    assert.match(await page.innerText('#detail'),/Podpis/);
    await page.click('nav [data-tab="overview"]');
    await page.click('[data-chapter="0"]');
    assert.equal(await page.locator('.item').count(),1);
    assert.equal(await page.innerText('mark'),'pełna ziół');
    await page.getByText('Oryginał z dokumentu',{exact:false}).first().click();
    assert.match(await page.innerText('#detail'), /Łąka pełna ziół \(1\)/);
    await page.check('#done');
    await page.fill('#note','<img src=x>');
    await page.reload();
    await page.click('#start');
    assert.equal(await page.locator('.item').count(),1);
    assert.equal(await page.inputValue('#note'),'<img src=x>');
    assert.ok(await page.isChecked('#done'));
    await page.selectOption('#filter','omitted');
    assert.match(await page.innerText('#detail'),/Podpis/);
    await page.fill('#search','nieistniejące');
    assert.equal(await page.locator('.item').count(),0);
    await page.setViewportSize({width:360,height:720});
    for(const id of ['reading','method','overview']){
      await page.click('nav [data-tab="'+id+'"]');
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),id);
    }
    assert.deepEqual(errors,[]);
  } finally {await browser.close()}
})().catch(err=>{console.error(err);process.exit(1)});
"""
