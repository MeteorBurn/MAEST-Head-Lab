"""Indexed project storage. The original document remains the interchange format."""

import json
import re
from random import Random
from uuid import NAMESPACE_URL, uuid4, uuid5

from .audio import KEY, MAX_SECONDS, _write_json
from .dataset import canonical

SCHEMA = (
    "CREATE TABLE project (id INTEGER PRIMARY KEY, revision TEXT, header TEXT, stats TEXT, expanded INTEGER)",
    """CREATE TABLE tracks (
        id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
        grp TEXT, note TEXT, answered INTEGER NOT NULL, annotated INTEGER NOT NULL)""",
    "CREATE INDEX by_status ON tracks(answered, id)",
    """CREATE TABLE votes (
        track INTEGER, genre INTEGER, answer TEXT NOT NULL,
        PRIMARY KEY(track, genre)) WITHOUT ROWID""",
    "CREATE INDEX by_genre ON votes(genre, answer, track)",
    "CREATE VIRTUAL TABLE track_search USING fts5(body, tokenize='trigram case_sensitive 1')",
)


def initialize(db, root):
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='project'").fetchone():
        return
    db.execute("BEGIN IMMEDIATE")
    try:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='project'"
        ).fetchone():
            for sql in SCHEMA:
                db.execute(sql)
            doc = {"genres": [], "annotations": {}}
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='state'").fetchone():
                row = db.execute("SELECT payload FROM state WHERE id=1").fetchone()
                if row:
                    doc = json.loads(row[0])
                # Keep the unmodified snapshot. Never rebuild over a failed migration.
                db.execute("ALTER TABLE state RENAME TO legacy_state")
            replace(db, root, doc)
        db.commit()
    except Exception:
        db.rollback()
        raise


def queue_links(db, links):
    # A crash between the SQLite commit and the JSON rename is recoverable.
    db.execute(
        "CREATE TABLE IF NOT EXISTS link_queue(key TEXT PRIMARY KEY, body TEXT NOT NULL)"
    )
    db.executemany(
        "INSERT OR REPLACE INTO link_queue VALUES (?,?)",
        ((key, json.dumps(item)) for key, item in links.items()),
    )


def publish_links(db, root):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='link_queue'").fetchone():
        return
    if not db.execute("SELECT 1 FROM link_queue LIMIT 1").fetchone():
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        for key, body in db.execute("SELECT key, body FROM link_queue"):
            if not KEY.fullmatch(key):
                raise ValueError("Некорректный идентификатор ссылки.")
            _write_json(root / "links" / (key + ".json"), json.loads(body))
        db.execute("DELETE FROM link_queue")


def project(db):
    revision, header, stats, expanded = db.execute(
        "SELECT revision,header,stats,expanded FROM project WHERE id=1"
    ).fetchone()
    header, stats = json.loads(header), json.loads(stats)
    # Existing databases need the same identifiers across readers before the next write.
    if "genre_ids" not in stats:
        stats["genre_ids"] = [
            uuid5(NAMESPACE_URL, "headlab:" + canonical(g)).hex
            for g in header["genres"]
        ]
    stats.setdefault("dataset_revision", revision)
    return revision, header, stats, expanded


def save(db, header, stats, expanded):
    revision = '"' + uuid4().hex + '"'
    db.execute(
        "INSERT OR REPLACE INTO project VALUES (1,?,?,?,?)",
        (revision, json.dumps(header), json.dumps(stats), expanded),
    )
    return revision


def search_text(name, group, positive):
    stem = re.sub(r"\.[a-zA-Z0-9]{1,6}$", "", name)
    parts = re.split(r"\s+[-–—]\s+", stem)
    title = " ".join([parts[0], " — ".join(parts[1:])]) if len(parts) > 1 else stem
    return " ".join([title, group or "", *positive]).casefold()


def cached_seconds(root, key):
    # A migration must not open or decode original audio.
    for folder in ("links", "metadata"):
        try:
            data = json.loads((root / folder / (key + ".json")).read_text("utf8"))
            seconds = data.get("info", data).get("duration")
            if type(seconds) in (float, int) and 0 < seconds <= MAX_SECONDS:
                return seconds
        except (OSError, ValueError, AttributeError):
            pass
    return 0


