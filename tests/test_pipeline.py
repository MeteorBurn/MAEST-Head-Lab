import json

import numpy as np
import pytest

from ml import pipeline
from ml.pipeline import read_dataset


def test_dataset(tmp_path):
    np.save(tmp_path / "x.npy", np.zeros((2, 768), dtype=np.float32))
    obj = {
        "feature_stage": "maest_head_layernorm_output_v1",
        "labels": ["a"],
        "tracks": [
            {"id": s, "split": s, "features": "x.npy", "targets": [1]}
            for s in ("train", "validation", "test")
        ],
    }
    p = tmp_path / "manifest.json"
    p.write_text(json.dumps(obj))
    assert len(read_dataset(p)[1]) == 3
    obj["tracks"][1]["id"] = "train"
    p.write_text(json.dumps(obj))
    with pytest.raises(ValueError, match="Repeated track"):
        read_dataset(p)


def test_fit_publishes_a_head_that_saw_every_label(tmp_path, monkeypatch):
    """The optimiser step is disabled, so no parameter is ever fitted here."""
    import torch

    monkeypatch.setattr(torch.optim.AdamW, "step", lambda self: None)
    monkeypatch.setattr(pipeline, "baseline", lambda rows, labels: {})
    seen = []
    original = pipeline.optimise

    def record(rows, *args):
        seen.append(len(rows))
        return original(rows, *args)

    monkeypatch.setattr(pipeline, "optimise", record)
    tracks = []
    for i, split in enumerate(["train", "train", "validation", "validation"] * 2):
        name = "test" if i > 5 else split
        x = np.full((2, 768), i / 10, dtype=np.float32)
        np.save(tmp_path / f"{i}.npy", x)
        tracks.append(
            {"id": str(i), "split": name, "features": f"{i}.npy", "targets": [i % 2]}
        )
    manifest = tmp_path / "dataset.json"
    manifest.write_text(
        json.dumps(
            {
                "feature_stage": "maest_head_layernorm_output_v1",
                "checkpoint_sha256": "a" * 64,
                "labels": ["a"],
                "tracks": tracks,
            }
        )
    )
    messages = []
    metrics = pipeline.fit(manifest, tmp_path / "head", 2, progress=messages.append)
    assert seen == [4, 8] and set(metrics["a"]) == {"ap", "f1"}
    assert "Итоговая голова · эпоха 2 из 2" in messages
    history = json.loads((tmp_path / "head" / "history.json").read_text())
    assert len(history) == 2 and set(history[0]) == {"train", "validation"}
    assert pipeline.load_head(tmp_path / "head", "a" * 64)[1]["labels"] == ["a"]
