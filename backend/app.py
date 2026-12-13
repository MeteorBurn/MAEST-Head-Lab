"""Single-user, loopback-only application. See ../AGENTS.md."""

import hashlib
import io
import json
import logging
import re
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import UTC
from pathlib import Path
from threading import Lock, Thread
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import audio, workflow
from .audio import KEY
from .config import DB, MODEL, MODEL_SIZE, ROOT, SHA, VERSION
from .dataset import canonical, fingerprint, positive_groups, readiness

app = FastAPI(
    title="MAEST Head Lab",
    version=VERSION,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)
busy = Lock()
status_lock = Lock()
job = {"status": "idle"}
FILES = (
    "custom-head.json",
    "custom-head.safetensors",
    "evaluation.json",
    "baseline.json",
    "history.json",
)
PAIR = FILES[:2]


@app.middleware("http")
async def local_only(request: Request, call_next):
    origin = request.headers.get("origin")
    if (
        origin and origin != "http://" + request.headers.get("host", "")
    ) or request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse(
            {"detail": "Доступ разрешён только из локального приложения."}, 403
        )
    res = await call_next(request)
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; media-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
    )
    res.headers["Cache-Control"] = "no-store"
    return res


@app.get("/")
def index():
    return FileResponse(ROOT / "frontend" / "index.html")


app.mount("/ui", StaticFiles(directory=ROOT / "frontend"), name="ui")


class State(BaseModel):
    model_config = ConfigDict(extra="forbid")
    genres: list[str]
    annotations: dict[str, dict[str, Literal["yes", "no", "unknown"]]]
    groups: dict[str, str] = Field(default_factory=dict)
    names: dict[str, str] = Field(default_factory=dict)
    notes: dict[str, str] = Field(default_factory=dict)
    title: str = Field(default="Мой проект", min_length=1, max_length=70)
    device: Literal["cpu", "cuda"] = "cpu"
    epochs: int = Field(30, ge=1, le=200)


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=10)
    db.execute(
        "CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
    )
    return db


def read_doc(db):
    row = db.execute("SELECT payload FROM state WHERE id=1").fetchone()
    return json.loads(row[0]) if row else {"genres": [], "annotations": {}}


def etag(doc):
    return (
        '"'
        + hashlib.sha256(
            json.dumps(doc, ensure_ascii=False, sort_keys=True).encode()
        ).hexdigest()
        + '"'
    )


def get_state():
    with closing(connect()) as db:
        return read_doc(db)


@app.get("/api/state")
def current(response: Response):
    doc = get_state()
    response.headers["ETag"] = etag(doc)
    return doc


@app.put("/api/state")
def save_state(state: State, request: Request, response: Response):
    names = [canonical(g) for g in state.genres]
    if (
        len(set(names)) != len(names)
        or any(not g or len(g) > 80 for g in names)
        or any(g != g.strip() for g in state.genres)
    ):
        raise HTTPException(
            422, "Каждый жанр должен иметь уникальное непустое название."
        )
    if any(g not in state.genres for a in state.annotations.values() for g in a):
        raise HTTPException(422, "Неизвестный жанр.")
    if any(
        not KEY.fullmatch(k)
        for m in (state.names, state.groups, state.notes)
        for k in m
    ):
        raise HTTPException(422, "Недопустимый идентификатор.")
    if any(not KEY.fullmatch(k) for k in state.annotations):
        raise HTTPException(422, "Трек должен иметь идентификатор SHA-256.")
    if any(
        not set(m).issubset(state.names)
        for m in (state.groups, state.notes, state.annotations)
    ):
        raise HTTPException(422, "У метки нет трека.")
    doc = state.model_dump(exclude_unset=True)
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        old = read_doc(db)
        match = request.headers.get("if-match")
        if (match or old != {"genres": [], "annotations": {}}) and match != etag(old):
            raise HTTPException(
                409,
                "Проект изменён в другой вкладке. Сохраните резервную копию и обновите страницу.",
            )
        db.execute(
            "INSERT OR REPLACE INTO state VALUES (1,?)",
            (json.dumps(doc, ensure_ascii=False),),
        )
    response.headers["ETag"] = etag(doc)
    return {"saved": True}


@app.put("/api/audio")
async def upload(request: Request):
    folder = DB.parent / "audio"
    folder.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    size = 0
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
        temp = Path(f.name)
        try:
            async for chunk in request.stream():
                size += len(chunk)
                if size > audio.MAX_BYTES:
                    raise HTTPException(413, "Размер файла превышает 512 МиБ.")
                h.update(chunk)
                f.write(chunk)
            f.close()
            key = h.hexdigest()
            meta = await run_in_threadpool(audio.install, DB.parent, temp, key)
            return {"id": key, "info": meta}
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        finally:
            f.close()
            temp.unlink(missing_ok=True)


