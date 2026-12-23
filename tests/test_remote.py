"""Offline protocol tests. The packaged job runs with a synthetic model."""
import hashlib
import json
from pathlib import Path
import runpy
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile

from jsa import model, remote


class ColabTest(unittest.TestCase):
    def setUp(self):
        self.sections = [{'id': 42, 'title': 'private'}, {'id': 43}]
        self.rows = [
            dict(section_id=42, text='Żółty', short_paragraph=False, excluded=False),
            dict(section_id=42, text='krótki', short_paragraph=True, excluded=False),
            dict(section_id=42, text='secret', short_paragraph=False, excluded=True),
            dict(section_id=43, text='skip', short_paragraph=True, excluded=False),
        ]
        self.calls = []
        self.failure = None

    def fake_colab(self, cmd, **kwargs):
        self.assertEqual(kwargs['stdin'], subprocess.DEVNULL)
        self.assertGreater(kwargs['timeout'], 0)
        if cmd[1] == "sessions":
            return subprocess.CompletedProcess(cmd, 0, "", "")
        self.calls.append(cmd)
        action = cmd[1]
        stdout = ''
        if self.failure == action:
            raise subprocess.TimeoutExpired(cmd, 5)
        if action == 'upload':
            self.job = Path(cmd[4])
            with zipfile.ZipFile(self.job) as z:
                self.assertEqual(z.read('jsa_t4_model.py'), Path(model.__file__).read_bytes())
                self.data = json.loads(z.read('input.json'))
        elif action == 'exec':
            driver = Path(cmd[5]).read_text()
            compile(driver, 'driver', 'exec')
            self.assertIn(hashlib.sha256(self.job.read_bytes()).hexdigest(), driver)
            result = self.job.with_suffix('.gz')
            meta = dict(model_id=model.MODEL_ID, model_revision=model.MODEL_REVISION,
                        gpu='Tesla T4', precision='NF4')
            # Exercise __main__.py inside the actual upload archive.
            with patch.dict(sys.modules, {'jsa_t4_model': model}), \
                 patch.object(sys, 'argv', [str(self.job), str(result)]), \
                 patch.object(model, 'load_bielik', return_value=(None, None)), \
                 patch.object(model, 'runtime_metadata', return_value=meta), \
                 patch.object(model, 'compute_section_token_signals',
                              return_value=[((0, 5), (1., 1., 0., 1.))] * 10):
                runpy.run_path(str(self.job), run_name='__main__')
            self.raw = result.read_bytes()
            stdout = 'JSA_SHA=' + hashlib.sha256(self.raw).hexdigest()
        elif action == 'download':
            Path(cmd[-1]).write_bytes(self.raw if self.failure != 'corrupt' else b'corrupt')
        return subprocess.CompletedProcess(cmd, 0, stdout, '')

    def invoke(self, context='sekcja'):
        with patch.object(subprocess, 'run', self.fake_colab):
            return remote.score(self.sections, self.rows, context, 'NF4')

    def test_roundtrip(self):
        self.assertTrue(self.invoke()['model_ran'])
        self.assertEqual([x[1] for x in self.calls], ['new', 'upload', 'exec', 'download', 'stop'])
        self.assertEqual(self.calls[0][-2:], ['--gpu', 'T4'])
        self.assertEqual(len({x[3] for x in self.calls}), 1)
        self.assertEqual([r['text'] for r in self.data['rows']], ['Żółty', 'krótki'])
        self.assertNotIn('private', str(self.data))
        self.assertEqual(self.rows[0]['neural']['token_count'], 10)
        self.assertEqual(self.rows[0]['tokens'], [['Żółty', 1.]])
        self.assertTrue(all(r['neural'] is None for r in self.rows[1:]))
        self.assertFalse(self.job.exists())

    def test_paragraph_mode(self):
        self.invoke('akapit')
        self.assertEqual([r['text'] for r in self.data['rows']], ['Żółty'])

    def test_no_candidates(self):
        self.rows.pop(0)
        self.assertFalse(self.invoke()['model_ran'])
        self.assertEqual(self.calls, [])

    def test_failure_does_not_publish_or_reuse_sessions(self):
        names = set()
        for failure in ('new', 'upload', 'exec', 'download', 'corrupt', 'stop'):
            self.failure = failure
            with self.subTest(failure=failure), self.assertRaises(RuntimeError):
                self.invoke()
            self.assertEqual(self.calls[-1][1], 'stop')
            self.assertNotIn(self.calls[-1][3], names)
            names.add(self.calls[-1][3])
            self.assertNotIn('neural', self.rows[0])

    def test_oauth_errors_sanitized(self):
        proc = subprocess.CompletedProcess([], 1, 'Enter the authorization code', 'private')
        with patch.object(subprocess, 'run', return_value=proc), self.assertRaises(RuntimeError) as err:
            remote.score(self.sections, self.rows, 'sekcja', 'NF4')
        self.assertNotIn('private', str(err.exception))
        self.assertIn('colab usage', str(err.exception))
