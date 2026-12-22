"""Commands used by the local server. Torch loads only for explicit ML operations."""

import json
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime
from functools import lru_cache
from uuid import uuid4

from .audio import check_duration, path_for, read_samples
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


@lru_cache(maxsize=16)
def _resampler(rate, device):
    from torchaudio.transforms import Resample

    return Resample(rate, 16000).to(device)


def mono(source):
    """Decode a path or file bytes to a mono tensor at the source rate."""
    import torch

    samples, rate = read_samples(source)
    check_duration(len(samples) / rate)
    return torch.from_numpy(samples.mean(axis=1)), rate


def waveform(source, device="cpu"):
    """Mono 16 kHz signal, resampled on the device that runs MAEST."""
    wave, rate = source if isinstance(source, tuple) else mono(source)
    wave = wave.to(device)
    return wave if rate == 16000 else _resampler(rate, device)(wave)


def feature_dir(root, device):
    # v2: TorchAudio resampling. Never mix with v1 features of the SciPy resampler.
    return root / "features" / ("post-ln-v2-" + SHA[:16] + "-" + device)


def analyzed(root, device):
    folder = feature_dir(root, device)
    if not folder.is_dir():
        return set()
    with os.scandir(folder) as entries:
        return {e.name[:-4] for e in entries if e.name.endswith(".npz")}


def source_file(root, key):
    src = path_for(root, key)
    if not src.is_file():
        raise ValueError("Аудиофайл не найден. Повторите импорт.")
    return src


def compute_features(model, root, key, device, src, wave, check=lambda: None):
    import numpy as np

    from ml.native import extract

    logits, x = extract(model, waveform(wave, device), check)
    check()
    if path_for(root, key) != src:
        raise ValueError("Источник изменился во время анализа.")
    logits, x = logits.cpu(), x.cpu()
    dest = feature_dir(root, device) / (key + ".npz")
    dest.parent.mkdir(exist_ok=True, parents=True)
    tmp = dest.with_suffix(".tmp")
    try:
        with tmp.open("wb") as f:
            np.savez(f, logits=logits.numpy(), x=x.numpy())
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return logits, x


def load_features(model, root, key, device, check=lambda: None):
    """Reuse cached features only while the source still matches its link."""
    import numpy as np
    import torch

    src = source_file(root, key)
    dest = feature_dir(root, device) / (key + ".npz")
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
    return compute_features(model, root, key, device, src, mono(src), check)


def analyze(model, root, keys, device, done, check=lambda: None):
    """Fill the feature cache. Files are decoded ahead while MAEST runs.

    One thread reads whole files, because parallel reads make a hard disk seek.
    `done(key, error)` is called for every track, a bad file never stops the rest.
    """
    workers = 8 if device == "cuda" else 2
    pending = iter(keys)
    window = deque()

    def read(key):
        src = source_file(root, key)
        return src, src.read_bytes()

    def decode(job):
        src, data = job.result()
        return src, mono(data)

    failures = 0
    with ExitStack() as pools:
        reader = pools.enter_context(ThreadPoolExecutor(1))
        decoder = pools.enter_context(ThreadPoolExecutor(workers))
        for pool in (reader, decoder):
            pools.callback(pool.shutdown, cancel_futures=True)
        while True:
            while len(window) < workers * 2 and (key := next(pending, None)):
                window.append((key, decoder.submit(decode, reader.submit(read, key))))
            if not window:
                return
            check()
            key, job = window.popleft()
            try:
                compute_features(model, root, key, device, *job.result(), check)
            except Exception as error:
                check()
                failures += 1
                done(key, error)
                if failures == 25:
                    raise RuntimeError(
                        f"25 ошибок подряд, анализ остановлен. Последняя: {error}"
                    ) from error
            else:
                failures = 0
                done(key, None)


def cached_model(checkpoint, device):
    stat = os.stat(checkpoint)
    identity = (checkpoint, device, stat.st_ino, stat.st_size, stat.st_mtime_ns)
    if identity not in _inference_cache:
        _inference_cache.clear()
        _inference_cache[identity] = model_from(checkpoint, SHA, device)
    return _inference_cache[identity]


def head_scores(root, run_dir, keys, device):
    """Yield (key, scores) for the tracks analysed before. Never touches the audio."""
    import numpy as np
    import torch

    from ml.head import track_scores
    from ml.pipeline import load_head

    head, _ = load_head(run_dir, SHA)
    folder = feature_dir(root, device)
    with torch.inference_mode():
        for key in keys:
            with np.load(folder / (key + ".npz"), allow_pickle=False) as z:
                yield key, track_scores(head, torch.from_numpy(z["x"])).tolist()


def score(root, checkpoint, device, key, run_dir=None, check=lambda: None):
    import torch

    from ml.head import track_scores
    from ml.pipeline import load_head

    check()
    model = cached_model(checkpoint, device)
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
    ready = analyzed(root, device)
    missing = [r["id"] for r in rows if r["id"] not in ready]
    count = 0

    def done(key, error):
        nonlocal count
        if error:
            raise ValueError(f"«{state['names'][key]}» · {error}") from error
        count += 1
        progress(f"Анализ размеченных треков · {count} из {len(missing)}")

    analyze(model, root, missing, device, done)
    for i, r in enumerate(rows, 1):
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