def status(answered, size):
    return 1 if not answered else 3 if answered == size else 2


def replace(db, root, doc):
    ids = {}
    if db.execute("SELECT 1 FROM project").fetchone():
        _, old, previous, _ = project(db)
        ids = {
            canonical(g): uid
            for g, uid in zip(old["genres"], previous["genre_ids"], strict=True)
        }
    for table in ("votes", "track_search", "tracks"):
        db.execute("DELETE FROM " + table)
    db.execute("DROP TABLE IF EXISTS scores")  # Track ids are assigned again.
    maps = {"names", "annotations", "groups", "notes"}
    header = {k: {} if k in maps else v for k, v in doc.items()}
    genres = doc["genres"]
    if len({canonical(g) for g in genres}) != len(genres):
        raise ValueError("В старом проекте повторяются жанры.")
    names = doc.get("names", {})
    annotations = doc["annotations"]
    for field in maps:
        if not doc.get(field, {}).keys() <= names.keys():
            raise ValueError("В проекте есть данные без соответствующего трека.")
    expanded = all(
        len(annotations.get(k, {})) == len(genres) and k in annotations for k in names
    )
    stats = {
        "genre_ids": [ids.get(canonical(g)) or uuid4().hex for g in genres],
        "dataset_revision": uuid4().hex,
        "counts": [len(names), 0, 0, 0],
        "genres": [[0, 0] for _ in genres],
        "seconds": 0,
    }
    have_files = (root / "links").is_dir() or (root / "metadata").is_dir()
    for i, (key, name) in enumerate(names.items()):
        if not KEY.fullmatch(key):
            raise ValueError("Некорректный ключ трека в старой базе.")
        group = doc.get("groups", {}).get(key)
        answers = annotations.get(key, {})
        if not answers.keys() <= set(genres) or any(
            v not in ("yes", "no", "unknown") for v in answers.values()
        ):
            raise ValueError("Повреждена разметка трека в старой базе.")
        votes, positive = [], []
        for j, genre in enumerate(genres):
            if genre not in answers:
                continue
            value = answers[genre]
            if value == "yes":
                positive.append(genre)
            if value != "unknown":
                stats["genres"][j][value == "no"] += 1
            if value != "unknown" or not expanded:
                votes.append((i, j, value))
        answered = sum(v != "unknown" for v in answers.values())
        stats["counts"][status(answered, len(genres))] += 1
        if have_files:
            stats["seconds"] += cached_seconds(root, key)
        db.execute(
            "INSERT INTO tracks VALUES (?,?,?,?,?,?,?)",
            (
                i,
                key,
                name,
                group,
                doc.get("notes", {}).get(key),
                answered,
                key in annotations,
            ),
        )
        db.executemany("INSERT INTO votes VALUES (?,?,?)", votes)
        db.execute(
            "INSERT INTO track_search(rowid,body) VALUES (?,?)",
            (i, search_text(name, group, positive)),
        )
    return save(db, header, stats, expanded)


def read_doc(db):
    _, doc, _, expanded = project(db)
    genres = doc["genres"]
    blank = dict.fromkeys(genres, "unknown") if expanded else {}
    for key, name, group, note, annotated in db.execute(
        "SELECT key,name,grp,note,annotated FROM tracks ORDER BY id"
    ):
        doc["names"][key] = name
        if group is not None:
            doc["groups"][key] = group
        if note is not None:
            doc["notes"][key] = note
        if annotated or expanded:
            doc["annotations"][key] = blank.copy()
    for key, genre, answer in db.execute(
        "SELECT t.key,v.genre,v.answer FROM votes v JOIN tracks t ON t.id=v.track"
    ):
        doc["annotations"][key][genres[genre]] = answer
    return doc


