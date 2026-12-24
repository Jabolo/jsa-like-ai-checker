import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from jsa import cli, model

SAMPLE = Path(__file__).resolve().parents[1] / 'sample/przykladowa_praca.docx'


def simulate(folder, data):
    rows = data['rows']
    sections = [{'id': key} for key in dict.fromkeys(p['section_id'] for p in rows)]
    def signals(text, *_):
        return [(m.span(), (2., 1., 0.1, 0.4)) for m in re.finditer(r'\S+', text)]
    with patch.object(model, 'compute_section_token_signals', signals):
        model.score_paragraphs_neural(sections, rows, None, None, data['context'], True)
    return dict(rows=[dict(neural=p['neural'], tokens=p.get('tokens')) for p in rows],
                meta=dict(model_id=model.MODEL_ID, model_revision=model.MODEL_REVISION,
                          precision='NF4', gpu='test T4', model_ran=True))


class Flow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(os.environ, JSA_HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)

    def invoke(self, *args, status=0):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli.main([*map(str, args), '--json'])
        self.assertEqual(rc, status, out.getvalue())
        return json.loads(out.getvalue())

    @patch('jsa.remote._run', side_effect=simulate)
    def test_roundtrip(self, run):
        preview = self.invoke('check', SAMPLE, '--preview')
        self.assertEqual(preview['eligible'], 6)
        run.assert_not_called()
        a = self.invoke('check', SAMPLE)
        self.assertEqual(a['scored_words'],281)
        self.assertIn('series_count', a)
        self.assertIn('selected_words', a)
        self.assertIn('<html', Path(a['report']).read_text())
        self.assertNotIn('Celem przykładowego', Path(a['metrics']).read_text())
        b = self.invoke('check', SAMPLE, '--threshold','3')
        self.assertFalse(b['model_ran'])
        self.assertEqual(run.call_count,1)
        self.assertEqual(b['cached_groups'],a['computed_groups'])
        from docx import Document
        d = Document(SAMPLE)
        next(p for p in d.paragraphs if p.text.startswith('Celem')).add_run(' Zmiana.')
        revised = self.root / 'v2.docx'
        d.save(revised)
        c = self.invoke('check', revised)
        self.assertEqual(c['computed_groups'],1)
        self.assertEqual(c['cached_groups'],a['computed_groups']-1)
        self.assertEqual(len(run.call_args.args[1]['rows']),2)
        diff = self.invoke('diff',a['run_id'],c['run_id'])
        self.assertEqual(diff['counts'], dict(changed=1, unchanged=5, added=0, removed=0))
        comparison = self.root / 'comparison.html'
        result = self.invoke('diff', a['run_id'], c['run_id'], '--html', comparison)
        self.assertEqual(result['html'], str(comparison))
        self.assertIn('Porównanie analiz', comparison.read_text())
        self.assertEqual(comparison.stat().st_mode & 0o777, 0o600)
        self.invoke('diff', a['run_id'], c['run_id'], '--html', comparison, status=1)
        self.assertIn('Porównanie analiz', comparison.read_text())
        self.assertEqual(len(self.invoke('history')),3)
        self.assertEqual(self.invoke('check',revised,'--context','akapit')['computed_groups'],6)
        self.assertEqual(self.invoke('check',revised,'--refresh')['cached_groups'],0)

    @patch('jsa.remote._run', side_effect=RuntimeError('unexpected inference'))
    def test_offline_report_and_safe_output(self, run):
        rows = [dict(id=str(i), section_id='s', word_count=10, excluded=False,
                     short_paragraph=False, text='Text', neural=dict(ppl=i + 1))
                for i in range(9)]
        export = dict(meta=dict(report_mode='full', scored_words=90),
                      sections=[dict(id='s', level=1, title='Title')], paragraphs=rows)
        source = self.root / 'full.json'
        source.write_text(json.dumps(export))
        destination = self.root / 'new.html'
        with patch('jsa.cli.report.render_report', return_value=None):
            self.invoke('report', source, '--output', destination, status=1)
        self.assertFalse(destination.exists())
        self.assertEqual(list(self.root.glob('.jsa-report-*')), [])
        result = self.invoke('report', source, '--output', destination)
        self.assertEqual(result, dict(series_count=1, selected_words=30,
                                      scored_words=90, report=str(destination)))
        self.assertIn('<html', destination.read_text())
        self.assertEqual(destination.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(source.read_text()), export)
        self.assertFalse((self.root / 'runs').exists())
        self.invoke('report', source, '--output', destination, status=1)
        self.assertIn('<html', destination.read_text())
        link = self.root / 'link.html'
        link.symlink_to(destination)
        self.invoke('report', source, '--output', link, status=1)
        export['meta']['report_mode'] = 'aggregate'
        source.write_text(json.dumps(export))
        self.invoke('report', source, '--output', self.root / 'bad.html', status=1)
        self.assertFalse((self.root / 'bad.html').exists())
        run.assert_not_called()

    @patch('jsa.remote._run', side_effect=simulate)
    def test_short_context(self, run):
        f = self.root / 'short.md'
        for short in ('A','B'):
            f.write_text('# Title\n\n'+short+'\n\n'+'Long text '*50)
            self.assertEqual(self.invoke('check', f)['computed_groups'],1)
        self.assertEqual(len(run.call_args.args[1]['rows']),2)

    @patch('jsa.remote._run', side_effect=RuntimeError('offline'))
    def test_error_no_history(self, run):
        self.assertEqual(self.invoke('check',SAMPLE,status=1)['message'],'offline')
        self.assertEqual(self.invoke('history'),[])
        self.invoke('check',SAMPLE,'--min-words','0',status=1)
        run.assert_called_once()
