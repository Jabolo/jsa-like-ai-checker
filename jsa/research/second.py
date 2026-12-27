"""Offline-only conditional token losses from a pinned, independent Polish GPT-2.

Only fetch() contacts the model repository. The scorer loads local data files
directly, without a model hub client, remote Python code, or pickle weights.
"""

from functools import lru_cache
import hashlib
from importlib.metadata import PackageNotFoundError, version
from itertools import islice
import json
import math
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

MODEL = "radlab/polish-gpt2-small-v2"
REVISION = "e630575c347638b681229e504433bf7669198c9d"
_FILES = {
    "config.json": (912, "9cd688fa1ae445de058bf27376f63a5e711d23afa93a3113e95b887f3ea8dda4"),
    "tokenizer.json": (2375270, "5639f9d1b52b39d78c227e50720edb12987f01c67daf73903ecad176f307f475"),
    "model.safetensors": (
        503128704,
        "8c6331a66b16f3873706615f015a50396120b5237ee4750edc2a62cbfaad23e6",
    ),
}
_EXTRAS = {
    "torch": "2.8.0",
    "transformers": "4.57.6",
    "safetensors": "0.6.2",
    "tokenizers": "0.22.1",
}
_WORD = re.compile(r"\b\w+\b")
_WINDOW, _STRIDE = 1024, 512


def signature():
    """Portable protocol identity, available even to the lightweight analysis CLI."""
    spec = ["radlab-cpu-fp32-nll-v1", MODEL, REVISION, _FILES, _EXTRAS, _WINDOW, _STRIDE]
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


