"""Single-user, loopback-only application. See ../AGENTS.md."""

import io
import json
import logging
import re
import sqlite3
import tempfile
import time
import zipfile
from contextlib import closing, contextmanager
from datetime import UTC
from pathlib import Path
from threading import Event, Lock, Thread
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import audio, cleanup, workflow
from . import catalog as library
from .audio import KEY
from .config import DB, LANGUAGE, MODEL, MODEL_SIZE, ROOT, SHA, VERSION
from .dataset import canonical, fingerprint, readiness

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
library_job = {"status": "idle"}
analyses = {}
fingerprint_lock = Lock()
cached_fingerprint = None
pending_import = None
active_operations = 0
cleaning = False
FILES = (
    "custom-head.json",
    "custom-head.safetensors",
    "evaluation.json",
    "baseline.json",
    "history.json",
)
PAIR = FILES[:2]


@contextmanager
def analysis(task):
    stopped = Event()
    if task:
        with status_lock:
            if task in analyses:
                raise HTTPException(409, "Повторный идентификатор анализа.")
            analyses[task] = stopped

    def check():
        if stopped.is_set():
            raise HTTPException(409, "Анализ отменён.")

    try:
        yield check
    finally:
        if task:
            with status_lock:
                analyses.pop(task, None)


@app.post("/api/cancel/{task}")
def cancel(task: str):
    global pending_import
    with status_lock:
        stopped = analyses.get(task)
        if stopped:
            stopped.set()
        released = task == "import" and pending_import is not None
        if released:
            pending_import = None
    return {"cancelled": stopped is not None or released}


@app.middleware("http")
async def local_only(request: Request, call_next):
    global active_operations, cleaning
    origin = request.headers.get("origin")
    if (
        origin and origin != "http://" + request.headers.get("host", "")
    ) or request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse(
            {"detail": "Доступ разрешён только из локального приложения."}, 403
        )
    path = request.url.path
    exclusive = path == "/api/cleanup" and request.method == "POST"
    writes = request.method != "GET" or path.endswith("/info")
    with status_lock:
        if exclusive and (
            active_operations
            or busy.locked()
            or (pending_import and pending_import[0] == DB)
        ):
            return JSONResponse(
                {"detail": "Дождитесь завершения текущей операции."}, 423
            )
        if cleaning and writes:
            return JSONResponse({"detail": "Идёт удаление данных."}, 423)
        if exclusive:
            cleaning = True
        if writes:
            active_operations += 1
    try:
        res = await call_next(request)
    finally:
        with status_lock:
            if writes:
                active_operations -= 1
            if exclusive:
                cleaning = False
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; media-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
    )
    res.headers["Cache-Control"] = "no-store"
    return res


@app.get("/")
def index():
    page = ROOT / "frontend" / "index.html"
    with closing(connect()) as db:
        language = library.project(db)[1].get("language", LANGUAGE)
    if language == "ru":
        return FileResponse(page)
    # Scripts read the language from the page before they build any text.
    html = page.read_text("utf8")
    return HTMLResponse(html.replace('<html lang="ru">', f'<html lang="{language}">'))


app.mount("/ui", StaticFiles(directory=ROOT / "frontend"), name="ui")


Answer = Literal["yes", "no", "unknown"]


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    genres: list[str]
    title: str = Field(default="Мой проект", min_length=1, max_length=70)
    device: Literal["cpu", "cuda"] = "cpu"
    epochs: int = Field(30, ge=1, le=200)
    language: Literal["ru", "en"] = LANGUAGE


class State(Settings):
    annotations: dict[str, dict[str, Answer]]
    groups: dict[str, str] = Field(default_factory=dict)
    names: dict[str, str] = Field(default_factory=dict)
    notes: dict[str, str] = Field(default_factory=dict)


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group: str | None = None
    note: str | None = None
    marks: dict[int, Answer] = Field(default_factory=dict)


class Addition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern="^[a-f0-9]{64}$")
    name: str
    group: str
    duration: float = Field(ge=0, le=audio.MAX_SECONDS)


class Changes(Settings):
    batch: str | None = None
    edits: dict[str, Edit] = Field(default_factory=dict)
    additions: list[Addition] = Field(default_factory=list, max_length=512)


