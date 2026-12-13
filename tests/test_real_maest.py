"""Opt-in verification of upstream inference. Uses only technical signals, never fits a model."""

import hashlib
import os

import pytest
import torch

from backend import config, workflow
from ml.head import CustomHead, track_scores
from ml.native import classify, extract
from ml.pipeline import load_head, write_head

pytestmark = pytest.mark.skipif(
    os.getenv("HEADLAB_VERIFY_MODEL") != "1", reason="explicit real checkpoint test"
)


def test_real_blocks_and_head(tmp_path):
    path = config.MODEL

    def digest():
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    assert digest() == config.SHA
    model = workflow.model_from(path)
    assert len(model.labels) == 519 and not model.training
    # One, two and three blocks. Non-musical test pulses exercise the last partial window.
    with torch.no_grad():
        for length, blocks in [(1, 1), (61, 2), (91, 3)]:
            signal = torch.zeros(16000 * length)
            signal[::16057] = 0.23
            native, raw = model(signal)
            logits, x = extract(model, signal)
            assert logits.shape == (blocks, 519) and x.shape == (blocks, 768)
            torch.testing.assert_close(native, logits, atol=2e-5, rtol=1e-4)
            torch.testing.assert_close(model.head[0](raw), x, atol=2e-5, rtol=1e-4)
            native_probs = native.sigmoid().mean(0)
            torch.testing.assert_close(
                native_probs, logits.sigmoid().mean(0), atol=2e-5, rtol=1e-4
            )
            print(
                "seconds",
                length,
                "shape",
                list(x.shape),
                "max_abs_logit_delta",
                float((native - logits).abs().max()),
            )
        head = CustomHead(3).eval()
        head.weight.zero_()
        head.bias.copy_(torch.tensor([-0.5, 0.0, 0.5]))
        write_head(tmp_path / "head", head, ["A", "B", "C"], config.SHA, [0.5] * 3)
        reloaded, _ = load_head(tmp_path / "head", config.SHA)
        base, custom = classify(model, signal, reloaded)
        official, labels = model.predict_labels(signal)
        assert list(labels) == list(model.labels)
        torch.testing.assert_close(
            base, torch.as_tensor(official).flatten(), atol=2e-5, rtol=1e-4
        )
        torch.testing.assert_close(custom, track_scores(head, x))
        print(
            "base",
            len(base),
            "custom",
            len(custom),
            "max_abs_prob_delta",
            float((base - torch.as_tensor(official).flatten()).abs().max()),
        )
    assert digest() == config.SHA