def labelled_state(db):
    """Read only the inputs needed to check split coverage before a training request."""
    genres = project(db)[1]["genres"]
    names, annotations = {}, {}
    for key, name, genre, answer in db.execute(
        """SELECT t.key,t.name,v.genre,v.answer
           FROM votes v JOIN tracks t ON t.id=v.track WHERE v.answer!='unknown'"""
    ):
        names[key] = name
        annotations.setdefault(key, {})[genres[genre]] = answer
    return {
        "genres": genres,
        "names": names,
        "annotations": annotations,
    }


def reindex(db, track, genres):
    name, group = db.execute(
        "SELECT name,grp FROM tracks WHERE id=?", (track,)
    ).fetchone()
    positive = [
        genres[i]
        for (i,) in db.execute(
            "SELECT genre FROM votes WHERE track=? AND answer='yes' ORDER BY genre",
            (track,),
        )
    ]
    db.execute(
        "UPDATE track_search SET body=? WHERE rowid=?",
        (search_text(name, group, positive), track),
    )


def change(db, header, stats, additions, edits):
    genres = header["genres"]
    counts = stats["counts"]
    _, previous, _, expanded = project(db)
    old = previous["genres"]
    changed = old != genres
    if len(genres) < len(old):
        raise ValueError("Нельзя удалить жанр частичным сохранением.")
    if len(genres) > len(old):
        counts[2] += counts[3]
        counts[3] = 0
        stats["genres"].extend([0, 0] for _ in range(len(genres) - len(old)))
        stats["genre_ids"].extend(uuid4().hex for _ in range(len(genres) - len(old)))
    for j, label in enumerate(old):
        if label != genres[j]:
            for (track,) in db.execute(
                "SELECT track FROM votes WHERE genre=? AND answer='yes'", (j,)
            ):
                reindex(db, track, genres)
    initial = counts[0]
    for entry in additions:
        i = counts[0]
        inserted = db.execute(
            "INSERT INTO tracks VALUES (?,?,?,?,?,0,1) ON CONFLICT(key) DO NOTHING",
            (i, entry.key, entry.name, entry.group, ""),
        )
        if not inserted.rowcount:
            continue
        db.execute(
            "INSERT INTO track_search(rowid,body) VALUES (?,?)",
            (i, search_text(entry.name, entry.group, [])),
        )
        counts[0] += 1
        counts[1] += 1
        stats["seconds"] += entry.duration
    for key, edit in edits.items():
        row = db.execute(
            "SELECT id,grp,note,answered FROM tracks WHERE key=?", (key,)
        ).fetchone()
        if row is None:
            raise ValueError("Трек отсутствует в проекте.")
        track, group, note, answered = row
        before = answered
        update_search = edit.group is not None and edit.group != group
        for genre, answer in edit.marks.items():
            if not 0 <= genre < len(genres):
                raise ValueError("Неизвестный жанр.")
            prev = db.execute(
                "SELECT answer FROM votes WHERE track=? AND genre=?", (track, genre)
            ).fetchone()
            prev = prev[0] if prev else "unknown"
            if prev == answer:
                continue
            changed = True
            if prev != "unknown":
                stats["genres"][genre][prev == "no"] -= 1
                answered -= 1
            if answer != "unknown":
                stats["genres"][genre][answer == "no"] += 1
                answered += 1
                db.execute(
                    "INSERT OR REPLACE INTO votes VALUES (?,?,?)",
                    (track, genre, answer),
                )
            else:
                db.execute(
                    "DELETE FROM votes WHERE track=? AND genre=?", (track, genre)
                )
            update_search |= "yes" in (prev, answer)
        counts[status(before, len(genres))] -= 1
        counts[status(answered, len(genres))] += 1
        db.execute(
            "UPDATE tracks SET grp=?,note=?,answered=?,annotated=1 WHERE id=?",
            (
                group if edit.group is None else edit.group,
                note if edit.note is None else edit.note,
                answered,
                track,
            ),
        )
        if update_search:
            reindex(db, track, genres)
    header.update(names={}, groups={}, notes={}, annotations={})
    added = counts[0] - initial
    if changed or added or not expanded:
        stats["dataset_revision"] = uuid4().hex
    revision = save(db, header, stats, True)
    return revision, {"added": added, "first": initial if added else None, **stats}