def connect(*, recover_links=True):
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, timeout=30)
    try:
        library.initialize(db, DB.parent)
        if recover_links:
            library.publish_links(db, DB.parent)
            cleanup.drain(db, DB.parent, MODEL)
        return db
    except Exception:
        db.close()
        raise


def get_state():
    with closing(connect()) as db:
        db.execute("BEGIN")
        return library.read_doc(db)


@app.get("/api/state")
def current(response: Response, backup: bool = False):
    # Export remains available when SQLite is readable but the links folder is not writable.
    with closing(connect(recover_links=not backup)) as db:
        db.execute("BEGIN")
        revision, _, stats, _ = library.project(db)
        response.headers["ETag"] = revision
        doc = library.read_doc(db)
        if backup:
            return {
                "revision": revision,
                "genre_ids": stats["genre_ids"],
                "document": doc,
            }
        return doc


def validate_genres(state):
    names = [canonical(g) for g in state.genres]
    if (
        len(set(names)) != len(names)
        or any(not g or len(g) > 80 for g in names)
        or any(g != g.strip() for g in state.genres)
    ):
        raise HTTPException(
            422, "Каждый жанр должен иметь уникальное непустое название."
        )


def check_revision(db, request, *, allow_new=False):
    revision, header, stats, _ = library.project(db)
    match = request.headers.get("if-match")
    if allow_new and match is None and header == {"genres": [], "annotations": {}}:
        return
    if match != revision:
        raise HTTPException(
            409,
            "Проект изменён в другой вкладке. Сохраните резервную копию и обновите страницу.",
        )
    return stats


@app.put("/api/state")
def save_state(state: State, request: Request, response: Response):
    validate_genres(state)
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
        check_revision(db, request, allow_new=True)
        response.headers["ETag"] = library.replace(db, DB.parent, doc)
    for key, marks in state.annotations.items():
        if any(v != "unknown" for v in marks.values()):
            audio.remember_digest(DB.parent, key)
    return {"saved": True}


@app.patch("/api/state")
def patch_state(changes: Changes, request: Request, response: Response):
    global pending_import
    validate_genres(changes)
    header = changes.model_dump(exclude={"edits", "additions", "batch"})
    staged = {}
    if changes.batch:
        with status_lock:
            if not pending_import or pending_import[:2] != (DB, changes.batch):
                raise HTTPException(422, "Выбор файлов устарел. Повторите импорт.")
            staged = pending_import[2]
        if not staged.keys() <= {t.key for t in changes.additions}:
            raise HTTPException(422, "Неполная порция треков.")
    for key in changes.edits:
        if not KEY.fullmatch(key):
            raise HTTPException(422, "Недопустимый идентификатор.")
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        stats = check_revision(db, request)
        try:
            revision, result = library.change(
                db, header, stats, changes.additions, changes.edits
            )
            if staged:
                library.queue_links(db, staged)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if staged:
            db.commit()
            with status_lock:
                if pending_import and pending_import[1] == changes.batch:
                    pending_import = None
            library.publish_links(db, DB.parent)
    for key in changes.edits:
        audio.remember_digest(DB.parent, key)
    response.headers["ETag"] = revision
    return result


class Cleanup(BaseModel):
    model_config = ConfigDict(extra="forbid")
    categories: set[
        Literal["tracks", "answers", "genres", "trained", "imported", "cache"]
    ]
    models: str = ""
    confirmation: Literal["", "УДАЛИТЬ"] = ""
    retry: bool = False


@app.get("/api/cleanup")
def cleanup_summary():
    with closing(connect()) as db:
        db.execute("BEGIN")
        summary, _ = cleanup.inventory(db, DB.parent)
        return summary


