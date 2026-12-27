"""Standalone Bielik scorer for Colab. GPU packages are only needed at runtime."""

from bisect import bisect_right
from importlib.metadata import version
from math import exp, fsum, isfinite, sqrt
from statistics import mean, pstdev


MODEL_ID = "speakleash/Bielik-7B-v0.1"
MODEL_REVISION = "ac6440afc74b8184953716e909563efd987607c8"
MAX_TOKENS = 1024
WINDOW_STRIDE = 512
MIN_SCORED_TOKENS = 10
DISTRIBUTION_BATCH = 32


def load_bielik(precision):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    if precision not in {"NF4", "FP16"}:
        raise ValueError("Wybierz NF4 albo FP16.")
    if not torch.cuda.is_available():
        raise RuntimeError("W Colab wybierz środowisko wykonawcze z GPU i uruchom ponownie.")
    key = (MODEL_ID, MODEL_REVISION, precision, torch.cuda.current_device())
    cached = globals().get("_BIELIK_CACHE")
    if cached is not None and cached[0] == key:
        print("Bielik · używam modelu już załadowanego na GPU.")
        return cached[1], cached[2]
    if cached is not None:
        del globals()["_BIELIK_CACHE"]
        del cached
        torch.cuda.empty_cache()

    print(f"Bielik · ładuję model w trybie {precision}.")
    common = {"revision": MODEL_REVISION, "trust_remote_code": False}
    tokenizer = AutoTokenizer.from_pretrained(MODEL_ID, use_fast=True, **common)
    if not tokenizer.is_fast:
        raise RuntimeError("Mapa tokenów wymaga szybkiego tokenizera.")
    options = {
        "device_map": {"": torch.cuda.current_device()},
        "dtype": torch.float16,
        "use_safetensors": True,
    }
    if precision == "NF4":
        options["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.float16,
        )
    model = AutoModelForCausalLM.from_pretrained(MODEL_ID, **common, **options)
    model.eval()
    globals()["_BIELIK_CACHE"] = key, model, tokenizer
    return model, tokenizer


def scoring_windows(length, max_len=MAX_TOKENS, stride=WINDOW_STRIDE):
    """Yield context start, stop, and first previously unscored target."""
    if not 0 < stride < max_len:
        raise ValueError("Wymagane 0 < stride < max_len.")
    next_target = 1
    for start in range(0, length, stride):
        stop = min(start + max_len, length)
        if next_target < stop:
            yield start, stop, next_target
            next_target = stop
        if stop == length:
            break


def compute_section_token_signals(text, model, tokenizer):
    import torch
    encoded = tokenizer(text, return_tensors="pt", return_offsets_mapping=True, add_special_tokens=True)
    ids = encoded["input_ids"].to(model.device)
    offsets = encoded["offset_mapping"][0].tolist()
    values = []
    with torch.inference_mode():
        for start, stop, first_target in scoring_windows(len(offsets)):
            logits = model(input_ids=ids[:, start:stop], use_cache=False).logits[0]
            for first in range(first_target, stop, DISTRIBUTION_BATCH):
                last = min(first + DISTRIBUTION_BATCH, stop)
                logp = logits[first - start - 1:last - start - 1].float().log_softmax(dim=-1)
                actual_ids = ids[0, first:last]
                actual = logp.gather(1, actual_ids[:, None]).squeeze(1)
                top = logp.topk(min(10, logp.shape[-1]), dim=-1).indices
                hit = (top == actual_ids[:, None]).any(dim=-1)
                probability = logp.exp()
                expected = (probability * logp).sum(dim=-1)
                variance = (probability * (logp - expected[:, None]).square()).sum(dim=-1)
                signals = torch.stack((-actual, hit.float(), actual - expected, variance), dim=1)
                values.extend(map(tuple, signals.cpu().tolist()))
            del logits
    if len(values) != max(0, len(offsets) - 1):
        raise RuntimeError("Liczba wyników nie odpowiada zakresom tokenów.")
    return zip(offsets[1:], values, strict=True)


