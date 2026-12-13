"""Local, content-addressed recordings. Measure peaks from actual samples."""

import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

KEY = re.compile("[a-f0-9]{64}")
MIN_SECONDS = 0.5
MAX_SECONDS = 7200
MIMES = {
    "WAV": "audio/wav",
    "WAVEX": "audio/wav",
    "RF64": "audio/wav",
    "FLAC": "audio/flac",
    "MP3": "audio/mpeg",
    "MPEG": "audio/mpeg",
    "OGG": "audio/ogg",
    "AIFF": "audio/aiff",
}
MAX_BYTES = 512 * 1024 * 1024


def check_duration(seconds):
    if seconds < MIN_SECONDS:
        raise ValueError("Для распознавания и обучения нужен фрагмент от 0,5 секунды.")


def path_for(root, key):
    if not KEY.fullmatch(key):
        raise ValueError("Недопустимый идентификатор аудио.")
    return root / "audio" / key


def properties(path):
    try:
        with sf.SoundFile(path) as f:
            if f.format not in MIMES or not (
                1 <= f.channels <= 8 and 8000 <= f.samplerate <= 384000 and f.frames > 0
            ):
                raise ValueError("Ожидается аудиозапись WAV, FLAC, AIFF, OGG или MP3.")
            if (
                f.frames / f.samplerate > MAX_SECONDS
                or f.frames * f.channels > 750_000_000
            ):
                raise ValueError("Файл слишком длинный. Импортируйте отдельные треки.")
            res = {
                "format": f.format,
                "subtype": f.subtype,
                "rate": f.samplerate,
                "channels": f.channels,
                "duration": f.frames / f.samplerate,
                "mime": MIMES[f.format],
            }
            width = math.ceil(f.frames / 720)
            peaks = []
            for block in f.blocks(
                blocksize=width * 16, dtype="float32", always_2d=True
            ):
                values = np.abs(block).max(axis=1)
                if not np.isfinite(values).all():
                    raise ValueError("Повреждённые отсчёты аудио.")
                peaks.extend(
                    np.maximum.reduceat(
                        values, np.arange(0, len(values), width)
                    ).tolist()
                )
            if not peaks:
                raise ValueError("Аудиоданные отсутствуют.")
            scale = 255 / max(1e-9, max(peaks))
            res["peaks"] = [round(x * scale) for x in peaks]
            return res
    except (sf.LibsndfileError, RuntimeError) as e:
        raise ValueError(
            "Не удалось прочитать аудио. Проверьте формат и целостность файла."
        ) from e


def cache_info(root, key, info=None):
    path = path_for(root, key)
    if not path.is_file():
        raise FileNotFoundError(key)
    folder = root / "metadata"
    where = folder / (key + ".json")
    if info is None and where.exists():
        try:
            cached = json.loads(where.read_text("utf8"))
            duration = cached.get("duration") if isinstance(cached, dict) else None
            if type(duration) in (float, int) and 0 < duration <= MAX_SECONDS:
                return cached
        except (json.JSONDecodeError, UnicodeError):
            pass
    info = info or properties(path)
    folder.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        f.write(json.dumps(info).encode())
    os.replace(f.name, where)
    return info


def install(root, temp, key):
    path = path_for(root, key)
    info = properties(temp)
    if path.exists():
        with path.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != key:
                raise ValueError(
                    "Контрольная сумма локальной копии не совпала. Проверьте папку audio."
                )
    else:
        os.replace(temp, path)
    return cache_info(root, key, info)


def preview(root, key):
    """PCM fallback for browsers lacking AIFF, high bit depth or FLAC support."""
    source = path_for(root, key)
    folder = root / "preview"
    folder.mkdir(exist_ok=True)
    target = folder / (key + ".wav")
    if target.is_file():
        return target
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".wav", delete=False) as f:
        tmp = Path(f.name)
    try:
        with (
            sf.SoundFile(source) as inp,
            sf.SoundFile(
                tmp, "w", inp.samplerate, min(2, inp.channels), subtype="PCM_16"
            ) as out,
        ):
            for block in inp.blocks(blocksize=65536, dtype="float32", always_2d=True):
                out.write(block[:, :2])
        os.replace(tmp, target)
        return target
    finally:
        tmp.unlink(missing_ok=True)
