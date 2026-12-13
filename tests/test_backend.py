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


def dataset(api):
    doc = {"genres": ["A", "B"], "names": {}, "groups": {}, "annotations": {}}
    for i in range(6):
        key = api.put("/api/audio", content=clip(i)).json()["id"]
        doc["names"][key] = f"{i}.wav"
        doc["groups"][key] = f"Group {i}"
        doc["annotations"][key] = {
            "A": "yes" if i % 2 else "no",
            "B": "no" if i % 2 else "yes",
        }
    return doc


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
    r = api.put("/api/audio", content=sample)
    assert r.status_code == 200, r.text
    meta = r.json()["info"]
    assert 0 < len(meta["peaks"]) <= 720 and max(meta["peaks"]) == 255
    assert meta["rate"] == 44100 and meta["channels"] == 2
    assert api.put("/api/audio", content=sample).json()["id"] == key
    assert len(list((module.DB.parent / "audio").iterdir())) == 1
    assert api.get(f"/api/audio/{key}/info").json() == meta
    ranged = api.get(f"/api/audio/{key}", headers={"Range": "bytes=5-11"})
    assert ranged.status_code == 206 and ranged.content == sample[5:12]
    assert api.get(f"/api/audio/{key}?pcm=1").content[:4] == b"RIFF"
    assert (module.DB.parent / "audio" / key).read_bytes() == sample


def test_bad_upload_is_removed(api, monkeypatch):
    assert api.put("/api/audio", content=b"not audio").status_code == 422
    assert api.put("/api/audio", content=b"").status_code == 422
    monkeypatch.setattr(audio, "MAX_BYTES", 4)
    assert api.put("/api/audio", content=clip()).status_code == 413
    assert not list((module.DB.parent / "audio").iterdir())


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
    doc["groups"][a] = "  GroUP   1 "
    assert not readiness(doc, module.DB.parent)["ready"]
    doc["groups"][a] = "artist"
    (module.DB.parent / "audio" / b).unlink()
    assert not readiness(doc, module.DB.parent)["ready"]


def test_group_counts_match_split_rules(api):
    doc = dataset(api)
    a, b, c, d, e, f = doc["names"]
    doc["groups"].update(
        {a: "  Straße  A", c: "STRASSE   Ａ", e: "  ", b: "Test", d: "test"}
    )
    doc["annotations"][f]["A"] = "unknown"
    assert api.put("/api/state", json=doc).status_code == 200
    assert api.get("/api/groups").json() == {"A": 1, "B": 1}


def test_short_audio_blocks_only_labelled_tracks(api, monkeypatch):
    doc = dataset(api)
    buf = io.BytesIO()
    sf.write(buf, np.zeros(4000), 16000, format="WAV")
    key = api.put("/api/audio", content=buf.getvalue()).json()["id"]
    doc["names"][key] = "short.wav"
    doc["groups"][key] = "Extra"
    doc["annotations"][key] = {"A": "unknown"}
    assert readiness(doc, module.DB.parent)["ready"]
    doc["annotations"][key]["A"] = "yes"
    cached = module.DB.parent / "metadata" / (key + ".json")
    cached.write_text('{"duration": null}')
    assert api.put("/api/state", json=doc).status_code == 200
    check = api.get("/api/ready").json()
    assert not check["ready"]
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
    from ml import pipeline
    from ml.head import CustomHead

    doc = dataset(api)
    monkeypatch.setattr(module.workflow, "model_from", lambda *_: FakeMAEST().eval())
    monkeypatch.setattr(
        module.workflow,
        "load_features",
        lambda *_: (torch.zeros(1, 519), torch.ones(2, 768)),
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
