"""Local launcher, verified model download and non-training diagnostics. See AGENTS.md."""

import argparse
import hashlib
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from backend.config import DB, MODEL, MODEL_SIZE, ROOT, SHA, URL, VERSION

os.environ.setdefault("OMP_NUM_THREADS", str(min(4, os.cpu_count() or 1)))
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("TORIO_USE_FFMPEG", "0")
if Path(sys.executable).parent == ROOT / "runtime" and os.name == "nt":
    _dll = os.add_dll_directory(str(ROOT / "runtime/mlpkgs/sklearn/.libs"))


def verify(path):
    with path.open("rb") as file:
        if (
            path.stat().st_size != MODEL_SIZE
            or hashlib.file_digest(file, "sha256").hexdigest() != SHA
        ):
            raise ValueError(
                f"Неверная контрольная сумма файла {path}. Существующие веса не изменены."
            )


def fetch_model(dest=MODEL):
    if dest.exists():
        verify(dest)
        print("Файл уже есть. SHA-256 совпадает.")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    print("MAEST Discogs-519 · 329 МиБ\n" + URL)
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
        tmp = Path(out.name)
        try:
            with urllib.request.urlopen(URL, timeout=120) as response:
                if not response.geturl().startswith("https://"):
                    raise ValueError("Ожидалось соединение по HTTPS.")
                while data := response.read(1024 * 1024):
                    out.write(data)
                    if out.tell() > MODEL_SIZE:
                        raise ValueError("Недопустимый размер файла весов.")
                    print(
                        f"\r{out.tell() * 100 / MODEL_SIZE:5.1f}%", end="", flush=True
                    )
            out.close()
            print()
            verify(tmp)
            if dest.exists():
                verify(dest)
            else:
                os.replace(tmp, dest)
            print("Веса проверены и готовы к работе.", dest)
        finally:
            out.close()
            tmp.unlink(missing_ok=True)


def check():
    import sqlite3
    from importlib.metadata import version

    import maest_infer
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio
    import uvicorn
    from scipy.signal import resample_poly

    from backend.app import app
    from backend.audio import properties, read_samples
    from backend.workflow import model_from
    from ml.head import CustomHead
    from ml.native import extract
    from ml.pipeline import load_head, write_head

    assert app.title == "MAEST Head Lab" and uvicorn.Config
    assert torchaudio.transforms.Resample and maest_infer.get_maest
    print("Python", sys.version.split()[0], "SQLite", sqlite3.sqlite_version)
    for pkg in (
        "fastapi",
        "uvicorn",
        "numpy",
        "scipy",
        "soundfile",
        "scikit-learn",
        "torch",
        "torchaudio",
        "maest-infer",
        "safetensors",
    ):
        print(pkg, version(pkg))
    print("CUDA", torch.cuda.get_device_name() if torch.cuda.is_available() else "нет")
    try:
        from backend.audio import _ffmpeg

        _ffmpeg()
        import av

        print("FFmpeg", av.ffmpeg_version_info, "PyAV", av.__version__)
    except (ImportError, OSError):
        print("FFmpeg не найден. M4A и повреждённые файлы не откроются.")
    DB.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DB.parent) as folder:
        test = Path(folder)
        db = sqlite3.connect(test / "test.sqlite")
        try:
            db.execute("create table ping (v int)")
            db.execute("insert into ping values(1)")
            db.commit()
            assert db.execute("select v from ping").fetchone() == (1,)
        finally:
            db.close()
        x = resample_poly(np.zeros(44100, dtype="float32"), 160, 441)
        sf.write(test / "probe.wav", x, 16000)
        assert properties(test / "probe.wav")["duration"] == 1
        assert len(read_samples((test / "probe.wav").read_bytes())[0]) == 16000
        with torch.no_grad():
            layer = CustomHead(2).eval()
            layer.weight.zero_()
            layer.bias.zero_()
            # Check lazy optimizer dependencies without gradients or parameter updates.
            optimizer = torch.optim.AdamW(layer.parameters(), lr=0.001)
            assert not optimizer.state
            write_head(test / "probe", layer, ["A", "B"], SHA, [0.5, 0.5])
            head, _ = load_head(test / "probe", SHA)
            assert head.weight.shape == (2, 768)
        print("OK · SQLite, аудио, экспорт и чтение двух тестовых выходов")
        if MODEL.exists():
            verify(MODEL)
            model = model_from(MODEL)
            logits, features = extract(model, torch.from_numpy(x))
            assert logits.shape == (1, 519) and features.shape == (1, 768)
            print("OK · MAEST-519, SHA-256 и 768 признаков")
        else:
            print(
                "Веса ещё не установлены. Для проверки модели запустите GET-MODEL.cmd, затем повторите CHECK.cmd."
            )
    print("Проверка завершена. Обучение не запускалось.")


def serve(port, launch):
    import uvicorn

    from backend.app import app, connect

    # Fail before opening a browser if this location is read-only.
    connect().close()
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", port))
        addr = f"http://127.0.0.1:{sock.getsockname()[1]}"
        conf = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            proxy_headers=False,
            access_log=False,
            log_level="warning",
        )
        server = uvicorn.Server(conf)
        print(
            f"Проект · {DB.parent}\nОткройте {addr}\nДля остановки нажмите Ctrl+C.",
            flush=True,
        )

        def open_when_ready():
            for _ in range(100):
                if server.started:
                    webbrowser.open(addr)
                    return
                time.sleep(0.1)

        if launch:
            threading.Thread(target=open_when_ready, daemon=True).start()
        server.run(sockets=[sock])


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--get-model", action="store_true")
    mode.add_argument("--desktop", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if args.desktop:
        import asyncio

        from backend.desktop import run

        asyncio.run(run())
        return
    print("MAEST Head Lab", VERSION, flush=True)
    if args.get_model:
        fetch_model()
    elif args.check:
        check()
    elif os.name == "nt" and not args.no_browser and not args.port:
        subprocess.Popen([str(ROOT / "MAEST Head Lab.exe")], cwd=ROOT)
    else:
        serve(args.port, not args.no_browser)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\nОшибка · {type(e).__name__} · {e}", file=sys.stderr)
        if os.name == "nt":
            print(
                "Проверьте распаковку архива, права записи и Microsoft Visual C++ Redistributable x64. Подробности в README.md.",
                file=sys.stderr,
            )
        raise