@app.post("/api/cleanup")
def clean_project(options: Cleanup, request: Request, response: Response):
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        check_revision(db, request)
        categories = options.categories
        if options.retry:
            if categories:
                raise HTTPException(422, "Повторите только незавершённую очистку.")
            db.commit()
            return {"pending": cleanup.drain(db, DB.parent, MODEL, retry=True)}
        full = options.confirmation == "УДАЛИТЬ"
        if not categories and not full:
            raise HTTPException(422, "Выберите данные для удаления.")
        summary, files = cleanup.inventory(
            db, DB.parent, include_links="tracks" in categories
        )
        if (
            full or categories.intersection({"trained", "imported"})
        ) and options.models != summary["models"]:
            raise HTTPException(
                412, "Список моделей изменился. Откройте удаление заново."
            )
        available = {
            key
            for key, n in summary["counts"].items()
            if n and key not in ("legacy", "unfinished", "orphaned")
        }
        if full and not available.issubset(categories):
            raise HTTPException(412, "Состав данных изменился. Проверьте выбор заново.")
        # The toolbar only clears the collection, even in a project without genres.
        if (
            not full
            and categories != {"tracks"}
            and available
            and available.issubset(categories)
        ):
            raise HTTPException(422, "Для полного сброса введите УДАЛИТЬ.")
        revision = cleanup.reset(db, categories, files, full)
        db.commit()
        pending = cleanup.drain(db, DB.parent, MODEL)
        _, header, stats, _ = library.project(db)
    if full or "trained" in categories:
        set_job(status="idle")
    response.headers["ETag"] = revision
    return {
        "revision": revision,
        "project": header,
        "stats": stats,
        "pending": pending,
        "runs": list_runs(),
        "job": get_job(),
    }


@app.post("/api/prepare-transfer")
def prepare_transfer(offset: int = Query(0, ge=0, le=2**53 - 1)):
    with analysis("transfer") as check:
        with closing(connect()) as db:
            rows = db.execute(
                "SELECT key FROM tracks WHERE id>=? ORDER BY id LIMIT 32", (offset,)
            ).fetchall()
        missing = 0
        for (key,) in rows:
            check()
            if not audio.remember_digest(DB.parent, key, check):
                missing += 1
        return {"processed": len(rows), "missing": missing}


def add_info(rows):
    for track in rows:
        try:
            track["info"] = {
                k: v for k, v in metadata(track["key"]).items() if k != "peaks"
            }
        except HTTPException:
            track["info"] = {"missing": True}


@app.get("/api/tracks")
def tracks(
    size: int = Query(25, ge=1, le=200),
    page: int = Query(0, ge=0),
    kind: int = Query(0, ge=0, le=3),
    query: str = Query("", max_length=1024),
    genre: int | None = None,
    answer: Answer = "yes",
    anchor: int | None = Query(None, ge=0, le=2**53 - 1),
    move: int = Query(0, ge=-1, le=1),
):
    with closing(connect()) as db:
        db.execute("BEGIN")
        try:
            result = library.track_page(
                db,
                size=size,
                page=page,
                kind=kind,
                query=query,
                genre=genre,
                answer=answer,
                anchor=anchor,
                move=move,
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    add_info(result["rows"])
    return result


@app.get("/api/candidates")
def candidates(
    run: str,
    genre: int,
    order: Literal["best", "doubt"] = "best",
    offset: int = Query(0, ge=0, le=2**53 - 1),
    size: int = Query(25, ge=1, le=200),
):
    info = describe(resolve_run(run))
    with closing(connect()) as db:
        db.execute("BEGIN")
        try:
            result = library.candidate_page(
                db, run, info["labels"], info["thresholds"], genre, order, offset, size
            )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    add_info(result["rows"])
    return result


@app.get("/api/genres/{genre}")
def genre_details(genre: int):
    with closing(connect()) as db:
        db.execute("BEGIN")
        if not 0 <= genre < len(library.project(db)[1]["genres"]):
            raise HTTPException(404, "Жанр не найден.")
        return library.genre_details(db, genre)


def link_selected(path, **options):
    try:
        return audio.link_file(DB.parent, path, **options)
    except OverflowError as exc:
        raise HTTPException(413, str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            422, "Файл недоступен. Проверьте путь и доступ к диску."
        ) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.put("/api/audio")
def upload(request: Request):
    global pending_import
    # Only the trusted native file picker can set ASGI state. Never accept paths
    # from HTTP headers, JSON, or the editable project document.
    if getattr(request.state, "source", None):
        return link_selected(request.state.source)
    paths = getattr(request.state, "sources", None)
    if not paths:
        raise HTTPException(403, "Добавляйте треки через MAEST Head Lab.exe.")
    results = []
    staged = {}
    with analysis("import") as check:
        legacy = audio.legacy_sizes(DB.parent)
        for path in paths:
            check()
            try:
                result = link_selected(path, legacy=legacy, check=check, staged=staged)
            except HTTPException as exc:
                if exc.status_code == 409:
                    raise
                result = {"error": exc.detail}
            results.append(dict(result, name=Path(path).name))
        check()
        if staged:
            # Existing tracks can be relinked immediately. New links wait for PATCH.
            with closing(connect()) as db, db:
                slots = ",".join("?" for _ in staged)
                existing = db.execute(
                    "SELECT key FROM tracks WHERE key IN (" + slots + ")", tuple(staged)
                ).fetchall()
                if existing:
                    library.queue_links(
                        db, {key: staged.pop(key) for (key,) in existing}
                    )
                    db.commit()
                    library.publish_links(db, DB.parent)
        if staged:
            token = uuid4().hex
            with status_lock:
                check()
                pending_import = (DB, token, staged)
            results[0]["batch"] = token
    return results


def metadata(key, *, peaks=False, check=lambda: None):
    try:
        return audio.cache_info(DB.parent, key, peaks=peaks, check=check)
    except (OSError, ValueError) as e:
        raise HTTPException(
            404, "Аудиофайл недоступен или изменился. Повторите импорт."
        ) from e


@app.get("/api/audio/{key}/info")
def peaks(key: str, task: str = ""):
    with analysis(task) as check:
        return metadata(key, peaks=True, check=check)


@app.get("/api/audio/{key}")
def playback(key: str, request: Request, pcm: bool = False):
    info = metadata(key)
    path = audio.path_for(DB.parent, key)
    if not pcm:
        return FileResponse(path, media_type=info["mime"])
    requested = request.headers.get("range")
    try:
        chunks, start, end, total = audio.preview(path, info, requested)
    except ValueError as exc:
        raise HTTPException(416, str(exc)) from exc
    headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start)}
    if requested:
        headers["Content-Range"] = f"bytes {start}-{end - 1}/{total}"
    return StreamingResponse(
        chunks,
        status_code=206 if requested else 200,
        media_type="audio/wav",
        headers=headers,
    )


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
    return {
        "model": model_info(),
        "runs": list_runs(),
        "job": get_job(),
        "library": get_library_job(),
    }


