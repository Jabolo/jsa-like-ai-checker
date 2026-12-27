"""Integrity, limits and a fully local optional reference-model smoke check."""

import hashlib
from importlib.util import find_spec
from io import BytesIO
import math
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from jsa.research import second


class SecondTest(unittest.TestCase):
    def test_overlap_counts_every_target_once(self):
        for size in (2, 1024, 1025, 1536, 1537, 3005):
            out = []
            for block, start in second._chunks(list(range(size))):
                self.assertLessEqual(len(block), 1024)
                out.extend(block[start + 1 :])
            self.assertEqual(out, list(range(1, size)))

    def test_fetch_pinned_idempotent_and_offline(self):
        expected = b"mock file"
        files = {"config.json": (len(expected), hashlib.sha256(expected).hexdigest())}
        with (
            TemporaryDirectory() as tmp,
            patch.object(second, "_FILES", files),
            patch.object(second, "build_opener") as factory,
        ):
            opener = factory.return_value
            opener.open.return_value = BytesIO(expected)
            self.assertEqual(second.fetch(tmp), second.fetch(tmp))
            opener.open.assert_called_once()
            self.assertEqual(
                opener.open.call_args.args[0],
                f"https://huggingface.co/{second.MODEL}/resolve/{second.REVISION}/config.json",
            )
            file = Path(tmp) / "config.json"
            self.assertEqual(file.read_bytes(), expected)
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            file.write_bytes(expected.upper())
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                second.fetch(tmp)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                list(second.measure(["słowo " * 45], tmp))
            self.assertEqual(factory.call_count, 1)
            file.unlink()
            with self.assertRaisesRegex(ValueError, "Brak"):
                list(second.measure(["słowo " * 45], tmp))
            self.assertEqual(factory.call_count, 1)
            opener.open.return_value = BytesIO(expected.upper())
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                second.fetch(tmp)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_untrusted_redirects(self):
        redirect = second._PublicRedirect()
        for url in ("http://huggingface.co/", "https://not-hf.co/", "https://u@huggingface.co/"):
            with self.assertRaises(ValueError):
                redirect.redirect_request(None, None, 302, None, None, url)

    def test_lengths_and_empty_collection(self):
        with (
            TemporaryDirectory() as tmp,
            patch.object(second, "_FILES", {}),
            patch.object(second, "_load") as load,
        ):
            self.assertEqual(list(second.measure([], tmp)), [])
            for values in (
                "słowo " * 50,
                [None],
                ["x " * 44],
                ["x " * 501],
                ["x " * 49 + "z" * 10000],
            ):
                with self.assertRaises(ValueError):
                    list(second.measure(values, tmp))
            load.assert_not_called()

    def test_protocol_and_allowlist(self):
        self.assertEqual(set(second._FILES), {"config.json", "tokenizer.json", "model.safetensors"})
        baseline = second.signature()
        self.assertRegex(baseline, r"^[0-9a-f]{64}$")
        with patch.object(second, "_STRIDE", 511):
            self.assertNotEqual(second.signature(), baseline)

    @unittest.skipUnless(
        all(find_spec(p) for p in second._EXTRAS), "Optional second model libraries absent"
    )
    def test_synthetic_cpu(self):
        path = Path(os.environ.get("JSA_SECOND_MODEL", "~/.cache/jsa-second/model")).expanduser()
        if not path.is_dir():
            self.skipTest("Pinned model not installed. No automatic download.")
        pieces = [
            "To jest test polskiego tokenizera. " * 12,
            "Zwykły tekst testowy w języku polskim. " * 24,
            "źdźbło " * 500,
        ]
        with (
            patch.object(second, "build_opener", side_effect=AssertionError("network")),
            patch("socket.socket.connect", side_effect=AssertionError("network")),
        ):
            forward = list(second.measure(iter(pieces), path))
            reverse = list(second.measure(reversed(pieces), path))
            torch, tokenizer, network = second._load(path.resolve())
            self.assertFalse(network.training)
            self.assertEqual(network.device.type, "cpu")
            self.assertEqual(network.dtype, torch.float32)
            self.assertEqual(len(forward), len(pieces))
            self.assertGreater(len(tokenizer.encode(pieces[-1]).ids), 1024)
            for text, a, b in zip(pieces, forward, reversed(reverse), strict=True):
                self.assertEqual(set(a), {"nll_mean", "token_loss_sd", "tokens_per_word"})
                self.assertTrue(all(math.isfinite(x) and x > 0 for x in a.values()))
                for key in a:
                    self.assertAlmostEqual(a[key], b[key], places=5)
                ids = tokenizer.encode(text, add_special_tokens=False).ids
                self.assertEqual(a["tokens_per_word"], len(ids) / len(text.split()))
            # Compare the first document against a direct, unpadded GPT-2 forward.
            with torch.inference_mode():
                ids = torch.tensor(tokenizer.encode(pieces[0], add_special_tokens=False).ids)
                logits = network(ids.unsqueeze(0)).logits[0, :-1]
                losses = torch.nn.functional.cross_entropy(
                    logits, ids[1:], reduction="none"
                ).double()
                self.assertAlmostEqual(forward[0]["nll_mean"], losses.mean().item(), places=5)
                self.assertAlmostEqual(
                    forward[0]["token_loss_sd"], losses.std(correction=0).item(), places=5
                )
