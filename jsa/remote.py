"""One private job archive per fresh Colab T4. Never forward a local credential."""
from contextlib import nullcontext
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import signal
import sys
import threading
import tempfile
import uuid
from zipfile import ZipFile, ZIP_DEFLATED

from . import model

# Run in a separate Python process so Colab's pre-imported packages cannot
# shadow the versions installed by pip. No document text in CLI exec history.
_JOB = """
import gzip, json, sys, time, zipfile
import jsa_t4_model as m

with zipfile.ZipFile(sys.argv[0]) as z:
    data = json.loads(z.read('input.json'))
rows = data['rows']
sections = [{'id': key} for key in dict.fromkeys(p['section_id'] for p in rows)]
precision = data['precision']
start = time.monotonic()
model, tokenizer = m.load_bielik(precision)
loaded = time.monotonic()
m.score_paragraphs_neural(sections, rows, model, tokenizer, data['context'], True)
metadata = m.runtime_metadata(model, tokenizer, precision)
metadata.update(model_ran=True, load_s=loaded-start, score_s=time.monotonic()-loaded)
results = [{'neural': p['neural'], 'tokens': p.get('tokens')} for p in rows]
with gzip.open(sys.argv[1], 'wt', encoding='utf-8') as f:
    json.dump({'meta': metadata, 'rows': results}, f, ensure_ascii=False, allow_nan=False)
"""

_DRIVER = """
import hashlib, os, subprocess, sys
from pathlib import Path
job = Path('/content/jsa.zip')
if hashlib.sha256(job.read_bytes()).hexdigest() != 'EXPECTED_SHA':
    raise ValueError('JSA_UPLOAD_ERROR')
gpu = subprocess.check_output(['nvidia-smi','--query-gpu=name','--format=csv,noheader'], text=True)
if 'T4' not in gpu.split():
    raise RuntimeError('JSA_WRONG_GPU')
os.environ.update(HF_HUB_DISABLE_TELEMETRY='1', HF_HUB_DISABLE_IMPLICIT_TOKEN='1',
                  HF_HUB_DISABLE_PROGRESS_BARS='1')
subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'markdown-it-py==4.0.0',
                'transformers==4.57.6', 'accelerate==1.12.0', 'bitsandbytes==0.49.2'], check=True)
subprocess.run([sys.executable, str(job), '/content/jsa.gz'], check=True)
print('JSA_SHA=' + hashlib.sha256(Path('/content/jsa.gz').read_bytes()).hexdigest())
"""


def _cli(name, action, *args, timeout=330):
    # The CLI can emit OAuth URLs and proxy tokens even on error. Keep its
    # raw output private and stdout clean for machine-readable callers.
    try:
        proc = subprocess.run(
            ['colab', action, '-s', name, *args], stdin=subprocess.DEVNULL,
            capture_output=True, timeout=timeout, text=True, errors='replace',
        )
    except FileNotFoundError:
        raise RuntimeError('Brak colab. Uruchom uv tool install google-colab-cli.') from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f'colab {action} ({name}) przekroczył limit {timeout} s.') from None
    output = proc.stdout + proc.stderr
    if proc.returncode:
        reason = f'kod {proc.returncode}'
        for marker, message in (
            ('Enter the authorization code', 'wymagane logowanie przez colab usage'),
            ('Unauthorized', 'brak autoryzacji Colab'),
            ('JSA_WRONG_GPU', 'przydzielono GPU inne niż T4'),
            ('JSA_UPLOAD_ERROR', 'błędna suma kontrolna przesłanego pliku'),
            ('CUDA out of memory', 'brak pamięci GPU'),
            ('429 Too Many Requests', 'limit zapytań'),
            ('quota', 'brak dostępnego limitu'),
        ):
            if marker in output:
                reason = message
                break
        raise RuntimeError(f'colab {action} ({name}): {reason}')
    return proc.stdout


