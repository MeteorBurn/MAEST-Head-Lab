"""Run the existing ASGI application over private pipes, without a listening socket."""

import asyncio
import base64
import json
import logging
import os
import re
import sys
from io import BytesIO
from urllib.parse import unquote, urlsplit

from .app import app, connect


async def requests():
    # A pending synchronous pipe read blocks native module initialization on
    # Windows. Preserve partial JSON records across nonblocking reads.
    inbox = sys.stdin.buffer.raw
    os.set_blocking(inbox.fileno(), False)
    pending = bytearray()
    while True:
        chunk = inbox.read(65536)
        if chunk is None:
            await asyncio.sleep(0.02)
        elif not chunk:
            return
        else:
            pending.extend(chunk)
            if b"\n" in chunk:
                *lines, pending = pending.split(b"\n")
                for line in lines:
                    yield json.loads(line)


async def dispatch(request):
    url = urlsplit(request["url"])
    method = request["method"]
    source = request.get("file")
    sources = request.get("files")
    if url.netloc or url.scheme or not url.path.startswith("/"):
        raise ValueError("Only local resources are supported")
    if source and (method, url.path) not in {
        ("PUT", "/api/audio"),
        ("POST", "/api/heads"),
    }:
        raise ValueError("Unexpected file attachment")
    if sources and (method, url.path) != ("PUT", "/api/audio"):
        raise ValueError("Unexpected audio batch")
    selected = {}
    if url.path == "/api/audio":
        selected = {"source": source, "sources": sources}
        source = None

    headers = [(b"host", b"localhost")]
    if request.get("match"):
        headers.append((b"if-match", request["match"].encode("ascii")))
    if request.get("text"):
        headers.append((b"content-type", b"application/json"))
    requested = request.get("range")
    if url.query == "pcm=1" and not requested:
        requested = "bytes=0-"
    if requested:
        # Respond to open-ended audio reads in bounded ranges, even on large WAVs.
        match = re.fullmatch(r"bytes=(\d+)-(\d*)", requested)
        if match:
            start = int(match[1])
            end = start + 1024 * 1024 - 1
            if match[2]:
                end = min(int(match[2]), end)
            headers.append((b"range", f"bytes={start}-{end}".encode("ascii")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "scheme": "http",
        "http_version": "1.1",
        "method": method,
        "path": unquote(url.path),
        "query_string": url.query.encode("ascii"),
        "headers": headers,
        "state": selected,
        "server": ("localhost", 80),
        "extensions": {"http.response.pathsend": {}},
    }
    response = {}
    body = bytearray()
    done = False

    async def receive():
        nonlocal done
        if done:
            await asyncio.Event().wait()
        data = (
            await asyncio.to_thread(stream.read, 256 * 1024)
            if source
            else stream.read()
        )
        done = not data
        return {"type": "http.request", "body": data, "more_body": not done}

    async def send(message):
        if message["type"] == "http.response.start":
            response["status"] = message["status"]
            response["headers"] = "".join(
                f"{k.decode('ascii')}: {v.decode('latin1')}\r\n"
                for k, v in message["headers"]
            )
        elif message["type"] == "http.response.pathsend":
            # WebView2 reads the response directly from a read-only file stream.
            response["path"] = message["path"]
        else:
            body.extend(message.get("body", b""))

    stream = (
        await asyncio.to_thread(open, source, "rb")
        if source
        else BytesIO((request.get("text") or "").encode())
    )
    with stream:
        await app(scope, receive, send)
    response["body"] = base64.b64encode(body).decode("ascii")
    return response


async def run():
    output = sys.stdout.buffer
    sys.stdout = sys.stderr  # Library diagnostics must never corrupt the protocol.
    connect().close()

    async def respond(request):
        try:
            result = await dispatch(request)
        except Exception as error:
            logging.getLogger(__name__).exception("Desktop request failed")
            result = {"error": str(error)}
        result["id"] = request["id"]
        output.write(json.dumps(result, separators=(",", ":")).encode() + b"\n")
        output.flush()

    # Closing the window closes stdin. Finish outstanding writes before exiting.
    async with asyncio.TaskGroup() as tasks:
        async for request in requests():
            tasks.create_task(respond(request))