class _PublicRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        host = url.hostname or ""
        if (
            url.scheme != "https"
            or url.username is not None
            or url.password is not None
            or not (host == "huggingface.co" or host.endswith((".huggingface.co", ".hf.co")))
        ):
            raise ValueError("Nieoczekiwane przekierowanie pobrania modelu.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _verify(file, size, sha):
    if file.is_symlink() or not file.is_file() or file.stat().st_size != size:
        raise ValueError(f"Brak lub błędny plik modelu {file.name}. Sprawdź lokalny pakiet.")
    with file.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != sha:
            raise ValueError(f"Niezgodny SHA-256 pliku {file.name}.")


def fetch(path):
    """Explicit unauthenticated HTTPS fetch. Never replace a mismatched local file."""
    path = Path(path).expanduser()
    if path.is_symlink():
        raise ValueError("Katalog modelu nie może być dowiązaniem.")
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    for name, (size, sha) in _FILES.items():
        dest = path / name
        if not (dest.is_symlink() or dest.exists()):
            with TemporaryDirectory(dir=path, prefix=".fetch-") as tmp:
                staged = Path(tmp) / name
                url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{name}"
                opener = build_opener(ProxyHandler({}), _PublicRedirect())
                try:
                    with opener.open(url, timeout=90) as response, staged.open("xb") as f:
                        while block := response.read(1024 * 1024):
                            if f.tell() + len(block) > size:
                                raise ValueError("Przekroczony rozmiar pliku modelu.")
                            f.write(block)
                except OSError:
                    raise RuntimeError(f"Błąd pobierania publicznego pliku {name}.") from None
                _verify(staged, size, sha)
                staged.chmod(0o600)
                os.link(staged, dest)
        _verify(dest, size, sha)
    return dict(model=MODEL, revision=REVISION, signature=signature())


@lru_cache(maxsize=1)
def _load(path):
    try:
        for name, expected in _EXTRAS.items():
            if version(name).split("+")[0] != expected:
                raise RuntimeError(f"Pomiar wymaga {name}=={expected}.")
    except PackageNotFoundError:
        raise RuntimeError("Brak opcjonalnych bibliotek. Sprawdź docs/second-model.md.") from None
    import torch
    from safetensors.torch import load_model
    from tokenizers import Tokenizer
    from transformers import GPT2Config, GPT2LMHeadModel

    config = GPT2Config.from_dict(json.loads((path / "config.json").read_bytes()))
    config.use_cache = False
    tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
    with torch.random.fork_rng(devices=[]), torch.device("cpu"):
        network = GPT2LMHeadModel(config).float().eval()
    load_model(network, str(path / "model.safetensors"), strict=True, device="cpu")
    return torch, tokenizer, network


def _chunks(ids):
    """Overlapping context. The first token has no predecessor, all others count once."""
    first = 1
    for start in range(0, len(ids), _STRIDE):
        stop = min(start + _WINDOW, len(ids))
        yield ids[start:stop], first - start - 1
        if stop == len(ids):
            break
        first = stop


def _forward(torch, network, group, losses):
    # Right padding never enters a preceding causal position. Project only
    # targets in use, in small blocks to avoid a batch × length × vocab tensor.
    width = max(len(ids) - 1 for _, ids, _ in group)
    inputs = torch.tensor(
        [ids[:-1] + [0] * (width - len(ids) + 1) for _, ids, _ in group],
        dtype=torch.long,
        device="cpu",
    )
    hidden = network.transformer(input_ids=inputs, use_cache=False).last_hidden_state
    for i, (owner, ids, begin) in enumerate(group):
        target = torch.tensor(ids[1:], dtype=torch.long, device="cpu")
        for a in range(begin, len(target), 128):
            b = min(a + 128, len(target))
            logits = network.lm_head(hidden[i, a:b])
            values = torch.nn.functional.cross_entropy(logits, target[a:b], reduction="none")
            losses[owner].extend(values.tolist())


def _measure_block(texts, bundle):
    torch, tokenizer, network = bundle
    losses = [[] for _ in texts]
    counts = []
    jobs = []
    for i, (text, words) in enumerate(texts):
        ids = tokenizer.encode(text, add_special_tokens=False).ids
        if len(ids) < 2:
            raise ValueError("Za mało tokenów do obliczenia strat.")
        counts.append((len(ids), words))
        jobs.extend((i, chunk, begin) for chunk, begin in _chunks(ids))
    # Bound padded activation size and avoid batching a long context with many short ones.
    batch = []
    with torch.inference_mode():
        for job in sorted(jobs, key=lambda t: len(t[1])):
            if batch and (len(batch) >= 8 or (len(batch) + 1) * len(job[1]) > 2048):
                _forward(torch, network, batch, losses)
                batch = []
            batch.append(job)
        if batch:
            _forward(torch, network, batch, losses)
    for values, (n, words) in zip(losses, counts, strict=True):
        if len(values) != n - 1 or not all(math.isfinite(x) and x >= 0 for x in values):
            raise RuntimeError("Niezgodna liczba lub wartość strat modelu.")
        mean = math.fsum(values) / len(values)
        sd = math.sqrt(math.fsum((x - mean) ** 2 for x in values) / len(values))
        yield dict(nll_mean=mean, token_loss_sd=sd, tokens_per_word=n / words)


def measure(texts, path):
    """Yield three FP32 model measurements per input fragment in its original order."""
    if isinstance(texts, (str, bytes)):
        raise ValueError("Wymagana kolekcja fragmentów.")
    path = Path(path).expanduser()
    if path.is_symlink():
        raise ValueError("Katalog modelu nie może być dowiązaniem.")
    for name, (size, sha) in _FILES.items():
        _verify(path / name, size, sha)
    stream = iter(texts)
    while block := list(islice(stream, 32)):
        validated = []
        for text in block:
            if (
                not isinstance(text, str)
                or len(text) > 10_000
                or not 45 <= (n := len(_WORD.findall(text))) <= 500
            ):
                raise ValueError("Wymagany fragment od 45 do 500 słów, do 10 000 znaków.")
            validated.append((text, n))
        yield from _measure_block(validated, _load(path.resolve()))