@app.get("/api/audio/{key}/info")
def metadata(key: str):
    try:
        return audio.cache_info(DB.parent, key)
    except (OSError, ValueError) as e:
        raise HTTPException(404, "Аудиофайл недоступен. Повторите импорт.") from e


@app.get("/api/audio/{key}")
def playback(key: str, pcm: bool = False):
    info = metadata(key)
    if pcm:
        return FileResponse(audio.preview(DB.parent, key), media_type="audio/wav")
    return FileResponse(audio.path_for(DB.parent, key), media_type=info["mime"])


def resolve_run(ident):
    if not re.fullmatch(r"[0-9a-f]{32}", ident):
        raise HTTPException(404, "Запуск не найден.")
    path = DB.parent / "runs" / ident
    if not all((path / "head" / name).is_file() for name in PAIR):
        raise HTTPException(404, "Файлы головы недоступны.")
    if not (path / "run.json").is_file() and (
        (path / "pending").exists() or not (path / "head" / "evaluation.json").is_file()
    ):
        raise HTTPException(404, "Запуск не завершён.")
    return path


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def describe(path):
    record = path / "run.json"
    if record.exists():
        return read_json(record)
    # v0.6 runs had no completion marker or epoch history.
    meta = read_json(path / "head" / "custom-head.json")
    return {
        "id": path.name,
        "labels": meta["labels"],
        "thresholds": meta["thresholds"],
        "legacy": True,
    }


def list_runs():
    out = []
    for path in (DB.parent / "runs").glob("*"):
        try:
            info = describe(resolve_run(path.name))
            out.append((path.stat().st_mtime, info))
        except (HTTPException, OSError, ValueError, KeyError):
            continue
    return [info for _, info in sorted(out, reverse=True, key=lambda x: x[0])]


def model_info():
    from importlib.util import find_spec

    deps = all(
        find_spec(name)
        for name in (
            "torch",
            "torchaudio",
            "maest_infer",
            "scipy",
            "sklearn",
            "safetensors",
        )
    )
    return {
        "version": VERSION,
        "min_seconds": audio.MIN_SECONDS,
        "ml": deps,
        "checkpoint": MODEL.is_file() and MODEL.stat().st_size == MODEL_SIZE,
        "expected": SHA,
        "file": str(MODEL),
        "data": str(DB.parent),
    }


@app.get("/api/status")
def status():
    return {"model": model_info(), "runs": list_runs(), "job": get_job()}


@app.get("/api/ready")
def ready():
    state = get_state()
    return dict(readiness(state, DB.parent), source=fingerprint(state))


@app.get("/api/groups")
def group_counts():
    return positive_groups(get_state())


@app.get("/api/runs/{ident}")
def report(ident: str):
    path = resolve_run(ident)
    info = describe(path)
    info["stale"] = not info.get("imported") and info.get("source") != fingerprint(
        get_state()
    )
    for field in ("evaluation", "history", "baseline"):
        f = path / "head" / (field + ".json")
        if f.exists():
            info[field] = read_json(f)
    return info


@app.get("/api/export/{ident}/{name}")
def export(ident: str, name: str):
    head = resolve_run(ident) / "head"
    if name == "head.zip":
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
            for filename in PAIR:
                z.write(head / filename, filename)
        return Response(
            stream.getvalue(),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="maest-{ident[:8]}.zip"'
            },
        )
    if name not in FILES or not (head / name).is_file():
        raise HTTPException(404)
    return FileResponse(head / name, filename=name)


def set_job(**fields):
    with status_lock:
        job.clear()
        job.update(fields)


@app.get("/api/job")
def get_job():
    with status_lock:
        return job.copy()


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device: Literal["cpu", "cuda"] = "cpu"
    checkpoint: str = ""
    sha: str = SHA


class Train(Config):
    epochs: int = Field(30, ge=1, le=200)


class Inference(Config):
    track: str = Field(pattern="^[a-f0-9]{64}$")
    run: str = Field(default="", pattern="^([0-9a-f]{32})?$")


def validate_model(config):
    if config.sha != SHA or (config.checkpoint and Path(config.checkpoint) != MODEL):
        raise HTTPException(422, "Выберите штатные веса MAEST-519 через HEADLAB_MODEL.")
    info = model_info()
    if not info["ml"]:
        raise HTTPException(422, "Не установлены зависимости ML. См. README.md.")
    if not info["checkpoint"]:
        raise HTTPException(
            422,
            "Веса MAEST-519 отсутствуют или имеют неверный размер. Запустите GET-MODEL.cmd.",
        )


