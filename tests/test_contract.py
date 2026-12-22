"""Fixed weights and analytic scores only. No optimizer calls."""

import json

import numpy as np
import pytest
import torch
from test_native import FakeMAEST

from backend import workflow
from backend.config import SHA
from ml.head import CustomHead, track_scores
from ml.native import classify, export_merged, restore_merged, verified_checkpoint
from ml.pipeline import evaluate, load_head, threshold, write_head


def test_bias_roundtrip_and_merging(tmp_path):
    model = FakeMAEST().eval()
    head = CustomHead(3)
    with torch.no_grad():
        head.weight.zero_()
        head.bias.copy_(torch.tensor([-1.0, 0.0, 1.0]))
    target = tmp_path / "head"
    labels = ["Ритм", "Тест", "Свой жанр"]
    write_head(target, head, labels, SHA, [0.35, 0.50, 0.65])
    clone, meta = load_head(target, SHA)
    assert meta["labels"] == labels
    audio = torch.zeros(3 * 768)
    old, new = classify(model, audio, clone)
    torch.testing.assert_close(new, head.bias.sigmoid())
    export_merged(model, clone, labels, tmp_path / "fixture.safetensors")
    merged = restore_merged(FakeMAEST(), labels, tmp_path / "fixture.safetensors")
    torch.testing.assert_close(
        merged(audio)[0].sigmoid().mean(0), torch.cat([old, new])
    )
    with pytest.raises(ValueError):
        load_head(target, "0" * 64)
    for field, value in [
        ("labels", ["A", "a", "C"]),
        ("thresholds", [2] * 3),
        ("thresholds", [0.4]),
        ("pooling", "mean"),
        ("normalization", "l2"),
    ]:
        (target / "custom-head.json").write_text(
            json.dumps(dict(meta, **{field: value}))
        )
        with pytest.raises(ValueError):
            load_head(target, SHA)
    (target / "custom-head.json").write_text(json.dumps(meta))
    (target / "custom-head.safetensors").write_bytes(b"broken")
    with pytest.raises(ValueError):
        load_head(target, SHA)


def test_pool_order():
    h = CustomHead(1)
    with torch.no_grad():
        h.weight.zero_()
        h.bias.zero_()
        h.weight[0, 0] = 1
    x = torch.zeros(2, 768)
    x[0, 0] = 8
    assert 0.74 < track_scores(h, x).item() < 0.76
    assert h(x.mean(0)).sigmoid().item() > 0.97


def test_masks_and_thresholds():
    p = np.array([0.3, 0.8, 0.99])
    y = np.array([0, 1, -1])
    assert threshold(p, y) == 0.5
    assert evaluate(p, y, 0.5) == {"ap": 1.0, "f1": 1.0}
    assert evaluate(p, np.array([-1] * 3), 0.5) == {"ap": None, "f1": None}
    with pytest.raises(ValueError):
        threshold(p, np.ones(3))


def test_hash_and_path(tmp_path):
    p = tmp_path / "invalid.ckpt"
    p.write_bytes(b"bad")
    with pytest.raises(ValueError, match="SHA256"):
        verified_checkpoint(p, SHA)
    with pytest.raises(ValueError):
        workflow.score(tmp_path, p, "cpu", "../x")


def test_feature_cache_reuses_unchanged_audio_only(tmp_path, monkeypatch):
    import soundfile as sf

    from backend.audio import link_file
    from ml import native

    source = tmp_path / "test.wav"
    sf.write(source, np.zeros(16000), 16000)
    key = link_file(tmp_path, source)["id"]
    calls = []

    def extract(*args):
        calls.append(1)
        return torch.zeros(1, 519), torch.ones(1, 768)

    monkeypatch.setattr(native, "extract", extract)
    assert not (tmp_path / "features").exists()
    for _ in range(2):
        logits, x = workflow.load_features(None, tmp_path, key, "cpu")
        assert logits.shape == (1, 519) and x.shape == (1, 768)
    assert len(calls) == 1
    sf.write(source, np.zeros(17000), 16000)
    with pytest.raises(ValueError, match="изменился"):
        workflow.load_features(None, tmp_path, key, "cpu")
    assert len(calls) == 1


def test_inference_reuses_only_unchanged_model(tmp_path, monkeypatch):
    checkpoint = tmp_path / "fixture.ckpt"
    checkpoint.write_bytes(b"first")
    loads = []

    def load(path, sha, device):
        loads.append((path, sha, device))
        if path.read_bytes() != b"first":
            raise ValueError("Checkpoint SHA256 mismatch")
        return FakeMAEST().eval()

    monkeypatch.setattr(workflow, "model_from", load)
    monkeypatch.setattr(
        workflow,
        "load_features",
        lambda *_: (torch.zeros(1, 519), torch.zeros(1, 768)),
    )
    for key in ("a", "b", "a"):
        workflow.score(tmp_path, checkpoint, "cpu", key * 64)
    assert loads == [(checkpoint, SHA, "cpu")]
    workflow.score(tmp_path, checkpoint, "cuda", "a" * 64)
    assert [device for _, _, device in loads] == ["cpu", "cuda"]
    replacement = tmp_path / "other.ckpt"
    replacement.write_bytes(b"other")
    replacement.replace(checkpoint)
    with pytest.raises(ValueError, match="SHA256"):
        workflow.score(tmp_path, checkpoint, "cuda", "a" * 64)
