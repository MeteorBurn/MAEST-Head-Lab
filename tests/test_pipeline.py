import json

import numpy as np
import pytest

from ml.pipeline import read_dataset


def test_dataset(tmp_path):
    np.save(tmp_path / "x.npy", np.zeros((2, 768), dtype=np.float32))
    obj = {
        "feature_stage": "maest_head_layernorm_output_v1",
        "labels": ["a"],
        "tracks": [
            {"split": s, "group": s, "features": "x.npy", "targets": [1]}
            for s in ("train", "validation", "test")
        ],
    }
    p = tmp_path / "manifest.json"
    p.write_text(json.dumps(obj))
    assert len(read_dataset(p)[1]) == 3
    obj["tracks"][1]["group"] = "train"
    p.write_text(json.dumps(obj))
    with pytest.raises(ValueError, match="leakage"):
        read_dataset(p)