@app.get("/api/ready")
def ready(summary: bool = False):
    if summary:
        with closing(connect()) as db:
            db.execute("BEGIN")
            marked = library.labelled_state(db)
        return readiness(marked, DB.parent)
    state = get_state()
    return dict(readiness(state, DB.parent), source=fingerprint(state))


def project_fingerprint():
    global cached_fingerprint
    with fingerprint_lock, closing(connect()) as db:
        db.execute("BEGIN")
        identity = (DB, library.project(db)[2]["dataset_revision"])
        if cached_fingerprint is None or cached_fingerprint[0] != identity:
            cached_fingerprint = (identity, fingerprint(library.read_doc(db)))
        return cached_fingerprint[1]


@app.get("/api/runs/{ident}")
def report(ident: str):
    path = resolve_run(ident)
    info = describe(path)
    info["stale"] = (
        not info.get("imported") and info.get("source") != project_fingerprint()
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


def set_library_job(**fields):
    with status_lock:
        library_job.clear()
        library_job.update(fields)


def get_library_job():
    with status_lock:
        return library_job.copy()


@app.get("/api/analysis")
def analysis_state(device: Literal["cpu", "cuda"] = "cpu"):
    state = get_library_job()
    if state["status"] == "running":
        return state
    ready = workflow.analyzed(DB.parent, device)
    with closing(connect()) as db:
        rows = db.execute("SELECT key FROM tracks").fetchall()
    return dict(state, tracks=len(rows), analyzed=sum(key in ready for (key,) in rows))


def rank(ident, device, check, progress):
    """Score analysed tracks without an answer. Repeats only add new tracks."""
    path = resolve_run(ident)
    labels = describe(path)["labels"]
    ready = workflow.analyzed(DB.parent, device)
    with closing(connect()) as db:
        with db:
            tasks = library.unscored(db, ident, labels, ready)
        batch = []

        def save():
            with db:
                db.executemany("INSERT OR IGNORE INTO scores VALUES(?,?,?,?)", batch)
            batch.clear()

        scored = workflow.head_scores(DB.parent, path / "head", tasks, device)
        for count, (key, scores) in enumerate(scored, 1):
            check()
            track, genres = tasks[key]
            batch.extend((ident, track, j, scores[j]) for j in genres)
            if count % 500 == 0:
                save()
                progress(f"Ищу кандидатов · {count} из {len(tasks)}")
        save()
    return len(tasks)


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device: Literal["cpu", "cuda"] = "cpu"
    checkpoint: str = ""
    sha: str = SHA


class Train(Config):
    epochs: int = Field(30, ge=1, le=200)


class Analysis(Config):
    limit: int | None = Field(None, ge=0)
    run: str = Field(default="", pattern="^([0-9a-f]{32})?$")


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
    with closing(connect()) as db:
        db.execute("BEGIN")
        if "if-match" in request.headers:
            check_revision(db, request)
        state = library.read_doc(db)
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
            try:
                rank(ident, config.device, lambda: None, progress)
            except Exception:
                # The head is published already. Candidates can be refreshed separately.
                logging.getLogger(__name__).exception("Candidate scoring failed")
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


@app.post("/api/analysis", status_code=202)
def analyze_library(config: Analysis):
    """Analyse tracks in the background, then refresh the candidates of `run`."""
    validate_model(config)
    if config.run:
        resolve_run(config.run)
    if not busy.acquire(False):
        raise HTTPException(409, "Модель уже занята.")
    scope = analysis("library")
    try:
        check = scope.__enter__()
        ready = workflow.analyzed(DB.parent, config.device)
        with closing(connect()) as db:
            keys = library.analysis_queue(db, ready, config.limit)
            names = dict(db.execute("SELECT key,name FROM tracks"))
    except BaseException:
        scope.__exit__(None, None, None)
        busy.release()
        raise
    base = len(ready & names.keys())
    state = {
        "status": "running",
        "message": "Загружаю MAEST" if keys else "Ищу кандидатов",
        "done": 0,
        "total": len(keys),
        "tracks": len(names),
        "analyzed": base,
        "failed": 0,
        "errors": [],
    }
    set_library_job(**state)

    def worker():
        started = time.monotonic()

        def done(key, error):
            state["done"] += 1
            if error:
                state["failed"] += 1
                if len(state["errors"]) < 50:
                    state["errors"].append(f"{names[key]} · {error}")
            else:
                state["analyzed"] += 1
            pace = (time.monotonic() - started) / state["done"]
            left = round(pace * (state["total"] - state["done"]) / 60)
            pace = f"{pace:.1f}".replace(".", ",")
            if left >= 60:
                text = (
                    f"{pace} с на трек · осталось около {left // 60} ч {left % 60} мин"
                )
            elif left:
                text = f"{pace} с на трек · осталось около {left} мин"
            else:
                text = f"{pace} с на трек"
            set_library_job(**dict(state, errors=list(state["errors"]), message=text))

        try:
            if keys:
                model = workflow.cached_model(MODEL, config.device)
                check()
                started = time.monotonic()
                workflow.analyze(model, DB.parent, keys, config.device, done, check)
            if config.run:
                rank(
                    config.run,
                    config.device,
                    check,
                    lambda text: set_library_job(**dict(state, message=text)),
                )
            state["status"] = "done"
        except HTTPException:
            state["status"] = "cancelled"
        except Exception as error:
            logging.getLogger(__name__).exception("Library analysis failed")
            state.update(status="error", message=str(error))
        finally:
            scope.__exit__(None, None, None)
            set_library_job(**state)
            busy.release()

    try:
        # A daemon lets the window close at once. Every finished track is on disk.
        Thread(target=worker, daemon=True).start()
    except RuntimeError:
        scope.__exit__(None, None, None)
        set_library_job(status="idle")
        busy.release()
        raise
    return get_library_job()


@app.post("/api/infer")
def inference(config: Inference, task: str = ""):
    with analysis(task) as check:
        validate_model(config)
        with closing(connect()) as db:
            if not db.execute(
                "SELECT 1 FROM tracks WHERE key=?", (config.track,)
            ).fetchone():
                raise HTTPException(404, "Выберите импортированный трек.")
        try:
            audio.check_duration(metadata(config.track)["duration"])
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        run_dir = resolve_run(config.run) / "head" if config.run else None
        check()
        if not busy.acquire(False):
            raise HTTPException(409, "Модель уже занята.")
        try:
            result = workflow.score(
                DB.parent, MODEL, config.device, config.track, run_dir, check
            )
            check()
            return result
        except HTTPException:
            raise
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
