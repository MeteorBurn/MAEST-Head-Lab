"""Selective reset of the active project and its explicitly owned artifacts."""

import hashlib
import json
import re
from uuid import uuid4

from . import catalog

# Also validate persisted work on recovery. Never follow a link into a user folder.
ARTIFACT = re.compile(
    r"(?:links|metadata)/[0-9a-f]{64}\.json"
    r"|features/post-ln-v[12]-[0-9a-f]{16}-(?:cpu|cuda)/[0-9a-f]{64}\.(?:npz|tmp)"
    r"|runs/[0-9a-f]{32}/(?:pending|run\.(?:json|tmp)|dataset\.json|[0-9]+\.npy"
    r"|head/(?:custom-head\.(?:json|safetensors)|(?:evaluation|baseline|history)\.json|run\.tmp))"
)


def entries(folder):
    if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
        return []
    return folder.iterdir()


def stamp(info):
    return f"{info.st_ino}:{info.st_mtime_ns}:{info.st_size}"


def inventory(db, root, *, include_links=False):
    revision, header, stats, _ = catalog.project(db)
    counts = {
        "tracks": stats["counts"][0],
        "answers": sum(sum(pair) for pair in stats["genres"]),
        "genres": len(header["genres"]),
        "trained": 0,
        "imported": 0,
        "cache": 0,
    }
    files = {}
    models = []

    def collect(folder, category):
        found = False
        for path in entries(folder):
            name = path.relative_to(root).as_posix()
            if ARTIFACT.fullmatch(name) and not path.is_symlink() and path.is_file():
                try:
                    info = path.stat()
                except FileNotFoundError:
                    continue
                files[name] = (category, stamp(info))
                if category == "cache":
                    counts["cache"] += info.st_size
                found = True
        return found

    collect(root / "metadata", "cache")
    for folder in entries(root / "features"):
        if re.fullmatch(r"post-ln-v[12]-[0-9a-f]{16}-(cpu|cuda)", folder.name):
            collect(folder, "cache")
    for folder in entries(root / "runs"):
        if not re.fullmatch(r"[0-9a-f]{32}", folder.name):
            continue
        if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
            continue
        record = folder / "run.json"
        if record.is_symlink():
            continue
        category = "trained"
        if record.is_file():
            try:
                info = json.loads(record.read_text("utf8"))
                if info.get("imported") is True:
                    category = "imported"
            except (OSError, ValueError, AttributeError):
                category = "unfinished"
        elif (folder / "pending").exists() or not (
            folder / "head" / "evaluation.json"
        ).is_file():
            category = "unfinished"
        found = collect(folder, category)
        if collect(folder / "head", category) or found:
            counts[category] = counts.get(category, 0) + 1
            models.append((folder.name, category))
    # A model may be attached without changing the catalogue revision.
    token = hashlib.sha256(json.dumps(sorted(models)).encode()).hexdigest()
    if (
        db.execute("SELECT 1 FROM sqlite_master WHERE name='legacy_state'").fetchone()
        and db.execute("SELECT 1 FROM legacy_state LIMIT 1").fetchone()
    ):
        counts["legacy"] = 1
    if include_links and counts["tracks"]:
        collect(root / "links", "tracks")
    elif not counts["tracks"] and collect(root / "links", "orphaned"):
        counts["orphaned"] = sum(c == "orphaned" for c, _ in files.values())
    pending = 0
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='cleanup_queue'").fetchone():
        pending = db.execute("SELECT count(*) FROM cleanup_queue").fetchone()[0]
    return {
        "revision": revision,
        "counts": counts,
        "models": token,
        "pending": pending,
    }, files


def reset(db, categories, files, full):
    _, header, stats, expanded = catalog.project(db)
    if "tracks" in categories:
        categories.update(("answers", "cache"))
        db.execute("DELETE FROM tracks")
        db.execute("DELETE FROM track_search")
        stats["seconds"] = 0
        stats["counts"][0] = 0
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='link_queue'").fetchone():
            db.execute("DELETE FROM link_queue")
    if "genres" in categories:
        categories.add("answers")
        header["genres"] = []
        stats["genre_ids"] = []
    if "answers" in categories:
        db.execute("DELETE FROM votes")
        # Only positive genre names contribute to full-text search.
        for row, name, group in db.execute(
            "SELECT id,name,grp FROM tracks WHERE answered>0"
        ):
            db.execute(
                "UPDATE track_search SET body=? WHERE rowid=?",
                (catalog.search_text(name, group, []), row),
            )
        db.execute("UPDATE tracks SET answered=0,annotated=1")
        n = stats["counts"][0]
        stats.update(counts=[n, n, 0, 0], genres=[[0, 0] for _ in header["genres"]])
        stats["dataset_revision"] = uuid4().hex
    if full:
        db.execute("DROP TABLE IF EXISTS legacy_state")
    # Scores are rebuilt from cached features. Track and run ids must never outlive them.
    if full or categories & {"tracks", "trained", "imported"}:
        db.execute("DROP TABLE IF EXISTS scores")
    db.execute(
        "CREATE TABLE IF NOT EXISTS cleanup_queue("
        "name TEXT PRIMARY KEY, stamp TEXT NOT NULL, retry INTEGER NOT NULL)"
    )
    db.executemany(
        "INSERT OR REPLACE INTO cleanup_queue VALUES(?,?,0)",
        (
            (name, identity)
            for name, (kind, identity) in files.items()
            if kind in categories or full
        ),
    )
    return catalog.save(db, header, stats, expanded or "answers" in categories)


def drain(db, root, model, *, retry=False):
    if not db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='cleanup_queue'"
    ).fetchone():
        return 0
    sql = "SELECT name,stamp FROM cleanup_queue" + ("" if retry else " WHERE retry=0")
    if not db.execute(sql + " LIMIT 1").fetchone():
        return db.execute("SELECT count(*) FROM cleanup_queue").fetchone()[0]
    with db:
        db.execute("BEGIN IMMEDIATE")
        folders = set()
        failed = []
        for name, identity in db.execute(sql):
            if not ARTIFACT.fullmatch(name):
                continue
            path = root / name
            try:
                if path == model or path.resolve() != path or path.is_symlink():
                    continue
                if stamp(path.stat()) != identity:
                    continue
                if (
                    name.startswith("links/")
                    and db.execute(
                        "SELECT 1 FROM tracks WHERE key=?", (path.stem,)
                    ).fetchone()
                ):
                    continue
                path.unlink()
                if name.startswith("runs/"):
                    folders.add(
                        path.parents[1] if path.parent.name == "head" else path.parent
                    )
            except FileNotFoundError:
                pass
            except OSError:
                failed.append((name, identity))
        for folder in folders:
            for target in (folder / "head", folder):
                try:
                    if not target.is_symlink() and not target.is_junction():
                        target.rmdir()  # Only remove empty, recognized run directories.
                except OSError:
                    pass
        db.execute("DELETE FROM cleanup_queue" + ("" if retry else " WHERE retry=0"))
        db.executemany("INSERT INTO cleanup_queue VALUES(?,?,1)", failed)
        return db.execute("SELECT count(*) FROM cleanup_queue").fetchone()[0]
