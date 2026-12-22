"""Exercise the Windows host protocol without a GUI, socket or training."""

import asyncio
import base64
import json
import os
import queue
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from test_backend import clip

from backend import app as server
from backend.desktop import dispatch


def test_desktop_files_and_ranges(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "DB", tmp_path / "lab.sqlite")
    monkeypatch.setattr(server, "LANGUAGE", "ru")
    source = tmp_path / "Тестовый сигнал.wav"
    source.write_bytes(clip())

    def request(url, method="GET", **fields):
        return asyncio.run(dispatch(dict(url=url, method=method, **fields)))

    assert Path(request("/")["path"]).name == "index.html"
    assert Path(request("/ui/app.js")["path"]).name == "app.js"
    result = request("/api/audio", "PUT", file=str(source))
    linked = json.loads(base64.b64decode(result["body"]))
    key = linked["id"]
    assert "peaks" not in linked["info"] and str(source) not in str(linked)
    assert not (tmp_path / "audio").exists()
    partial = request("/api/audio/" + key, range="bytes=5-11")
    assert partial["status"] == 206
    assert base64.b64decode(partial["body"]) == source.read_bytes()[5:12]
    assert not (tmp_path / "metadata").exists()
    assert request("/api/audio/" + key + "/info")["status"] == 200
    assert request("/api/audio/" + key + "?pcm=1", range="bytes=0-99")["status"] == 206
    assert not (tmp_path / "preview").exists()
    assert source.read_bytes() == clip()
    assert request("/api/audio", "PUT", text=str(source))["status"] == 403
    moved = source.rename(tmp_path / "moved.wav")
    assert request("/api/audio/" + key)["status"] == 404
    relink = request("/api/audio", "PUT", file=str(moved))
    assert json.loads(base64.b64decode(relink["body"]))["id"] == key
    assert request("/api/audio/" + key)["status"] == 200
    moved.write_bytes(clip(1) + b"x")
    assert request("/api/audio/" + key)["status"] == 404
    with pytest.raises(ValueError):
        request("https://example.invalid/")
    with pytest.raises(ValueError):
        request("/api/state", "PUT", file=str(source))


def test_desktop_state_and_shutdown(tmp_path):
    """EOF on the private pipe must finish pending saves and stop the worker."""
    db = tmp_path / "lab.sqlite"
    env = dict(os.environ, HEADLAB_DB=str(db), HEADLAB_ALLOW_TEST_TRAINING="0")

    def session(*requests):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-B", "-u", "lab.py", "--desktop"],
            cwd=Path(__file__).resolve().parents[1],
            env=env,
            input=b"".join(json.dumps(r).encode() + b"\n" for r in requests),
            capture_output=True,
            check=True,
            timeout=45,
        )
        replies = [json.loads(line) for line in result.stdout.splitlines()]
        return {r["id"]: r for r in replies}

    get = {"id": 1, "url": "/api/state", "method": "GET"}
    current = session(get, dict(get, id=2, url="/api/status"))
    assert current[2]["status"] == 200
    tag = current[1]["headers"].split("etag: ")[1].splitlines()[0]
    doc = {"genres": ["Тест"], "annotations": {}}
    save = dict(get, method="PUT", match=tag, text=json.dumps(doc, ensure_ascii=False))
    assert session(save)[1]["status"] == 200
    reopened = session(get, dict(save, id=2))
    assert json.loads(base64.b64decode(reopened[1]["body"])) == doc
    assert reopened[2]["status"] == 409


def test_desktop_loads_ml_before_pipe_closes(tmp_path):
    """Loading scipy.special used to stall until the GUI closed its pipe."""
    with subprocess.Popen(
        [sys.executable, "-X", "utf8", "-B", "-u", "lab.py", "--desktop"],
        cwd=Path(__file__).resolve().parents[1],
        env=dict(os.environ, HEADLAB_DB=str(tmp_path / "lab.sqlite")),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as process:
        responses = queue.Queue()

        def read():
            for line in process.stdout:
                responses.put(json.loads(line))

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            for ident, url, method, status in (
                (1, "/api/heads", "POST", 422),
                (2, "/api/status", "GET", 200),
            ):
                request = {"id": ident, "url": url, "method": method}
                process.stdin.write(json.dumps(request).encode() + b"\n")
                process.stdin.flush()
                response = responses.get(timeout=60)
                assert (response["id"], response["status"]) == (ident, status)
        finally:
            process.stdin.close()
            process.wait(timeout=30)
            reader.join(timeout=5)
        assert process.returncode == 0
