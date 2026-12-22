"""Read selected originals in place. Older projects may still have managed audio."""

import hashlib
import io
import json
import math
import os
import re
import struct
import tempfile
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

from .config import ROOT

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
    "M4A": "audio/mp4",
}
MAX_BYTES = 512 * 1024 * 1024


def check_duration(seconds):
    if seconds < MIN_SECONDS:
        raise ValueError("Для распознавания и обучения нужен фрагмент от 0,5 секунды.")


def _read_link(link):
    item = json.loads(link.read_text("utf8"))
    if (
        not isinstance(item, dict)
        or not isinstance(item.get("path"), str)
        or not Path(item["path"]).is_absolute()
        or not isinstance(item.get("stamp"), list)
        or len(item["stamp"]) != 3
        or not all(type(n) is int for n in item["stamp"])
    ):
        raise ValueError("Повреждена ссылка на трек.")
    return item


def _source(root, key):
    if not KEY.fullmatch(key):
        raise ValueError("Недопустимый идентификатор аудио.")
    link = root / "links" / (key + ".json")
    if not link.exists():
        path = root / "audio" / key
        if path.is_file() and not _legacy_matches(path):
            raise ValueError(
                "Повреждена локальная копия. Добавьте исходный файл заново."
            )
        return path, None
    item = _read_link(link)
    path = Path(item["path"])
    if _stamp(path) != item["stamp"]:
        raise ValueError("Исходный файл изменился. Повторите импорт.")
    info = item.get("info")
    if (
        not isinstance(info, dict)
        or not isinstance(info.get("format"), str)
        or info["format"] not in MIMES
        or info.get("mime") != MIMES[info["format"]]
        or not isinstance(info.get("subtype"), str)
        or type(info.get("duration")) not in (float, int)
        or not 0 < info["duration"] <= MAX_SECONDS
        or type(info.get("rate")) is not int
        or not 8000 <= info["rate"] <= 384000
        or type(info.get("channels")) is not int
        or not 1 <= info["channels"] <= 8
    ):
        raise ValueError("Повреждены сведения о треке.")
    return path, info


def path_for(root, key):
    return _source(root, key)[0]


def _stamp(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns, stat.st_ino]


def _write_json(path, data):
    path.parent.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        f.write(json.dumps(data, ensure_ascii=False).encode())
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def _peaks(blocks, width, channels, check=lambda: None):
    maxima = []
    for block in blocks:
        check()
        values = np.abs(block).reshape(-1)
        if not np.isfinite(values).all():
            raise ValueError("Повреждённые отсчёты аудио.")
        maxima.extend(
            np.maximum.reduceat(
                values, np.arange(0, len(values), width * channels)
            ).tolist()
        )
    if not maxima:
        raise ValueError("Аудиоданные отсутствуют.")
    scale = 255 / max(1e-9, max(maxima))
    return [round(x * scale) for x in maxima]


@lru_cache(maxsize=1)
def _ffmpeg():
    folder = ROOT / "libs" / "ffmpeg" / "bin"
    if os.name == "nt" and folder.is_dir():
        # The handle must stay alive while PyAV resolves its shared libraries.
        return os.add_dll_directory(str(folder))
    return None


def _recover(source):
    """Decode what libsndfile cannot. Skip damaged packets, keep the valid frames."""
    _ffmpeg()
    import av

    chunks, rate, channels = [], None, None
    with av.open(
        io.BytesIO(source) if isinstance(source, bytes) else str(source),
        options={"fflags": "+discardcorrupt+genpts"},
    ) as container:
        if not container.streams.audio:
            raise ValueError("В файле нет звуковой дорожки.")
        if (container.duration or 0) / 1_000_000 > MAX_SECONDS:
            raise ValueError("Файл слишком длинный. Импортируйте отдельные треки.")
        stream = container.streams.audio[0]
        stream.codec_context.options = {"err_detect": "ignore_err"}
        resampler = av.AudioResampler(format="flt")
        for packet in container.demux(stream):
            try:
                frames = packet.decode()
            except av.error.InvalidDataError:
                continue
            for frame in frames:
                layout = len(frame.layout.channels)
                if (rate, channels) not in ((None, None), (frame.sample_rate, layout)):
                    raise ValueError("Формат звука меняется внутри файла.")
                rate, channels = frame.sample_rate, layout
                for part in resampler.resample(frame):
                    chunks.append(part.to_ndarray().reshape(-1, channels))
        name, codec = container.format.name, stream.codec_context.name
        if not chunks:
            raise ValueError("Аудиоданные отсутствуют.")
        for part in resampler.resample(None):
            chunks.append(part.to_ndarray().reshape(-1, channels))
    return np.concatenate(chunks).astype("float32", copy=False), rate, name, codec


@lru_cache(maxsize=1)
def _recovered(path, stamp):
    return _recover(path)


