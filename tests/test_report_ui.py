import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from jsa.report import render_report


class ReportUiTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js required')
    def test_map_filter_and_metric_use_same_document_ranking(self):
        rows = [dict(id=f'p{i}', section_id='s0' if i < 3 else 's1', word_count=50,
                     excluded=False, short_paragraph=False, text=f'Tekst {i}',
                     neural=dict(ppl=i + 2, top10_rate=80 + i,
                                 fast_detect_z=i, token_count=12, nll_sum=12))
                for i in range(6)]
        data = dict(meta=dict(report_mode='full', run_id='test', total_words=300),
                    sections=[dict(id='s0', level=1, title='Pierwsza'),
                              dict(id='s1', level=1, title='Druga')], paragraphs=rows)
        with tempfile.TemporaryDirectory() as tmp:
            html = Path(tmp) / 'report.html'
            html.write_text(render_report(data), encoding='utf-8')
            check = Path(__file__).with_name('report_ui_check.js')
            subprocess.run(['node', str(check), str(html)], check=True, capture_output=True, text=True)