def _run(folder, data, upload_guard=nullcontext, *, job_source=_JOB):
    auth = subprocess.run(["colab", "sessions"], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60)
    if auth.returncode or "Enter the authorization code" in (auth.stderr + auth.stdout):
        raise RuntimeError("Brak dostępu do Colaba. Sprawdź colab usage oraz colab sessions.")
    archive = folder / 'jsa.zip'
    with ZipFile(archive, 'w', compression=ZIP_DEFLATED) as z:
        z.write(Path(model.__file__), 'jsa_t4_model.py')
        z.writestr('__main__.py', job_source)
        z.writestr('input.json', json.dumps(data, ensure_ascii=False))
    driver = folder / 'driver.py'
    driver.write_text(_DRIVER.replace('EXPECTED_SHA', hashlib.sha256(archive.read_bytes()).hexdigest()),
                      encoding='utf-8')
    result = folder / 'jsa.gz'
    name = 'jsa-' + uuid.uuid4().hex[:16]
    failure = None
    print(f"Sesja Colab: {name}", file=sys.stderr, flush=True)
    old_handler = None
    if threading.current_thread() is threading.main_thread():
        old_handler = signal.getsignal(signal.SIGTERM)
        def interrupted(signum, frame):
            raise KeyboardInterrupt("Przerwano zadanie Colab")
        signal.signal(signal.SIGTERM, interrupted)
    try:
        _cli(name, 'new', '--gpu', 'T4')
        # Provisioning can take minutes. Serialize the actual upload with any
        # withdrawal, without blocking revocation during startup or scoring.
        with upload_guard():
            _cli(name, 'upload', str(archive), '/content/jsa.zip')
        output = _cli(name, 'exec', '-f', str(driver), '--timeout', '900', timeout=1800)
        digest = re.search(r'JSA_SHA=([0-9a-f]{64})', output)
        if not digest:
            raise RuntimeError('Brak sumy kontrolnej wyniku Colab.')
        _cli(name, 'download', '/content/jsa.gz', str(result))
    except RuntimeError as err:
        failure = err
        raise
    finally:
        if old_handler is not None:
            signal.signal(signal.SIGTERM, signal.SIG_IGN)
        try:
            _cli(name, 'stop')
        except RuntimeError as err:
            prefix = f'{failure}. ' if failure else ''
            raise RuntimeError(f'{prefix}Nie potwierdzono zwolnienia sesji. Sprawdź colab sessions '
                               f'i colab stop -s {name}. {err}') from err
        finally:
            if old_handler is not None:
                signal.signal(signal.SIGTERM, old_handler)
    if hashlib.sha256(result.read_bytes()).hexdigest() != digest[1]:
        raise RuntimeError('Niezgodna suma kontrolna wyniku Colab.')
    return json.loads(gzip.decompress(result.read_bytes()))


def score(sections, paragraphs, context, precision, *, upload_guard=None):
    """Populate neural and tokens in place, keeping short section context."""
    if context not in ('sekcja', 'akapit') or precision not in ('NF4', 'FP16'):
        raise ValueError('Nieobsługiwany kontekst lub precyzja.')
    active = {p['section_id'] for p in paragraphs if not p['excluded'] and not p['short_paragraph']}
    if not active:
        for p in paragraphs:
            p['neural'] = None
            p.pop('tokens', None)
        return {'model_ran': False, 'model_id': model.MODEL_ID, 'model_revision': model.MODEL_REVISION}
    ids = {s['id']: i for i, s in enumerate(sections)}
    targets = [p for p in paragraphs if not p['excluded'] and p['section_id'] in active
               and (context == 'sekcja' or not p['short_paragraph'])]
    rows = [dict(section_id=ids[p['section_id']], text=p['text'], short_paragraph=p['short_paragraph'],
                 excluded=False, evidence=p.get('evidence', False)) for p in targets]
    with tempfile.TemporaryDirectory(prefix='jsa-') as tmp:
        job = dict(rows=rows, context=context, precision=precision)
        if upload_guard is None:
            result = _run(Path(tmp), job)
        else:
            result = _run(Path(tmp), job, upload_guard)
    meta = result['meta']
    if (meta['model_id'] != model.MODEL_ID or meta['model_revision'] != model.MODEL_REVISION
            or meta['precision'] != precision or not meta['model_ran'] or 'T4' not in meta['gpu'].split()):
        raise RuntimeError('Niezgodny model, precyzja lub GPU.')
    pairs = list(zip(targets, result['rows'], strict=True))
    for p, response in pairs:
        neural = response['neural']
        if neural is not None and (p['short_paragraph'] or not math.isfinite(neural['ppl'])
                                   or neural['ppl'] < 1
                                   or ''.join(t[0] for t in response['tokens']) != p['text']):
            raise RuntimeError('Wynik Colab nie odpowiada tekstowi akapitu.')
    for p in paragraphs:
        p['neural'] = None
        p.pop('tokens', None)
    for p, response in pairs:
        if response['neural'] is not None:
            p['neural'] = response['neural']
            p['tokens'] = response['tokens']
    return meta