def read_samples(source):
    """Return float32 [frames, channels] and the source rate of a path or file bytes."""
    try:
        with sf.SoundFile(
            io.BytesIO(source) if isinstance(source, bytes) else source
        ) as f:
            # A FLAC written by a stream has no length, libsndfile reports a huge one.
            if f.frames / f.samplerate > MAX_SECONDS:
                raise ValueError("Длина записи не указана.")
            data = f.read(dtype="float32", always_2d=True)
            if not len(data) or len(data) != f.frames:
                raise ValueError("Запись обрывается.")
            return data, f.samplerate
    except (sf.LibsndfileError, RuntimeError, ValueError) as error:
        try:
            return _recover(source)[:2]
        except Exception as second:
            raise ValueError(
                f"Не удалось прочитать аудио. {error} / {second}"
            ) from second


def _recovered_properties(path, peaks):
    samples, rate, name, codec = _recovered(str(path), tuple(_stamp(path)))
    kind = {"mov": "M4A", "ogg": "OGG"}.get(name.split(",")[0], name.upper())
    channels = samples.shape[1]
    if kind not in MIMES or not (1 <= channels <= 8 and 8000 <= rate <= 384000):
        raise ValueError("Ожидается аудиозапись WAV, FLAC, AIFF, OGG, MP3 или M4A.")
    if len(samples) / rate > MAX_SECONDS or samples.size > 750_000_000:
        raise ValueError("Файл слишком длинный. Импортируйте отдельные треки.")
    res = {
        "format": kind,
        "subtype": codec.upper(),
        "rate": rate,
        "channels": channels,
        "duration": len(samples) / rate,
        "mime": MIMES[kind],
    }
    if peaks:
        res["peaks"] = _peaks([samples], math.ceil(len(samples) / 720), channels)
    return res


def properties(path, *, peaks=True, check=lambda: None):
    try:
        with sf.SoundFile(path) as f:
            if f.format not in MIMES or not (
                1 <= f.channels <= 8 and 8000 <= f.samplerate <= 384000 and f.frames > 0
            ):
                raise ValueError(
                    "Ожидается аудиозапись WAV, FLAC, AIFF, OGG, MP3 или M4A."
                )
            if f.frames / f.samplerate > MAX_SECONDS:
                # Either too long or a stream without a length. FFmpeg can tell.
                raise RuntimeError("Unknown length")
            if f.frames * f.channels > 750_000_000:
                raise ValueError("Файл слишком длинный. Импортируйте отдельные треки.")
            res = {
                "format": f.format,
                "subtype": f.subtype,
                "rate": f.samplerate,
                "channels": f.channels,
                "duration": f.frames / f.samplerate,
                "mime": MIMES[f.format],
            }
            if not peaks:
                return res
            width = math.ceil(f.frames / 720)
            blocks = f.blocks(blocksize=width * 16, dtype="float32", always_2d=True)
            res["peaks"] = _peaks(blocks, width, f.channels, check)
            return res
    except (sf.LibsndfileError, RuntimeError):
        try:
            return _recovered_properties(path, peaks)
        except Exception as e:
            if type(e) is ValueError:  # PyAV errors are subclasses.
                raise
            raise ValueError(
                "Не удалось прочитать аудио. Проверьте формат и целостность файла."
            ) from e


def cache_info(root, key, *, peaks=False, check=lambda: None):
    path, header = _source(root, key)
    if header and not peaks:
        return header
    if not path.is_file():
        raise FileNotFoundError(key)
    folder = root / "metadata"
    where = folder / (key + ".json")
    if where.exists():
        try:
            cached = json.loads(where.read_text("utf8"))
            duration = cached.get("duration") if isinstance(cached, dict) else None
            if (
                type(duration) in (float, int)
                and 0 < duration <= MAX_SECONDS
                and (not peaks or cached.get("peaks"))
            ):
                return cached
        except (json.JSONDecodeError, UnicodeError):
            pass
    info = properties(path, peaks=peaks, check=check)
    if path_for(root, key) != path:
        raise ValueError("Источник изменился во время чтения.")
    _write_json(where, info)
    return info


def _digest(path, check):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            check()
            digest.update(block)
    return digest.hexdigest()


@lru_cache(maxsize=4096)
def _verified_legacy(path, stamp):
    return _digest(path, lambda: None) == path.name and tuple(_stamp(path)) == stamp


def _legacy_matches(path):
    return _verified_legacy(path, tuple(_stamp(path)))


def remember_digest(root, key, check=lambda: None):
    """Pin an annotated recording while the original is available, not on bulk import."""
    link = root / "links" / (key + ".json")
    if not link.is_file():
        return (root / "audio" / key).is_file()
    try:
        item = _read_link(link)
        if item.get("sha256") or item["stamp"][0] <= 131072:
            return True
        path = Path(item["path"])
        if _stamp(path) != item["stamp"]:
            return False
        digest = _digest(path, check)
        if _stamp(path) == item["stamp"] and _read_link(link) == item:
            _write_json(link, dict(item, sha256=digest))
            return True
    except (OSError, ValueError):
        # An offline disk must not prevent saving annotations.
        pass
    return False


