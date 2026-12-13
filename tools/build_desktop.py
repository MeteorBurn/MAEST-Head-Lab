"""Build the x64 WinForms host using the Windows .NET Framework compiler."""

import argparse
import hashlib
import os
import shutil
import struct
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXE = "MAEST Head Lab.exe"
SDK = "microsoft.web.webview2.1.0.3537.50.nupkg"
DIGEST = "5ea526bbd728adda0da4d31219267e96460494a427e4894c4e09d9f320f4b9aa"
FILES = (
    "lib/net462/Microsoft.Web.WebView2.Core.dll",
    "lib/net462/Microsoft.Web.WebView2.WinForms.dll",
    "runtimes/win-x64/native/WebView2Loader.dll",
    "LICENSE.txt",
)


def icon():
    # The five waveform strokes from the existing MAEST Head Lab logo.
    pixels = bytearray()
    for y in range(63, -1, -1):
        for x in range(64):
            dx, dy = abs(x - 31.5), abs(y - 31.5)
            inside = max(0, dx - 17) ** 2 + max(0, dy - 17) ** 2 < 14**2
            bar = any(
                (x - 10 - 11 * i) ** 2 + max(0, dy - h) ** 2 < 9
                for i, h in enumerate((5, 12, 22, 10, 16))
            )
            pixels.extend((228, 219, 117, 255) if bar else (20, 19, 16, 255 * inside))
    image = struct.pack("<IIIHH6I", 40, 64, 128, 1, 32, 0, len(pixels), 0, 0, 0, 0)
    image += pixels + bytes(512)
    return (
        struct.pack("<HHH4BHHII", 0, 1, 1, 64, 64, 0, 0, 1, 32, len(image), 22) + image
    )


def build(package, out):
    if hashlib.sha256(package.read_bytes()).hexdigest() != DIGEST:
        raise ValueError(f"Expected the official {SDK}")
    compiler = (
        Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    )
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(package) as archive:
        stage = Path(tmp)
        libs = stage / "win-x64"
        libs.mkdir()
        for name in FILES:
            (libs / Path(name).name).write_bytes(archive.read(name))
        (stage / "app.ico").write_bytes(icon())
        subprocess.run(
            [
                str(compiler),
                "/nologo",
                "/target:winexe",
                "/platform:x64",
                "/optimize+",
                "/codepage:65001",
                "/r:System.Web.Extensions.dll",
                *(f"/r:{libs / Path(f).name}" for f in FILES[:2]),
                f"/resource:{ROOT / 'desktop/files.js'},files.js",
                f"/win32icon:{stage / 'app.ico'}",
                f"/out:{stage / EXE}",
                *map(str, sorted((ROOT / "desktop").glob("*.cs"))),
            ],
            check=True,
        )
        out.mkdir(parents=True, exist_ok=True)
        shutil.copytree(libs, out / "win-x64", dirs_exist_ok=True)
        shutil.copyfile(stage / EXE, out / EXE)
        print(out / EXE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("package", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT)
    args = parser.parse_args()
    build(args.package, args.out)