@app.post("/api/train", status_code=202)
def train(config: Train, request: Request):
    state = get_state()
    if request.headers.get("if-match", etag(state)) != etag(state):
        raise HTTPException(409, "Данные изменились. Обновите страницу.")
    check = readiness(state, DB.parent)
    if not check["ready"]:
        raise HTTPException(422, check["message"])
    validate_model(config)
    if not busy.acquire(False):
        raise HTTPException(409, "Модель уже занята.")
    root = DB.parent

    def progress(s):
        set_job(status="running", message=s)

    def worker():
        try:
            ident, _ = workflow.run(
                state, root, MODEL, SHA, config.epochs, progress, config.device
            )
            set_job(status="done", run=ident)
        except Exception as e:
            logging.getLogger(__name__).exception("Head job failed")
            set_job(status="error", message=str(e))
        finally:
            busy.release()

    progress("Подготовка")
    try:
        Thread(target=worker, daemon=False).start()
    except RuntimeError:
        busy.release()
        set_job(status="error", message="Поток не запущен.")
        raise
    return get_job()


@app.post("/api/infer")
def inference(config: Inference):
    validate_model(config)
    if config.track not in get_state().get("names", {}):
        raise HTTPException(404, "Выберите импортированный трек.")
    try:
        audio.check_duration(metadata(config.track)["duration"])
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    run_dir = resolve_run(config.run) / "head" if config.run else None
    if not busy.acquire(False):
        raise HTTPException(409, "Модель уже занята.")
    try:
        return workflow.score(DB.parent, MODEL, config.device, config.track, run_dir)
    except Exception as e:
        raise HTTPException(422, str(e)) from e
    finally:
        busy.release()


@app.get("/api/catalog")
def catalog():
    tracks = {}
    for key in get_state().get("names", {}):
        try:
            tracks[key] = {k: v for k, v in metadata(key).items() if k != "peaks"}
        except HTTPException:
            tracks[key] = {"missing": True}
    return tracks


def attach_head(payload):
    """Import only the exact two output files, never arbitrary paths or pickle."""
    from datetime import datetime
    from uuid import uuid4
    from zlib import error as BadCompressedData

    from safetensors import SafetensorError

    from ml.pipeline import load_head

    from .config import ARCH

    base = DB.parent / "runs"
    base.mkdir(parents=True, exist_ok=True)
    ident = uuid4().hex
    try:
        with (
            tempfile.TemporaryDirectory(dir=base) as d,
            zipfile.ZipFile(io.BytesIO(payload)) as archive,
        ):
            if sorted(archive.namelist()) != sorted(PAIR):
                raise ValueError("Ожидаются ровно два файла головы в корне ZIP.")
            folder = Path(d) / "head"
            folder.mkdir()
            for name, limit in zip(PAIR, (256 * 1024, 16 * 1024 * 1024), strict=True):
                entry = archive.getinfo(name)
                if entry.file_size > limit or entry.compress_type not in (
                    zipfile.ZIP_STORED,
                    zipfile.ZIP_DEFLATED,
                ):
                    raise ValueError("Недопустимый размер или метод сжатия.")
                (folder / name).write_bytes(archive.read(entry))
            _, meta = load_head(folder, SHA)
            labels = meta["labels"]
            if any(len(s) > 80 or not canonical(s) for s in labels) or len(
                {canonical(g) for g in labels}
            ) != len(labels):
                raise ValueError("Некорректные названия жанров.")
            info = {
                "id": ident,
                "imported": True,
                "labels": labels,
                "thresholds": meta["thresholds"],
                "created": datetime.now(UTC).isoformat(),
                "architecture": ARCH,
            }
            # Publish only a verified, complete directory.
            (folder / "run.tmp").write_text(
                json.dumps(info, ensure_ascii=False), encoding="utf8"
            )
            dest = base / ident
            dest.mkdir()
            folder.rename(dest / "head")
            (dest / "head" / "run.tmp").rename(dest / "run.json")
            return info
    except (
        zipfile.BadZipFile,
        KeyError,
        ValueError,
        RuntimeError,
        SafetensorError,
        TypeError,
        AttributeError,
        OverflowError,
        BadCompressedData,
        EOFError,
    ) as exc:
        raise HTTPException(
            422,
            "Не удалось подключить голову. Проверьте файлы, версию модели и контрольные суммы.",
        ) from exc


@app.post("/api/heads", status_code=201)
async def attach(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 17 * 1024 * 1024:
            raise HTTPException(413, "ZIP превышает 17 МиБ.")
        data.extend(chunk)
    return await run_in_threadpool(attach_head, data)
