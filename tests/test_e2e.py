import json
import os

import numpy as np
import pytest
import torch
from test_native import FakeMAEST

from ml.native import FEATURE_STAGE, classify, export_merged, restore_merged
from ml.pipeline import fit, load_head


@pytest.mark.skipif(
    os.getenv("HEADLAB_ALLOW_TEST_TRAINING") != "1",
    reason="Requires explicit opt-in to synthetic fitting",
)
def test_training_export_roundtrip(tmp_path):
    rng = np.random.default_rng(42)
    rows = []
    sha = "a" * 64
    for split in ("train", "validation", "test"):
        for i in range(12):
            y = [i % 2, (i // 2) % 2]
            x = rng.normal(0, 0.1, (3, 768)).astype("float32")
            x[:, 0] = 2 * y[0] - 1
            x[:, 1] = 2 * y[1] - 1
            name = f"{split}-{i}.npy"
            np.save(tmp_path / name, x)
            rows.append(
                {
                    "split": split,
                    "group": f"{split}-{i}",
                    "features": name,
                    "targets": y,
                }
            )
    manifest = tmp_path / "dataset.json"
    manifest.write_text(
        json.dumps(
            {
                "labels": ["custom-a", "custom-b"],
                "feature_stage": FEATURE_STAGE,
                "checkpoint_sha256": sha,
                "tracks": rows,
            }
        )
    )
    metrics = fit(manifest, tmp_path / "head", epochs=15)
    assert all(m["ap"] > 0.8 for m in metrics.values())
    head, meta = load_head(tmp_path / "head", sha)
    model = FakeMAEST().eval()
    clone = FakeMAEST().eval()
    x = torch.randn(3 * 768)
    old, new = classify(model, x, head)
    path = tmp_path / "merged.safetensors"
    export_merged(model, head, meta["labels"], path)
    restore_merged(clone, meta["labels"], path)
    scores = clone(x)[0].sigmoid().mean(0)
    torch.testing.assert_close(scores, torch.cat([old, new]))