def assign_tokens(text, spans, token_signals):
    """Give each token to the paragraph with greatest overlap. Ties go left."""
    ends = [end for _, end in spans]
    assigned = [[] for _ in spans]
    for (start, end), signals in token_signals:
        if not (0 <= start < end <= len(text)):
            continue
        best_index = None
        best_overlap = 0
        for index in range(bisect_right(ends, start), len(spans)):
            left, right = spans[index]
            if left >= end:
                break
            overlap = min(end, right) - max(start, left)
            if overlap > best_overlap:
                best_index, best_overlap = index, overlap
        if best_index is not None:
            left, right = spans[best_index]
            assigned[best_index].append((max(start, left) - left, min(end, right) - left, signals))
    return assigned


def heatmap_pieces(text, tokens):
    """Keep character reproduction independent from token statistics."""
    pieces = []
    cursor = 0
    for start, end, (nll, *_) in sorted(tokens, key=lambda token: token[0]):
        if end <= cursor:
            continue
        if start > cursor:
            pieces.append([text[cursor:start], None])
        pieces.append([text[max(cursor, start):end], round(nll, 3)])
        cursor = end
    if cursor < len(text):
        pieces.append([text[cursor:], None])
    return pieces


def summarize_token_signals(tokens):
    count = len(tokens)
    if count < MIN_SCORED_TOKENS:
        return None
    nll, hits, delta, variance = zip(*(signals for _, _, signals in tokens), strict=True)
    if not all(isfinite(value) for column in (nll, hits, delta, variance) for value in column):
        raise RuntimeError("Model zwrócił niefinitywne wyniki. Sprawdź GPU i ustawienie precyzji.")
    total = fsum(nll)
    average = total / count
    z = fsum(delta) / sqrt(max(fsum(variance), 1e-6))
    smoothed = [mean(nll[i:i + 16]) for i in range(0, count - 15, 8)] if count >= 24 else nll
    return {
        "token_count": count,
        "nll_sum": total,
        "nll_mean": average,
        "ppl": exp(average),
        "top10_rate": 100 * fsum(hits) / count,
        "fast_detect_z": z,
        "fast_detect_z100": z * sqrt(100 / count),
        "nll_smooth_std": pstdev(smoothed),
    }


def score_passage(paragraphs, model, tokenizer, include_text):
    chunks = [p["text"] for p in paragraphs]
    text = "\n\n".join(chunks)
    spans = []
    cursor = 0
    for chunk in chunks:
        end = cursor + len(chunk)
        spans.append((cursor, end))
        cursor = end + 2
    signals = compute_section_token_signals(text, model, tokenizer)
    for paragraph, tokens in zip(paragraphs, assign_tokens(text, spans, signals), strict=True):
        if paragraph["short_paragraph"]:
            continue
        paragraph["neural"] = summarize_token_signals(tokens)
        if paragraph.get("evidence") and paragraph["neural"] is not None:
            # Offsets and unrounded losses retain overlapping tokenizer offsets.
            paragraph["neural"]["evidence"] = [(a, b, values[0]) for a, b, values in tokens]
        if include_text and paragraph["neural"] is not None:
            paragraph["tokens"] = heatmap_pieces(paragraph["text"], tokens)


def score_paragraphs_neural(sections, paragraphs, model, tokenizer, context_mode, include_text):
    grouped = {section["id"]: [] for section in sections}
    for paragraph in paragraphs:
        paragraph["neural"] = None
        if not paragraph["excluded"]:
            grouped[paragraph["section_id"]].append(paragraph)
    for eligible in grouped.values():
        if context_mode == "sekcja":
            if any(not p["short_paragraph"] for p in eligible):
                score_passage(eligible, model, tokenizer, include_text)
        else:
            for paragraph in eligible:
                if not paragraph["short_paragraph"]:
                    score_passage([paragraph], model, tokenizer, include_text)


def runtime_metadata(model, tokenizer, precision):
    import torch
    packages = ("torch", "transformers", "accelerate", "markdown-it-py")
    if precision == "NF4":
        packages += ("bitsandbytes",)
    return {
        "model_id": MODEL_ID,
        "model_revision": getattr(model.config, "_commit_hash", None) or MODEL_REVISION,
        "tokenizer": type(tokenizer).__name__,
        "tokenizer_revision": MODEL_REVISION,
        "precision": precision,
        "max_tokens": MAX_TOKENS,
        "stride": WINDOW_STRIDE,
        "min_scored_tokens": MIN_SCORED_TOKENS,
        "runtime": {package: version(package) for package in packages},
        "gpu": torch.cuda.get_device_name(model.device),
    }
