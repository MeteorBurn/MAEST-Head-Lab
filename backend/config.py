"""Paths and public constants shared by the launcher and workers. See ../AGENTS.md."""

import locale
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = Path(os.getenv("HEADLAB_DB", ROOT / "data" / "lab.sqlite")).expanduser().resolve()
ARCH = "discogs-maest-30s-pw-129e-519l"
FILENAME = ARCH + "-swa.ckpt"
URL = "https://github.com/palonso/MAEST/releases/download/v0.0.0-beta/" + FILENAME
# maest-infer 0.2.0, data/checkpoints.json, verified against the release bytes.
SHA = "d6044e642b6ae295ee1164cc52b33ac663e247f03b4b100a0af1a5edfab18cdb"
MODEL_SIZE = 344878270
MODEL = (
    Path(os.getenv("HEADLAB_MODEL", DB.parent / "models" / FILENAME))
    .expanduser()
    .resolve()
)
VERSION = "0.8.0"


def system_language():
    if os.name == "nt":
        import ctypes

        # The language of Windows itself, not of regional formats. 0x19 is Russian.
        code = ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF
        return "ru" if code == 0x19 else "en"
    return "ru" if (locale.getlocale()[0] or "").lower().startswith("ru") else "en"


# Used until the project settings store a choice. Tests fix it with the variable.
LANGUAGE = os.getenv("HEADLAB_LANGUAGE") or system_language()
