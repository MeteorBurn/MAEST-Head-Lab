"""HTTP and persistence tests. Real decoders, temporary data, no training."""

import hashlib
import io
import json
import time
import zipfile

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient

from backend import app as module
from backend import audio
from backend.dataset import readiness, split_rows


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "DB", tmp_path / "test.sqlite")
    monkeypatch.setattr(module, "MODEL", tmp_path / "missing.ckpt")
    module.set_job(status="idle")
    with TestClient(module.app) as client:
        yield client


def clip(i=0, fmt="WAV"):
    out = io.BytesIO()
    x = np.zeros((22050, 2), dtype=np.float32)
    x[1000 + i : 1100 + i, 0] = 0.2
    sf.write(out, x, 44100, format=fmt)
    return out.getvalue()


def select_audio(api, sample):
    source = module.DB.parent / ("input-" + hashlib.sha256(sample).hexdigest())
    source.write_bytes(sample)
    api.app_state["source"] = str(source)
    try:
        return api.put("/api/audio")
    finally:
        api.app_state.pop("source")


def dataset(api):
    doc = {"genres": ["A", "B"], "names": {}, "groups": {}, "annotations": {}}
    for i in range(6):
        key = select_audio(api, clip(i)).json()["id"]
        doc["names"][key] = f"{i}.wav"
        doc["groups"][key] = f"Group {i}"
        doc["annotations"][key] = {
            "A": "yes" if i % 2 else "no",
            "B": "no" if i % 2 else "yes",
        }
    return doc


def clean(api, *categories, summary=None, **options):
    summary = summary or api.get("/api/cleanup").json()
    return api.post(
        "/api/cleanup",
        headers={"If-Match": summary["revision"]},
        json={"categories": categories, "models": summary["models"], **options},
    )


def test_selective_cleanup_keeps_originals_settings_and_search(api, tmp_path):
    doc = dataset(api)
    key = next(iter(doc["names"]))
    doc.update(title="Set", epochs=17, notes={key: "note"})
    doc["genres"][1] = "Dub"
    for marks in doc["annotations"].values():
        marks["Dub"] = marks.pop("B")
    assert api.put("/api/state", json=doc).is_success
    assert api.get("/api/tracks?query=dub").json()["total"] == 3
    api.get(f"/api/audio/{key}/info")
    cache = tmp_path / "features" / ("post-ln-v1-" + module.SHA[:16] + "-cpu")
    cache.mkdir(parents=True)
    feature = cache / f"{key}.npz"
    feature.write_bytes(b"fixture")
    keep = cache / "my-file.npz"
    keep.write_bytes(b"keep")
    summary = api.get("/api/cleanup").json()
    assert summary["counts"]["answers"] == 12 and summary["counts"]["cache"] > 7
    assert clean(api, "cache").is_success
    assert not feature.exists() and not list((tmp_path / "metadata").iterdir())
    assert keep.read_bytes() == b"keep" and api.get("/api/state").json() == doc
    assert clean(api, "tracks", summary=summary).status_code == 409
    assert clean(api, "answers").is_success
    assert api.get("/api/tracks?query=dub").json()["total"] == 0
    doc["annotations"] = {k: {"A": "unknown", "Dub": "unknown"} for k in doc["names"]}
    assert api.get("/api/state").json() == doc
    assert api.get("/api/tracks").json()["stats"]["counts"] == [6, 6, 0, 0]
    assert clean(api, "genres").is_success
    doc.update(genres=[], annotations={k: {} for k in doc["names"]})
    assert api.get("/api/state").json() == doc
    assert clean(api, "tracks").is_success
    doc.update(names={}, groups={}, notes={}, annotations={})
    assert api.get("/api/state").json() == doc
    assert not list((tmp_path / "links").iterdir())
    assert len(list(tmp_path.glob("input-*"))) == 6


def test_cleanup_models_full_reset_and_protected_files(api, tmp_path):
    import sqlite3

    def fixture_run(letter, imported):
        folder = tmp_path / "runs" / (letter * 32)
        (folder / "head").mkdir(parents=True)
        for name in module.PAIR:
            (folder / "head" / name).write_bytes(b"test")
        (folder / "run.json").write_text(
            json.dumps({"id": folder.name, "imported": imported})
        )
        return folder

    trained = fixture_run("a", False)
    (trained / "1.npy").touch()
    (trained / "head" / "history.json").touch()
    stale = api.get("/api/cleanup").json()
    imported = fixture_run("b", True)
    assert clean(api, "trained", summary=stale).status_code == 412
    assert clean(api, "trained").is_success
    assert imported.exists() and not trained.exists()
    pending = tmp_path / "runs" / ("c" * 32)
    pending.mkdir()
    (pending / "pending").touch()
    (pending / "dataset.json").touch()
    protected = [
        tmp_path / "export.zip",
        module.MODEL,
        pending / "user.wav",
        tmp_path / "audio" / ("d" * 64),
    ]
    for path in protected:
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"keep")
    with sqlite3.connect(module.DB) as db:
        db.execute("CREATE TABLE legacy_state (payload TEXT)")
        db.execute("INSERT INTO legacy_state VALUES ('old')")
    assert clean(api, "models").status_code == 422
    assert clean(api, "imported", path="outside").status_code == 422
    assert clean(api, "imported").status_code == 422
    assert clean(api, "imported", confirmation="нет").status_code == 422
    assert imported.exists()
    with module.busy:
        assert clean(api, "imported").status_code == 423
    assert clean(api, "imported", confirmation="УДАЛИТЬ").is_success
    assert not imported.exists() and list(pending.iterdir()) == [pending / "user.wav"]
    assert all(path.read_bytes() == b"keep" for path in protected)
    assert "legacy" not in api.get("/api/cleanup").json()["counts"]