def describe_rows(db, rows, n):
    tracks = {
        i: {
            "id": i,
            "key": k,
            "name": name,
            "group": group,
            "note": note or "",
            "marks": ["unknown"] * n,
        }
        for i, k, name, group, note in rows
    }
    if tracks:
        slots = ",".join("?" for _ in tracks)
        for i, j, value in db.execute(
            "SELECT track,genre,answer FROM votes WHERE track IN (" + slots + ")",
            tuple(tracks),
        ):
            tracks[i]["marks"][j] = value
    return list(tracks.values())


def analysis_queue(db, ready, limit):
    """Labelled tracks first, then a repeatable random sample in catalogue order."""
    rows = [
        row
        for row in db.execute("SELECT key,answered>0 FROM tracks ORDER BY id")
        if row[0] not in ready
    ]
    if limit is not None and limit < len(rows):
        labelled = [row for row in rows if row[1]][:limit]
        rest = [row for row in rows if not row[1]]
        chosen = set(Random(42).sample(rest, limit - len(labelled)))
        rows = labelled + [row for row in rest if row in chosen]
    return [key for key, _ in sorted(rows, key=lambda row: not row[1])]


def genre_slots(labels, genres):
    """Project position of every head label, None when the project has no such genre."""
    # shortcut: matched by name, retrain after renaming a genre to get candidates again.
    known = {canonical(g): i for i, g in enumerate(genres)}
    return [known.get(canonical(label)) for label in labels]


def unscored(db, run, labels, ready):
    """Analysed tracks this head has not scored yet, with the genres still unanswered."""
    db.execute(
        "CREATE TABLE IF NOT EXISTS scores(run TEXT, track INTEGER, genre INTEGER,"
        " score REAL NOT NULL, PRIMARY KEY(run, track, genre)) WITHOUT ROWID"
    )
    slots = genre_slots(labels, project(db)[1]["genres"])
    answered = set(
        db.execute("SELECT track,genre FROM votes WHERE answer!='unknown'").fetchall()
    )
    tasks = {}
    for i, key in db.execute(
        "SELECT id,key FROM tracks t WHERE NOT EXISTS"
        "(SELECT 1 FROM scores WHERE run=? AND track=t.id) ORDER BY id",
        (run,),
    ):
        genres = [
            j for j, g in enumerate(slots) if g is not None and (i, g) not in answered
        ]
        if genres and key in ready:
            tasks[key] = (i, genres)
    return tasks


def candidate_page(db, run, labels, thresholds, genre, order, offset, size):
    revision, header, stats, _ = project(db)
    genres = header["genres"]
    if not 0 <= genre < len(genres):
        raise ValueError("Неизвестный жанр.")
    result = {
        "revision": revision,
        "stats": stats,
        "rows": [],
        "total": 0,
        "offset": 0,
        "threshold": None,
        "matching": 0,
        "checked": [[0, 0], [0, 0]],
    }
    slots = genre_slots(labels, genres)
    if genre not in slots:
        return result
    slot = slots.index(genre)
    limit = result["threshold"] = thresholds[slot]
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='scores'").fetchone():
        return result
    # Only tracks without an answer were scored, so an answer here was given later.
    source = """ FROM scores s JOIN tracks t ON t.id=s.track
        LEFT JOIN votes v ON v.track=t.id AND v.genre=? AND v.answer!='unknown'
        WHERE s.run=? AND s.genre=?"""
    params = (genre, run, slot)
    for answer, above, count in db.execute(
        "SELECT v.answer,s.score>=?,count(*)" + source + " GROUP BY 1,2",
        (limit, *params),
    ):
        if answer:
            result["checked"][above][answer == "no"] = count
        else:
            result["total"] += count
            if above:
                result["matching"] = count
    offset = result["offset"] = min(offset, max(0, result["total"] - 1))
    sort, extra = (
        ("s.score DESC", ()) if order == "best" else ("abs(s.score-?)", (limit,))
    )
    rows = db.execute(
        "SELECT t.id,t.key,t.name,t.grp,t.note,s.score"
        + source
        + " AND v.answer IS NULL ORDER BY "
        + sort
        + ",t.id LIMIT ? OFFSET ?",
        (*params, *extra, size, offset),
    ).fetchall()
    result["rows"] = describe_rows(db, [row[:5] for row in rows], len(genres))
    for track, row in zip(result["rows"], rows, strict=True):
        track["score"] = row[5]
    return result