def legacy_sizes(root):
    folder = root / "audio"
    if not folder.is_dir():
        return set()
    with os.scandir(folder) as entries:
        return {
            e.stat().st_size for e in entries if KEY.fullmatch(e.name) and e.is_file()
        }


def _identity(root, path, stamp, legacy, check, staged):
    # Small files and legacy projects use a full SHA. Only read three windows
    # on the common path; a matching sample alone never merges two live files.
    size = stamp[0]
    if size <= 131072:
        full = _digest(path, check)
        return full, full
    sample = hashlib.sha256(b"headlab-link-v1" + size.to_bytes(8, "little"))
    with path.open("rb") as stream:
        for offset in (0, size // 2, size - 16384):
            stream.seek(offset)
            sample.update(stream.read(16384))
    key = sample.hexdigest()
    link = root / "links" / (key + ".json")
    old = staged.get(key)
    if old is None and link.exists():
        old = _read_link(link)
    if old is not None:
        previous = Path(old["path"])
        if stamp == old["stamp"] and previous == path:
            return key, old.get("sha256")
        full = _digest(path, check)
        if old.get("sha256"):
            if full == old["sha256"]:
                return key, full
        elif previous.is_file() and _stamp(previous) == old["stamp"]:
            if _digest(previous, check) == full and _stamp(previous) == old["stamp"]:
                return key, full
        elif stamp == old["stamp"] and not previous.exists():
            # Renamed in place, same file ID and timestamp.
            return key, full
        else:
            raise ValueError(
                "Нет контрольной суммы исходника. Верните оригинал и подготовьте перенос в настройках."
            )
        return full, full
    if size in legacy:
        full = _digest(path, check)
        if (root / "audio" / full).is_file():
            return full, full
    return key, None


def link_file(root, source, *, legacy=None, check=lambda: None, staged=None):
    path = Path(source).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Выберите аудиофайл.")
    stamp = _stamp(path)
    if stamp[0] > MAX_BYTES:
        raise OverflowError("Размер файла превышает 512 МиБ.")
    info = properties(path, peaks=False)
    if legacy is None:
        legacy = legacy_sizes(root)
    pending = {} if staged is None else staged
    key, digest = _identity(root, path, stamp, legacy, check, pending)
    check()
    if _stamp(path) != stamp:
        raise ValueError("Файл изменился при импорте. Попробуйте ещё раз.")
    result = {"id": key, "info": info}
    link = root / "links" / (key + ".json")
    if key in pending:
        if digest:
            pending[key]["sha256"] = digest
        return result
    if link.exists():
        try:
            current = path_for(root, key)
        except (ValueError, OSError):
            current = None
        if current is not None:
            return result
    else:
        managed = root / "audio" / key
        if managed.is_file() and _legacy_matches(managed):
            return result
    item = {"path": str(path), "stamp": stamp, "info": info}
    if digest:
        item["sha256"] = digest
    if staged is None:
        _write_json(link, item)
    else:
        staged[key] = item
    return result


def preview(path, info, byte_range):
    """Decode only the requested PCM region; never create a preview file."""
    channels = min(info["channels"], 2)
    rate = info["rate"]
    stride = channels * 2
    size = round(info["duration"] * rate) * stride
    header = struct.pack(
        "<4sI8sIHHIIHH4sI",
        b"RIFF",
        size + 36,
        b"WAVEfmt ",
        16,
        1,
        channels,
        rate,
        rate * stride,
        stride,
        16,
        b"data",
        size,
    )
    total = len(header) + size
    start, end = 0, total
    if byte_range:
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", byte_range)
        if not match:
            raise ValueError("Некорректный диапазон.")
        start = int(match[1])
        if match[2]:
            end = min(total, int(match[2]) + 1)
        if start >= end:
            raise ValueError("Диапазон вне файла.")

    def chunks():
        if start < len(header):
            yield header[start:end]
        if end <= len(header):
            return
        frame, skip = divmod(max(start - len(header), 0), stride)
        remaining = end - max(start, len(header))
        try:
            inp = sf.SoundFile(path)
        except sf.LibsndfileError:
            samples = _recovered(str(path), tuple(_stamp(path)))[0]
            inp = sf.SoundFile(
                io.BytesIO(samples.tobytes()),
                format="RAW",
                subtype="FLOAT",
                samplerate=rate,
                channels=info["channels"],
            )
        with inp:
            inp.seek(frame)
            while remaining > 0:
                count = min(65536, math.ceil((remaining + skip) / stride))
                samples = inp.read(count, dtype="float32", always_2d=True)
                if not len(samples):
                    break
                pcm = np.clip(samples[:, :channels] * 32768, -32768, 32767)
                data = pcm.astype("<i2").tobytes()[skip : skip + remaining]
                yield data
                remaining -= len(data)
                skip = 0

    return chunks(), start, end, total