def test_cleanup_recovery_and_retry_after_reimport(api, tmp_path, monkeypatch):
    doc = dataset(api)
    assert api.put("/api/state", json=doc).is_success
    link = tmp_path / "links" / (next(iter(doc["names"])) + ".json")
    second = tmp_path / "links" / (list(doc["names"])[1] + ".json")
    original = type(link).unlink

    def locked(path, **kwargs):
        if path in (link, second):
            raise PermissionError("locked")
        return original(path, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(type(link), "unlink", locked)
        assert clean(api, "tracks").json()["pending"] == 2
    assert link.exists() and second.exists()
    assert select_audio(api, clip()).is_success
    key = link.stem
    header = {"If-Match": api.get("/api/state").headers["etag"]}
    assert api.put(
        "/api/state",
        headers=header,
        json={"genres": [], "names": {key: "again"}, "annotations": {}},
    ).is_success
    assert clean(api, retry=True).json()["pending"] == 0
    assert link.exists() and not second.exists()
    # Simulate exit between committing the project transaction and unlinking.
    with monkeypatch.context() as patch:
        patch.setattr(module.cleanup, "drain", lambda *args: 0)
        assert clean(api, "tracks").is_success
        assert link.exists()
    assert api.get("/api/state").json()["names"] == {}
    assert not link.exists()


def test_migrate_project_atomically(api):
    import sqlite3

    key = "a" * 64
    doc = {
        "genres": ["Dub", "Breaks"],
        "names": {key: "Лето.wav"},
        "groups": {key: "Группа"},
        "notes": {key: "note"},
        "annotations": {key: {"Dub": "yes"}},
    }
    db = sqlite3.connect(module.DB)
    try:
        db.execute("CREATE TABLE state(id INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
        db.execute("INSERT INTO state VALUES(1,?)", (json.dumps(doc),))
        db.commit()
        assert api.get("/api/state").json() == doc
        assert api.get("/api/state").json() == doc
        data = api.get("/api/tracks").json()
        assert data["stats"]["counts"] == [1, 0, 1, 0]
        assert data["rows"][0]["marks"] == ["yes", "unknown"]
        assert data["rows"][0]["info"]["missing"]
        assert (
            json.loads(db.execute("SELECT payload FROM legacy_state").fetchone()[0])
            == doc
        )
    finally:
        db.close()


def test_failed_migration_preserves_original_database(tmp_path, monkeypatch):
    import sqlite3

    monkeypatch.setattr(module, "DB", tmp_path / "old.sqlite")
    db = sqlite3.connect(module.DB)
    try:
        db.execute("CREATE TABLE state(id INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
        db.execute(
            "INSERT INTO state VALUES(1,?)",
            ('{"genres":[],"annotations":{"lost":{}}}',),
        )
        db.commit()
        with pytest.raises(ValueError):
            module.connect()
        assert "lost" in db.execute("SELECT payload FROM state").fetchone()[0]
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='project'"
        ).fetchone()
    finally:
        db.close()


def test_indexed_catalog_and_partial_save(api, monkeypatch):
    def patch(rev, **changes):
        payload = {"genres": ["Minimal", "Даб"], **changes}
        return api.patch("/api/state", json=payload, headers={"If-Match": rev})

    def page(**params):
        result = api.get("/api/tracks", params={"size": 2, **params})
        assert result.status_code == 200, result.text
        return result.json()

    records = [
        {
            "key": f"{i:064x}",
            "name": f"Проект {i} - Summer {i}.wav",
            "group": f"Группа {i}",
            "duration": 5,
        }
        for i in range(6)
    ]
    initial = page()["revision"]
    result = patch(initial, additions=records + [records[0]])
    assert result.status_code == 200, result.text
    assert result.json()["added"] == 6 and result.json()["first"] == 0
    assert result.json()["seconds"] == 30
    assert (
        patch(initial, edits={records[0]["key"]: {"note": "conflict"}}).status_code
        == 409
    )
    rev = result.headers["etag"]
    assert [t["id"] for t in page(page=2)["rows"]] == [4, 5]
    assert page(anchor=5, move=1)["target"] == 0
    assert page(anchor=0, move=-1)["page"] == 2
    assert page(query="РОЕКТ 4")["rows"][0]["id"] == 4
    assert page(query="УП")["total"] == 6
    assert page(query='%"*')["total"] == 0
    assert page(genre=0, answer="unknown")["total"] == 6
    assert api.get("/api/tracks?size=201").status_code == 422
    assert api.get("/api/tracks?genre=-1").status_code == 422
    a, b, c = [row["key"] for row in records[:3]]
    with monkeypatch.context() as m:
        m.setattr(
            module.library, "read_doc", lambda *_: pytest.fail("Full project read")
        )
        result = patch(
            rev,
            edits={
                a: {"marks": {0: "yes", 1: "yes"}},
                b: {"marks": {0: "no"}},
                c: {"marks": {1: "yes"}},
            },
        )
        assert result.status_code == 200, result.text
        rev = result.headers["etag"]
        assert result.json()["counts"] == [6, 3, 2, 1]
        assert result.json()["genres"] == [[1, 1], [2, 0]]
        assert page(query="ДАБ")["total"] == 2
        assert page(kind=2, query="даб")["rows"][0]["id"] == 2
        assert page(kind=1)["total"] == 3
        assert page(kind=3)["total"] == 1
        assert page(kind=2, anchor=0, move=1)["target"] == 0
        assert page(genre=1)["total"] == 2
        assert page(genre=0, answer="no")["rows"][0]["id"] == 1
        assert api.get("/api/genres/1").json() == {"cross": [[0, 1]]}
        result = patch(
            rev,
            edits={
                a: {"note": "new note"},
                b: {"group": "Зима", "marks": {0: "unknown"}},
            },
        )
        rev = result.headers["etag"]
        assert result.json()["counts"] == [6, 4, 1, 1]
        assert page(query="зима")["rows"][0]["id"] == 1
        assert page(query="группа 1")["total"] == 0
        assert (
            patch(rev, edits={a: {"note": "bad"}, b: {"marks": {2: "yes"}}}).status_code
            == 422
        )
        assert page()["revision"] == rev
        result = patch(rev, genres=["Minimal", "House", "Jungle"])
        assert result.json()["counts"] == [6, 4, 2, 0]
        assert page(query="даб")["total"] == 0
        assert page(query="house")["total"] == 2
        assert page(genre=2, answer="unknown")["total"] == 6
        assert not api.get("/api/ready?summary=true").json()["ready"]
    doc = api.get("/api/state").json()
    assert doc["notes"][a] == "new note"
    assert doc["annotations"][a] == {
        "Minimal": "yes",
        "House": "yes",
        "Jungle": "unknown",
    }
    assert doc["groups"][b] == "Зима"
    assert list(doc["names"]) == [r["key"] for r in records]
    assert all(x == "unknown" for x in doc["annotations"][b].values())


def test_state(api):
    old = api.get("/api/state")
    assert old.json() == {"genres": [], "annotations": {}}
    doc = dataset(api)
    assert (
        api.put(
            "/api/state", json=doc, headers={"If-Match": old.headers["etag"]}
        ).status_code
        == 200
    )
    assert api.get("/api/state").json() == doc
    assert (
        api.put(
            "/api/state", json=doc, headers={"If-Match": old.headers["etag"]}
        ).status_code
        == 409
    )
    assert (
        api.put(
            "/api/state", json={"genres": ["a"], "annotations": {"track": {"b": "yes"}}}
        ).status_code
        == 422
    )
    assert api.get("/api/ready").json()["ready"]
    assert len(api.get("/api/catalog").json()) == 6
    assert api.get("/api/state").json() == doc
    assert api.get("/").status_code == 200
    assert api.get("/ui/view.js").status_code == 200


@pytest.mark.parametrize("fmt", ["WAV", "FLAC", "AIFF", "OGG", "MP3"])
def test_upload_and_stream(api, fmt):
    sample = clip(fmt=fmt)
    key = hashlib.sha256(sample).hexdigest()
    r = select_audio(api, sample)
    assert r.status_code == 200, r.text
    header = r.json()["info"]
    assert "peaks" not in header
    meta = api.get(f"/api/audio/{key}/info").json()
    assert 0 < len(meta["peaks"]) <= 720 and max(meta["peaks"]) == 255
    assert meta["rate"] == 44100 and meta["channels"] == 2
    assert select_audio(api, sample).json()["id"] == key
    assert len(list((module.DB.parent / "links").iterdir())) == 1
    assert api.get(f"/api/audio/{key}/info").json() == meta
    ranged = api.get(f"/api/audio/{key}", headers={"Range": "bytes=5-11"})
    assert ranged.status_code == 206 and ranged.content == sample[5:12]
    pcm = api.get(f"/api/audio/{key}?pcm=1").content
    assert pcm[:4] == b"RIFF"
    for start, end in [(0, 41), (41, 51), (91, 122), (len(pcm) - 23, len(pcm) - 1)]:
        res = api.get(
            f"/api/audio/{key}?pcm=1", headers={"Range": f"bytes={start}-{end}"}
        )
        assert res.status_code == 206 and res.content == pcm[start : end + 1]
    assert audio.path_for(module.DB.parent, key).read_bytes() == sample
    assert not (module.DB.parent / "audio").exists()
    assert not (module.DB.parent / "preview").exists()


def test_bad_upload_is_removed(api, monkeypatch):
    assert select_audio(api, b"not audio").status_code == 422
    assert select_audio(api, b"").status_code == 422
    monkeypatch.setattr(audio, "MAX_BYTES", 4)
    assert select_audio(api, clip()).status_code == 413
    assert not (module.DB.parent / "audio").exists()
    assert not (module.DB.parent / "links").exists()


def test_fast_links_and_legacy_tracks(api, tmp_path, monkeypatch):
    legacy = clip(9)
    key = hashlib.sha256(legacy).hexdigest()
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio" / key).write_bytes(legacy)
    assert api.get(f"/api/audio/{key}").content == legacy
    assert api.get(f"/api/audio/{key}/info").json()["peaks"]

    paths = [tmp_path / f"sample{i}.wav" for i in range(3)]
    for i, path in enumerate(paths):
        signal = np.zeros(100000, dtype="float32")
        signal[20000 + i % 2] = 0.4
        sf.write(path, signal, 16000)
    with monkeypatch.context() as patch:

        def unexpected(*args):
            pytest.fail("Catalog import must not hash or decode the full track")

        patch.setattr(audio, "_digest", unexpected)
        patch.setattr(sf.SoundFile, "blocks", unexpected)
        first = audio.link_file(tmp_path, paths[0])
        assert audio.cache_info(tmp_path, first["id"]) == first["info"]
    assert audio.link_file(tmp_path, paths[1])["id"] != first["id"]
    assert audio.link_file(tmp_path, paths[2])["id"] == first["id"]
    assert audio.path_for(tmp_path, first["id"]) == paths[0]
    assert len(list((tmp_path / "audio").iterdir())) == 1


@pytest.mark.parametrize("size", [131070, 131072, 131074])
def test_reimport_keeps_legacy_annotations(api, tmp_path, size):
    source = tmp_path / "original.wav"
    sf.write(source, np.zeros((size - 44) // 2), 16000)
    sample = source.read_bytes()
    assert len(sample) == size
    key = hashlib.sha256(sample).hexdigest()
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio" / key).write_bytes(sample)
    doc = {
        "genres": ["A"],
        "names": {key: source.name},
        "annotations": {key: {"A": "yes"}},
    }
    assert api.put("/api/state", json=doc).status_code == 200
    api.app_state["sources"] = [str(source)]
    assert api.put("/api/audio").json()[0]["id"] == key
    assert api.get("/api/state").json() == doc
    assert not (tmp_path / "links").exists()


def test_bad_link_isolated_from_collection_and_batch(api, tmp_path):
    doc = dataset(api)
    assert api.put("/api/state", json=doc).status_code == 200
    key, other, *_ = doc["names"]
    link = tmp_path / "links" / (key + ".json")
    source = audio.path_for(tmp_path, key)
    for bad in [
        {},
        [],
        {"path": None},
        {**json.loads(link.read_text("utf8")), "info": {}},
    ]:
        link.write_text(json.dumps(bad))
        catalog = api.get("/api/catalog").json()
        assert catalog[key] == {"missing": True}
        assert catalog[other]["duration"] == 0.5
        assert api.get(f"/api/audio/{key}").status_code == 404
    api.app_state["sources"] = [str(source), str(audio.path_for(tmp_path, other))]
    assert [r["id"] for r in api.put("/api/audio").json()] == [key, other]
    assert api.get("/api/catalog").json()[key]["duration"] == 0.5
    assert api.get("/api/state").json() == doc


@pytest.mark.parametrize("size", [131070, 131072, 131074, 800000])
def test_annotated_copy_on_another_volume(api, tmp_path, size):
    import shutil

    source = tmp_path / "track.wav"
    sf.write(source, np.zeros((size - 44) // 2), 16000)
    key = audio.link_file(tmp_path, source)["id"]
    doc = {
        "genres": ["Dub"],
        "names": {key: source.name},
        "annotations": {key: {"Dub": "unknown"}},
    }
    rev = api.put("/api/state", json=doc).headers["etag"]
    change = {"genres": ["Dub"], "edits": {key: {"marks": {"0": "yes"}}}}
    assert (
        api.patch("/api/state", json=change, headers={"If-Match": rev}).status_code
        == 200
    )
    copy = tmp_path / "new.wav"
    shutil.copy2(source, copy)
    source.rename(tmp_path / "offline.wav")
    if size > 131072:
        # Same size and same three sampled windows, but different audio.
        different = tmp_path / "different.wav"
        altered = bytearray(copy.read_bytes())
        altered[30000] = 1
        different.write_bytes(altered)
        assert audio.link_file(tmp_path, different)["id"] != key
    api.app_state["sources"] = [str(copy)]
    assert api.put("/api/audio").json()[0]["id"] == key
    assert audio.path_for(tmp_path, key) == copy
    assert api.get("/api/state").json()["annotations"] == {key: {"Dub": "yes"}}


def test_prepare_old_links_before_copying(api, tmp_path):
    import shutil

    source = tmp_path / "old.wav"
    sf.write(source, np.zeros(120000), 16000)
    key = audio.link_file(tmp_path, source)["id"]
    doc = {"genres": ["Dub"], "names": {key: source.name}, "annotations": {key: {}}}
    assert api.put("/api/state", json=doc).status_code == 200
    copy = tmp_path / "moved.wav"
    shutil.copy2(source, copy)
    offline = source.rename(tmp_path / "offline.wav")
    with pytest.raises(ValueError, match="контрольной суммы"):
        audio.link_file(tmp_path, copy)
    assert api.post("/api/prepare-transfer").json() == {"processed": 1, "missing": 1}
    offline.rename(source)
    assert api.post("/api/prepare-transfer").json() == {"processed": 1, "missing": 0}
    source.rename(offline)
    assert audio.link_file(tmp_path, copy)["id"] == key
    assert audio.path_for(tmp_path, key) == copy


def test_corrupted_legacy_copy_cannot_replace_original(api, tmp_path):
    source = tmp_path / "source.wav"
    sf.write(source, np.zeros(120000), 16000)
    key = hashlib.sha256(source.read_bytes()).hexdigest()
    (tmp_path / "audio").mkdir()
    old = tmp_path / "audio" / key
    old.write_bytes(source.read_bytes())
    assert audio.path_for(tmp_path, key) == old
    changed = bytearray(source.read_bytes())
    changed[30000] = 1
    old.write_bytes(changed)
    import os

    os.utime(old, (1000000000, 1000000000))
    assert api.get(f"/api/audio/{key}").status_code == 404
    assert audio.link_file(tmp_path, source)["id"] == key
    assert api.get(f"/api/audio/{key}").content == source.read_bytes()
    assert old.read_bytes() == changed


def test_cancel_and_retry_only_publish_committed_links(api, tmp_path, monkeypatch):
    paths = []
    for i in range(3):
        path = tmp_path / f"{i}.wav"
        path.write_bytes(clip(i))
        paths.append(str(path))
    api.app_state["sources"] = paths
    rev = api.get("/api/state").headers["etag"]
    original = module.link_selected

    def cancel_after_first(path, **options):
        result = original(path, **options)
        module.cancel("import")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(module, "link_selected", cancel_after_first)
        assert api.put("/api/audio").status_code == 409
    assert not (tmp_path / "links").exists()
    rows = api.put("/api/audio").json()
    assert not (tmp_path / "links").exists()
    change = {
        "genres": [],
        "batch": rows[0]["batch"],
        "additions": [
            {
                "key": r["id"],
                "name": r["name"],
                "group": "test",
                "duration": r["info"]["duration"],
            }
            for r in rows
        ],
    }
    assert (
        api.patch("/api/state", json=change, headers={"If-Match": "old"}).status_code
        == 409
    )
    assert not (tmp_path / "links").exists()
    api.post("/api/cancel/import")
    assert (
        api.patch("/api/state", json=change, headers={"If-Match": rev}).status_code
        == 422
    )
    change["batch"] = api.put("/api/audio").json()[0]["batch"]
    real_publish = module.library.publish_links
    with monkeypatch.context() as patch:
        patch.setattr(module.library, "publish_links", lambda *a: None)
        assert (
            api.patch("/api/state", json=change, headers={"If-Match": rev}).status_code
            == 200
        )
        assert not (tmp_path / "links").exists()
    assert module.library.publish_links is real_publish
    snapshot = api.get("/api/state?backup=true").json()
    assert len(snapshot["document"]["names"]) == 3
    assert not (tmp_path / "links").exists()
    assert len(api.get("/api/state").json()["names"]) == 3
    assert len(list((tmp_path / "links").glob("*.json"))) == 3
    assert api.get("/api/tracks").json()["rows"][0]["info"]["duration"] == 0.5


def test_report_cache_and_genre_identity(api, monkeypatch):
    doc = dataset(api)
    rev = api.put("/api/state", json=doc).headers["etag"]
    keys = api.get("/api/state?backup=true").json()["genre_ids"]
    calls = []
    original = module.fingerprint

    def count(doc):
        calls.append(1)
        return original(doc)

    monkeypatch.setattr(module, "fingerprint", count)
    assert module.project_fingerprint() == original(doc)
    assert module.project_fingerprint() == original(doc)
    k = next(iter(doc["names"]))

    def patch(genres, edit):
        nonlocal rev
        r = api.patch(
            "/api/state",
            headers={"If-Match": rev},
            json={"genres": genres, "edits": {k: edit}},
        )
        assert r.status_code == 200
        rev = r.headers["etag"]
        return r.json()["genre_ids"]

    patch(doc["genres"], {"note": "only note"})
    assert module.project_fingerprint() == original(doc)
    assert len(calls) == 1
    new_ids = patch(["Renamed", "B", "C"], {"marks": {"0": "yes"}})
    assert new_ids[:2] == keys and len(set(new_ids)) == 3
    assert module.project_fingerprint() != original(doc)
    assert len(calls) == 2
    patch(["Renamed", "B", "C"], {"group": "elsewhere"})
    assert module.project_fingerprint() == original(api.get("/api/state").json())
    assert len(calls) == 2


def test_cancel_before_model_validation_finishes(api, monkeypatch):
    doc = dataset(api)
    api.put("/api/state", json=doc)
    key = next(iter(doc["names"]))
    monkeypatch.setattr(module, "validate_model", lambda cfg: module.cancel("early"))
    monkeypatch.setattr(module.workflow, "score", lambda *args: {})
    assert api.post("/api/infer?task=early", json={"track": key}).status_code == 409
    assert not module.busy.locked() and not module.analyses


def test_cancel_during_duplicate_comparison(api, tmp_path, monkeypatch):
    original = tmp_path / "first.wav"
    other = tmp_path / "second.wav"
    sf.write(original, np.zeros(1100000), 16000)
    other.write_bytes(original.read_bytes())
    first = audio.link_file(tmp_path, original)
    real_digest = audio._digest
    visited = []

    def cancel_at_first_block(path, check):
        visited.append(path)
        module.cancel("import")
        return real_digest(path, check)

    monkeypatch.setattr(audio, "_digest", cancel_at_first_block)
    api.app_state["sources"] = [str(other)]
    assert api.put("/api/audio").status_code == 409
    assert visited == [other] and not module.analyses
    assert audio.path_for(tmp_path, first["id"]) == original


def test_cancel_analysis_releases_model(api, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    doc = dataset(api)
    api.put("/api/state", json=doc)
    key = next(iter(doc["names"]))
    entered, release = Event(), Event()

    def delayed_score(root, model, device, track, run, check):
        entered.set()
        release.wait(5)
        check()
        return {}

    monkeypatch.setattr(module, "validate_model", lambda config: None)
    monkeypatch.setattr(module.workflow, "score", delayed_score)
    with ThreadPoolExecutor(1) as pool:
        result = pool.submit(api.post, "/api/infer?task=one", json={"track": key})
        try:
            assert entered.wait(5)
            assert not api.post("/api/cancel/other").json()["cancelled"]
            assert api.post("/api/cancel/one").json()["cancelled"]
        finally:
            release.set()
        assert result.result().status_code == 409
    assert not module.busy.locked() and not module.analyses
    assert api.post("/api/infer?task=two", json={"track": key}).status_code == 200


def test_errors_and_origin(api):
    for url in ["/api/audio/notakey", "/api/export/bad/dataset.json", "/api/runs/zzz"]:
        assert api.get(url).status_code == 404
    assert api.get("/", headers={"Host": "bad.invalid"}).status_code == 400
    assert (
        api.put(
            "/api/audio", content=clip(), headers={"Origin": "https://bad.invalid"}
        ).status_code
        == 403
    )
    assert api.post("/api/train", json={}).status_code == 422
    assert api.post("/api/train", json={"epochs": 0}).status_code == 422
    assert api.post("/api/infer", json={"track": "a" * 64}).status_code == 422
    assert api.get("/api/job").json()["status"] == "idle"
    for genres in [["a", "A"], [" "], ["one", " one"], ["ab", "ＡＢ"]]:
        assert (
            api.put(
                "/api/state", json={"genres": genres, "annotations": {}}
            ).status_code
            == 422
        )


def test_splits_and_unknown(api):
    doc = dataset(api)
    rows = split_rows(doc)
    assert rows == split_rows(doc)
    for name in ["train", "test", "validation"]:
        part = [r for r in rows if r["split"] == name]
        for i in range(2):
            assert {x["targets"][i] for x in part} == {0, 1}
    a, b = list(doc["names"])[:2]
    doc["annotations"][a]["A"] = "unknown"
    assert not readiness(doc, module.DB.parent)["ready"]
    doc["annotations"][a]["A"] = "no"
    doc["groups"] = {}
    assert readiness(doc, module.DB.parent)["ready"]
    audio.path_for(module.DB.parent, b).unlink()
    assert not readiness(doc, module.DB.parent)["ready"]


def test_split_keeps_rare_genre_in_every_part():
    keys = [f"{i:064x}" for i in range(1000)]
    marks = {k: {"A": "yes" if i % 2 else "no"} for i, k in enumerate(keys)}
    for i, k in enumerate(keys[:6]):
        marks[k]["B"] = "yes" if i < 3 else "no"
    rows = split_rows(
        {"genres": ["A", "B"], "names": dict.fromkeys(keys, "x"), "annotations": marks}
    )
    assert len(rows) == 1000 and len({r["id"] for r in rows}) == 1000
    for name, share in [("train", 700), ("validation", 150), ("test", 150)]:
        part = [r["targets"] for r in rows if r["split"] == name]
        assert abs(len(part) - share) <= 4
        assert {t[1] for t in part} == {-1, 0, 1}


def wait_library(api):
    for _ in range(250):
        state = api.get("/api/analysis").json()
        if state["status"] != "running" and not module.busy.locked():
            return state
        time.sleep(0.02)
    pytest.fail("Library analysis did not finish")


def test_library_analysis_and_candidates(api, tmp_path, monkeypatch):
    import torch

    from backend.config import SHA
    from ml import native
    from ml.head import CustomHead
    from ml.pipeline import write_head

    doc = dataset(api)
    first, second, third, fourth, broken, unread = doc["names"]
    doc["annotations"] = {k: {"A": "unknown", "B": "unknown"} for k in doc["names"]}
    doc["annotations"][first] = {"A": "yes", "B": "unknown"}
    assert api.put("/api/state", json=doc).is_success
    audio.path_for(tmp_path, broken).unlink()

    level = {}

    def identity(wave):
        return hashlib.sha256(wave.numpy().tobytes()).digest()

    def extract(model, wave, check):
        x = torch.zeros(2, 768)
        x[:, 0] = level[identity(wave)]
        return torch.zeros(2, 519), x

    for key, value in [
        (first, 3),
        (second, 2),
        (third, 0.1),
        (fourth, -2),
        (unread, 1),
    ]:
        wave = module.workflow.waveform(audio.path_for(tmp_path, key))
        level[identity(wave)] = value
    monkeypatch.setattr(native, "extract", extract)
    monkeypatch.setattr(module, "validate_model", lambda config: None)
    monkeypatch.setattr(module.workflow, "cached_model", lambda *args: None)
    ident = "a" * 32
    head = CustomHead(2)
    with torch.no_grad():
        head.weight.zero_()
        head.bias.zero_()
        head.weight[1, 0] = 1
    write_head(tmp_path / "runs" / ident / "head", head, ["Old", "a"], SHA, [0.5, 0.6])
    (tmp_path / "runs" / ident / "run.json").write_text(
        json.dumps({"id": ident, "labels": ["Old", "a"], "thresholds": [0.5, 0.6]})
    )

    def page(**params):
        query = {"run": ident, "genre": 0, **params}
        result = api.get("/api/candidates", params=query)
        assert result.is_success, result.text
        return result.json()

    assert page()["total"] == 0
    assert api.post("/api/analysis", json={"limit": 1}).status_code == 202
    state = wait_library(api)
    # The labelled track goes first, ahead of the random sample.
    assert (state["status"], state["analyzed"], state["tracks"]) == ("done", 1, 6)
    assert module.workflow.analyzed(tmp_path, "cpu") == {first}
    assert api.post("/api/analysis", json={"run": ident}).status_code == 202
    state = wait_library(api)
    assert state["analyzed"] == 5 and state["failed"] == 1
    assert state["errors"][0].startswith(doc["names"][broken])
    data = page()
    # The labelled track never becomes a candidate, the unreadable one has no score.
    assert [r["key"] for r in data["rows"]] == [second, unread, third, fourth]
    assert data["matching"] == 2 and data["checked"] == [[0, 0], [0, 0]]
    assert page(order="doubt")["rows"][0]["key"] == third
    assert page(genre=1)["threshold"] is None
    assert page(offset=99, size=2)["rows"][0]["key"] == fourth
    change = {
        "genres": ["A", "B"],
        "edits": {
            second: {"marks": {0: "yes"}},
            unread: {"marks": {0: "no"}},
            fourth: {"marks": {0: "yes"}},
        },
    }
    saved = api.patch("/api/state", json=change, headers={"If-Match": data["revision"]})
    assert saved.is_success
    data = page()
    assert [r["key"] for r in data["rows"]] == [third]
    assert data["checked"] == [[1, 0], [1, 1]]
    # Repeating adds only new tracks and keeps the answers given to candidates.
    assert api.post("/api/analysis", json={"run": ident, "limit": 0}).status_code == 202
    assert wait_library(api)["status"] == "done"
    assert page()["checked"] == [[1, 0], [1, 1]]
    assert clean(api, "trained").is_success
    assert api.get("/api/candidates", params={"run": ident, "genre": 0}).is_error


def test_cancel_library_analysis_keeps_finished_tracks(api, tmp_path, monkeypatch):
    import torch

    from ml import native

    doc = dataset(api)
    assert api.put("/api/state", json=doc).is_success
    calls = []

    def extract(model, wave, check):
        calls.append(1)
        if len(calls) == 2:
            assert module.cancel("library")["cancelled"]
        check()
        return torch.zeros(1, 519), torch.zeros(1, 768)

    monkeypatch.setattr(native, "extract", extract)
    monkeypatch.setattr(module, "validate_model", lambda config: None)
    monkeypatch.setattr(module.workflow, "cached_model", lambda *args: None)
    assert api.post("/api/analysis", json={}).status_code == 202
    state = wait_library(api)
    assert state["status"] == "cancelled" and state["failed"] == 0
    assert state["analyzed"] == 1 and not module.analyses
    assert not list(tmp_path.glob("features/*/*.tmp"))


@pytest.mark.skipif(
    not (module.ROOT / "libs/ffmpeg/bin").is_dir(), reason="FFmpeg is for Windows"
)
def test_ffmpeg_reads_m4a_and_damaged_flac(api, tmp_path):
    audio._ffmpeg()
    import av

    rate = 44100
    tone = 0.3 * np.sin(np.arange(rate * 2) * 0.05).astype("float32")
    source = tmp_path / "track.m4a"
    with av.open(str(source), "w", format="mp4") as out:
        stream = out.add_stream("aac", rate=rate, layout="stereo")
        frame = av.AudioFrame.from_ndarray(
            np.stack([tone, tone]), format="fltp", layout="stereo"
        )
        frame.sample_rate = rate
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            out.mux(packet)
    result = select_audio(api, source.read_bytes()).json()
    assert result["info"]["format"] == "M4A"
    assert abs(result["info"]["duration"] - 2) < 0.1
    key = result["id"]
    assert max(api.get(f"/api/audio/{key}/info").json()["peaks"]) == 255
    assert api.get(f"/api/audio/{key}").headers["content-type"] == "audio/mp4"
    pcm = api.get(f"/api/audio/{key}?pcm=1").content
    expected = round(result["info"]["duration"] * rate) * 4 + 44
    assert len(pcm) == expected and any(pcm[1000:2000])

    damaged = tmp_path / "damaged.flac"
    noise = np.random.default_rng(1).normal(0, 0.1, rate * 4)
    sf.write(damaged, noise, rate)
    data = bytearray(damaged.read_bytes())
    middle = len(data) // 2
    data[middle : middle + 4000] = bytes(4000)
    samples, found = audio.read_samples(bytes(data))
    assert found == rate and rate * 3 < len(samples) <= rate * 4
    # Streamed FLAC: the total sample count in STREAMINFO is zero.
    data = bytearray(damaged.read_bytes())
    data[21] &= 0xF0
    data[22:26] = bytes(4)
    unknown = tmp_path / "unknown.flac"
    unknown.write_bytes(data)
    assert len(audio.read_samples(bytes(data))[0]) == rate * 4
    assert audio.properties(unknown, peaks=False)["duration"] == 4
    with pytest.raises(ValueError):
        audio.read_samples(b"not audio")


def test_short_audio_blocks_only_labelled_tracks(api, monkeypatch):
    doc = dataset(api)
    buf = io.BytesIO()
    sf.write(buf, np.zeros(4000), 16000, format="WAV")
    key = select_audio(api, buf.getvalue()).json()["id"]
    doc["names"][key] = "short.wav"
    doc["groups"][key] = "Extra"
    doc["annotations"][key] = {"A": "unknown"}
    assert readiness(doc, module.DB.parent)["ready"]
    doc["annotations"][key]["A"] = "yes"
    cached = module.DB.parent / "metadata" / (key + ".json")
    cached.parent.mkdir(exist_ok=True)
    cached.write_text('{"duration": null}')
    assert api.put("/api/state", json=doc).status_code == 200
    check = api.get("/api/ready").json()
    assert not check["ready"]
    assert api.get(f"/api/audio/{key}/info").status_code == 200
    assert json.loads(cached.read_text())["duration"] == 0.25
    assert "short.wav" in check["message"] and "0,5" in check["message"]
    assert api.post("/api/train", json={}).json()["detail"] == check["message"]
    assert api.get("/api/job").json()["status"] == "idle"
    monkeypatch.setattr(module, "validate_model", lambda cfg: None)
    response = api.post("/api/infer", json={"track": key})
    assert response.status_code == 422 and "0,5" in response.json()["detail"]


def test_worker_snapshot_without_fitting(api, monkeypatch):
    from threading import Event

    captured = []
    release = Event()

    def fake(state, root, checkpoint, sha, epochs, progress, device):
        captured.append(state)
        release.wait(5)
        return "b" * 32, {}

    doc = dataset(api)
    api.put("/api/state", json=doc)
    assert api.post("/api/train", json={}).status_code == 422
    monkeypatch.setattr(module, "validate_model", lambda cfg: None)
    monkeypatch.setattr(module.workflow, "run", fake)
    try:
        assert api.post("/api/train", json={}).status_code == 202
        assert api.post("/api/train", json={}).status_code == 409
    finally:
        release.set()
    for _ in range(100):
        if not module.busy.locked():
            break
        time.sleep(0.02)
    assert api.get("/api/job").json() == {"status": "done", "run": "b" * 32}
    assert captured == [doc]


def test_legacy_export(api):
    ident = "c" * 32
    path = module.DB.parent / "runs" / ident / "head"
    path.mkdir(parents=True)
    (path / "custom-head.json").write_text(
        json.dumps({"labels": ["test"], "thresholds": [0.5]})
    )
    (path / "custom-head.safetensors").write_bytes(b"container-test")
    (path / "evaluation.json").write_text("{}")
    assert api.get("/api/status").json()["runs"][0]["id"] == ident
    assert api.get("/api/runs/" + ident).json()["legacy"]
    archive = api.get(f"/api/export/{ident}/head.zip")
    with zipfile.ZipFile(io.BytesIO(archive.content)) as z:
        assert z.namelist() == list(module.PAIR)
    assert api.get(f"/api/export/{ident}/dataset.json").status_code == 404


def test_imported_head(api, tmp_path):
    from backend.config import SHA
    from ml.head import CustomHead
    from ml.pipeline import write_head

    folder = tmp_path / "sample"
    write_head(folder, CustomHead(2), ["Пульс", "Space"], SHA, [0.45, 0.6])

    def archive(files):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as out:
            for name, raw in files.items():
                out.writestr(name, raw)
        return stream.getvalue()

    good = {name: (folder / name).read_bytes() for name in module.PAIR}
    doc = api.get("/api/state").json()
    data = api.post("/api/heads", content=archive(good))
    assert data.status_code == 201, data.text
    ident = data.json()["id"]
    assert not api.get("/api/runs/" + ident).json()["stale"]
    assert api.get("/api/state").json() == doc
    assert api.get("/api/export/" + ident + "/head.zip").status_code == 200
    for bad in (
        b"invalid",
        archive({**good, "../wrong": b"abc"}),
        archive({**good, module.PAIR[1]: b"invalid"}),
        archive({**good, module.PAIR[0]: b"[]"}),
    ):
        assert api.post("/api/heads", content=bad).status_code == 422
    assert len(api.get("/api/status").json()["runs"]) == 1


def test_worker_manifest_without_training(api, tmp_path, monkeypatch):
    import torch
    from test_native import FakeMAEST

    from backend.config import SHA
    from ml import native, pipeline
    from ml.head import CustomHead

    doc = dataset(api)
    monkeypatch.setattr(module.workflow, "model_from", lambda *_: FakeMAEST().eval())
    monkeypatch.setattr(
        native, "extract", lambda *_: (torch.zeros(2, 519), torch.ones(2, 768))
    )

    def fixture(manifest, output, epochs, progress):
        obj, rows = pipeline.read_dataset(manifest)
        assert len(rows) == 6 and obj["labels"] == doc["genres"]
        pipeline.write_head(output, CustomHead(2), obj["labels"], SHA, [0.5, 0.5])
        return {}

    monkeypatch.setattr(pipeline, "fit", fixture)
    ident, _ = module.workflow.run(doc, tmp_path, "unused", SHA, 3)
    run = api.get("/api/runs/" + ident).json()
    assert run["counts"] == {"train": 2, "validation": 2, "test": 2}
    assert run["stale"]
    assert not (tmp_path / "runs" / ident / "pending").exists()
