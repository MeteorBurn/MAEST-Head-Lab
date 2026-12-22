"""Pack source or portable Windows x64 ZIP from local, hash-pinned inputs."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "MAEST-Head-Lab-0.8.0"
LOCK = Path(__file__).with_name("windows-lock.json")
SOURCE_DIRS = (
    "backend",
    "desktop",
    "libs",
    "ml",
    "frontend",
    "docs",
    "specs",
    "tools",
    "tests",
    ".specify",
)
SOURCE_FILES = (
    "lab.py",
    "README.md",
    "README.ru.md",
    "LICENSE",
    ".gitattributes",
    "AGENTS.md",
    "HANDOFF.md",
    "requirements.txt",
    "requirements-dev.txt",
    "START.cmd",
    "CHECK.cmd",
    "GET-MODEL.cmd",
    ".gitignore",
)


def unpack(wheelhouse, root):
    for item in json.loads(LOCK.read_text("utf8")):
        file = next(
            (p / item["file"] for p in wheelhouse if (p / item["file"]).is_file()), None
        )
        if not file:
            raise FileNotFoundError(item["file"])
        with file.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
                raise ValueError(item["file"])
        with zipfile.ZipFile(file) as z:
            for name in z.namelist():
                if name.startswith(
                    ("torch/include/", "torch/share/cmake/", "torch/bin/")
                ) or name.endswith((".lib", ".pdb", ".exp")):
                    continue
                if name.startswith("setuptools/") and name.endswith(".exe"):
                    continue
                z.extract(name, root / item["target"])
    (root / "python312._pth").write_text(
        "python312.zip\n.\npkgs\nmlpkgs\n..\nimport site\n", encoding="ascii"
    )


def archive(out, runtime=None):
    with zipfile.ZipFile(
        out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as z:
        for name in SOURCE_FILES:
            z.write(ROOT / name, NAME + "/" + name)
        for sub in SOURCE_DIRS:
            for p in sorted((ROOT / sub).rglob("*")):
                if (
                    not p.is_file()
                    or "__pycache__" in p.parts
                    or p.suffix in {".pyc", ".log", ".tmp"}
                ):
                    continue
                z.write(p, NAME + "/" + p.relative_to(ROOT).as_posix())
        if runtime:
            z.write(runtime.parent / "MAEST Head Lab.exe", NAME + "/MAEST Head Lab.exe")
            for file in sorted((runtime.parent / "win-x64").iterdir()):
                z.write(file, NAME + "/win-x64/" + file.name)
            for file in sorted(runtime.rglob("*")):
                if file.is_file():
                    z.write(
                        file, NAME + "/runtime/" + file.relative_to(runtime).as_posix()
                    )
    with zipfile.ZipFile(out) as z:
        error = z.testzip()
        if error:
            raise ValueError(error)
    print(out, out.stat().st_size)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--inputs",
        type=Path,
        nargs="+",
        help="Local directories with embedded Python and wheels",
    )
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    opts = parser.parse_args()
    opts.out.mkdir(parents=True, exist_ok=True)
    archive(opts.out / (NAME + "-Source.zip"))
    if opts.inputs:
        with tempfile.TemporaryDirectory() as tmp:
            sdk = "microsoft.web.webview2.1.0.3537.50.nupkg"
            package = next((p / sdk for p in opts.inputs if (p / sdk).is_file()), None)
            if package is None:
                raise FileNotFoundError(sdk)
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(ROOT / "tools/build_desktop.py"),
                    str(package),
                    "--out",
                    tmp,
                ],
                check=True,
            )
            runtime = Path(tmp) / "runtime"
            unpack(opts.inputs, runtime)
            archive(opts.out / (NAME + "-Windows-x64.zip"), runtime)