def track_page(db, *, size, page, kind, query, genre, answer, anchor, move):
    revision, header, stats, _ = project(db)
    genres = header["genres"]
    n = len(genres)
    where, params = [], []
    if kind:
        where.append(
            (
                "",
                "answered=0",
                "answered>0 AND answered<?",
                "answered>0 AND answered=?",
            )[kind]
        )
        if kind > 1:
            params.append(n)
    if genre is not None:
        if not 0 <= genre < n:
            raise ValueError("Неизвестный жанр.")
        if answer == "unknown":
            where.append(
                "NOT EXISTS(SELECT 1 FROM votes WHERE track=t.id AND genre=? AND answer!='unknown')"
            )
            params.append(genre)
        else:
            where.append("t.id IN (SELECT track FROM votes WHERE genre=? AND answer=?)")
            params.extend([genre, answer])
    term = query.strip().casefold()
    source = " FROM tracks t"
    if term:
        source += " JOIN track_search ON track_search.rowid=t.id"
        if len(term) < 3:
            where.append("instr(body,?)")
            params.append(term)
        else:
            where.append("track_search MATCH ?")
            params.append('"' + term.replace('"', '""') + '"')
    sql = source + " WHERE " + (" AND ".join(where) or "1")
    if term and not kind and genre is None:
        count = db.execute(
            "SELECT count(*) FROM track_search WHERE " + where[0], params
        ).fetchone()[0]
    elif term or (kind and genre is not None):
        count = db.execute("SELECT count(*)" + sql, params).fetchone()[0]
    elif genre is not None:
        yes, no = stats["genres"][genre]
        count = {"yes": yes, "no": no, "unknown": stats["counts"][0] - yes - no}[answer]
    else:
        count = stats["counts"][kind]
    target = None
    if count and anchor is not None:
        if not where:
            target = (anchor + move) % count
        elif (
            move
            or db.execute(
                "SELECT 1" + sql + " AND t.id=?", (*params, anchor)
            ).fetchone()
        ):
            # Rank the selected row even if the last edit just removed it from this filter.
            comp = "<=" if move > 0 else "<"
            rank = db.execute(
                "SELECT count(*)" + sql + " AND t.id" + comp + "?", (*params, anchor)
            ).fetchone()[0]
            target = (rank - (move < 0)) % count
        if target is not None:
            page = target // size
    page = min(page, max(0, (count - 1) // size))
    tail = " ORDER BY track_search.rowid LIMIT ?" if term else " ORDER BY t.id LIMIT ?"
    if where:
        rows = db.execute(
            "SELECT id,key,name,grp,note" + sql + tail + " OFFSET ?",
            (*params, size, page * size),
        )
    else:
        rows = db.execute(
            "SELECT id,key,name,grp,note FROM tracks t WHERE id>=?" + tail,
            (page * size, size),
        )
    return {
        "revision": revision,
        "project": header,
        "stats": stats,
        "rows": describe_rows(db, rows, n),
        "total": count,
        "page": page,
        "target": None if target is None else target % size,
    }


def genre_details(db, genre):
    cross = db.execute(
        """SELECT b.genre,count(*) FROM votes a JOIN votes b ON a.track=b.track
        WHERE a.genre=? AND a.answer='yes' AND b.answer='yes' AND b.genre!=a.genre
        GROUP BY b.genre ORDER BY count(*) DESC,b.genre LIMIT 4""",
        (genre,),
    ).fetchall()
    return {"cross": cross}
