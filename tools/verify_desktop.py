"""Windows only. Run the built desktop form on generated test data, never fit."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def verify(tmp, checkpoint):
    import numpy as np
    import soundfile as sf
    import torch

    import lab
    from ml.head import CustomHead
    from ml.pipeline import write_head

    framework = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319"
    exe = tmp / "VerifyDesktop.exe"
    for dll in (ROOT / "win-x64").glob("Microsoft.*.dll"):
        shutil.copyfile(dll, tmp / dll.name)
    subprocess.run(
        [
            str(framework / "csc.exe"),
            "/nologo",
            "/codepage:65001",
            "/platform:x64",
            "/r:System.Web.Extensions.dll",
            *(f"/r:{dll}" for dll in tmp.glob("Microsoft.*.dll")),
            *(
                f"/r:{framework}/WPF/{dll}.dll"
                for dll in ("UIAutomationClient", "UIAutomationTypes", "WindowsBase")
            ),
            f"/out:{exe}",
            str(ROOT / "tools/VerifyDesktop.cs"),
        ],
        check=True,
    )
    x = np.zeros(16000 * 42, dtype="float32")
    x[1111::16057] = 0.1
    sf.write(tmp / "Artist - Pulse.wav", x, 16000)
    head = CustomHead(2).eval()
    with torch.no_grad():
        head.weight.zero_()
        head.bias.zero_()
    write_head(tmp / "head", head, ["A", "B"], lab.SHA, [0.3, 0.7])
    with zipfile.ZipFile(tmp / "head.zip", "w") as output:
        for path in (tmp / "head").iterdir():
            output.write(path, path.name)
    env = dict(
        os.environ,
        HEADLAB_DB=str(tmp / "lab.sqlite"),
        HEADLAB_MODEL=str(checkpoint or tmp / "absent.ckpt"),
        HEADLAB_ALLOW_TEST_TRAINING="0",
    )
    (tmp / "desktop-test.marker").touch()
    for mode in ("start", "restart"):
        subprocess.run([exe, mode], cwd=ROOT, env=env, check=True, timeout=285)
    with (
        zipfile.ZipFile(tmp / "head.zip") as expected,
        zipfile.ZipFile(tmp / "roundtrip.zip") as actual,
    ):
        assert sorted(actual.namelist()) == sorted(expected.namelist())
        assert all(actual.read(k) == expected.read(k) for k in expected.namelist())
    backup = json.loads((tmp / "backup.json").read_text("utf-8"))
    assert list(backup["notes"].values()) == ["Сохранить при выходе"]
    print("PASS desktop restart, annotation backup and ZIP round trip")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--screenshots", type=Path)
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="headlab-desktop-") as folder:
        try:
            verify(Path(folder), opts.checkpoint)
        finally:
            if opts.screenshots:
                opts.screenshots.mkdir(exist_ok=True, parents=True)
                for image in Path(folder).glob("*.png"):
                    shutil.copyfile(image, opts.screenshots / image.name)
            # Let the isolated runtime release its files, including on test failure.
            time.sleep(3)
