"""Commands used by the local server. Torch loads only for explicit ML operations."""

import json
import os
from datetime import UTC, datetime
from math import gcd
from uuid import uuid4

from .audio import check_duration, path_for
from .config import ARCH, SHA
from .dataset import SPLITS, canonical, fingerprint, split_rows

# The API serializes training and inference. Keep at most one frozen model
# and release it before loading another device or starting a training run.
_inference_cache = {}


def model_from(path, sha=SHA, device="cpu"):
    import torch
    from maest_infer import get_maest

    from ml.native import native_parts, verified_checkpoint

    if sha != SHA:
        raise ValueError("Эта сборка поддерживает только штатные веса MAEST-519.")
    if device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA недоступна. Выберите CPU в настройках.")
    # The upstream release is a plain, complete 159-key state dict.
    # get_maest(checkpoint=...) expects a Lightning wrapper and uses strict=False.
    path = verified_checkpoint(path, sha)
    model = get_maest(arch=ARCH, pretrained=False)
    weights = torch.load(path, map_location="cpu", weights_only=True)
    model.load_state_dict(weights, strict=True)
    del weights
    native_parts(model)
    model.init_melspectrogram()
    return model.requires_grad_(False).eval().to(device)


def waveform(path, check=lambda: None):
    import numpy as np
    import soundfile as sf
    import torch
    from scipy.signal import resample_poly

    with sf.SoundFile(path) as f:
        sr = f.samplerate
        g = gcd(sr, 16000)
        mono = np.empty(f.frames, dtype="float32")
        start = 0
        for block in f.blocks(blocksize=262144, dtype="float32", always_2d=True):
            check()
            mono[start : start + len(block)] = block.mean(axis=1)
            start += len(block)
    check_duration(start / sr)
    check()
    return torch.from_numpy(
        resample_poly(mono[:start], 16000 // g, sr // g).astype("float32", copy=False)
    )


def load_features(model, root, key, device, check=lambda: None):
    """Reuse cached features only while the source still matches its link."""
    import numpy as np
    import torch

    from ml.native import extract

    src = path_for(root, key)
    if not src.is_file():
        raise ValueError("Аудиофайл не найден. Повторите импорт.")
    cache = root / "features" / ("post-ln-v1-" + SHA[:16] + "-" + device)
    cache.mkdir(exist_ok=True, parents=True)
    dest = cache / (key + ".npz")
    if dest.is_file():
        with np.load(dest, allow_pickle=False) as z:
            logits, x = z["logits"], z["x"]
            if (
                x.ndim == 2
                and x.shape[1] == 768
                and len(x)
                and logits.shape == (len(x), 519)
                and np.isfinite(x).all()
                and np.isfinite(logits).all()
            ):
                return torch.from_numpy(logits), torch.from_numpy(x)
        raise ValueError("Повреждён кэш признаков. Удалите файл " + str(dest))
    logits, x = extract(model, waveform(src, check).to(device), check)
    check()
    if path_for(root, key) != src:
        raise ValueError("Источник изменился во время анализа.")
    logits, x = logits.cpu(), x.cpu()
    tmp = dest.with_suffix(".tmp")
    try:
        with tmp.open("wb") as f:
            np.savez(f, logits=logits.numpy(), x=x.numpy())
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return logits, x


def score(root, checkpoint, device, key, run_dir=None, check=lambda: None):
    import torch

    from ml.head import track_scores
    from ml.pipeline import load_head

    check()
    stat = os.stat(checkpoint)
    identity = (checkpoint, device, stat.st_ino, stat.st_size, stat.st_mtime_ns)
    if identity not in _inference_cache:
        _inference_cache.clear()
        _inference_cache[identity] = model_from(checkpoint, SHA, device)
    model = _inference_cache[identity]
    check()
    logits, x = load_features(model, root, key, device, check)
    check()
    original = logits.sigmoid().mean(0).tolist()
    new = []
    if run_dir is not None:
        head, meta = load_head(run_dir, SHA)
        with torch.inference_mode():
            scores = track_scores(head, x).tolist()
        new = [
            {"label": l, "score": s, "threshold": t, "positive": s >= t}
            for l, s, t in zip(meta["labels"], scores, meta["thresholds"], strict=True)
        ]
    return {
        "original": list(zip(model.labels, original)),
        "custom": new,
        "blocks": len(x),
    }


def run(state, root, checkpoint, sha, epochs, progress=lambda s: None, device="cpu"):
    import numpy as np

    from ml.native import FEATURE_STAGE
    from ml.pipeline import fit, load_head

    labels = state["genres"]
    rows = split_rows(state)
    progress("Проверяю и загружаю MAEST")
    _inference_cache.clear()
    model = model_from(checkpoint, sha, device)
    if set(map(canonical, labels)) & set(map(canonical, model.labels)):
        raise ValueError(
            "Название своего жанра совпадает с полным именем исходного класса MAEST."
        )
    ident = uuid4().hex
    work = root / "runs" / ident
    work.mkdir(parents=True)
    (work / "pending").touch()
    for i, r in enumerate(rows, 1):
        progress(f"Признаки · {i} из {len(rows)}")
        _, x = load_features(model, root, r["id"], device)
        r["features"] = f"{i}.npy"
        np.save(work / r["features"], x.numpy())
    del model
    manifest = work / "dataset.json"
    manifest.write_text(
        json.dumps(
            {
                "labels": labels,
                "feature_stage": FEATURE_STAGE,
                "checkpoint_sha256": sha,
                "tracks": rows,
            }
        ),
        encoding="utf8",
    )
    progress("Обучаю дополнительные выходы")
    metrics = fit(manifest, work / "head", epochs, progress=progress)
    _, meta = load_head(work / "head", sha)
    info = {
        "id": ident,
        "created": datetime.now(UTC).isoformat(),
        "source": fingerprint(state),
        "epochs": epochs,
        "device": device,
        "labels": labels,
        "thresholds": meta["thresholds"],
        "counts": {s: sum(r["split"] == s for r in rows) for s in SPLITS},
    }
    # Publication marker. A failed or interrupted experiment never becomes active.
    partial = work / "run.tmp"
    partial.write_text(json.dumps(info, ensure_ascii=False), encoding="utf8")
    os.replace(partial, work / "run.json")
    (work / "pending").unlink(missing_ok=True)
    return ident, metrics
