# MAEST Head Lab 0.8.0

Start with [README.md](README.md). For changes follow [AGENTS.md](AGENTS.md). [Test record](docs/verification.md) and [model contract](docs/contract.md) describe the verified paths.

## Ready for local validation

Open `MAEST Head Lab.exe` on Windows. The native window hosts the original interface in a private WebView2 profile. The Python worker communicates over pipes and uses the existing SQLite project. Existing v0.6 data can be copied into a new installation before start. The Windows CPU release has its own Python runtime. The official weights are fetched by a separate command. A `.venv` with CUDA packages from `requirements.txt` takes precedence over the bundled runtime. No production database, recordings, secrets or trained head are included.

## Local Windows verification

Version 0.8 was checked in `.venv` with Torch 2.11.0+cu130 on an RTX 3090. The portable CPU archive passed diagnostics and a pipe session with import, analysis and recognition. For 0.7 the embedded Windows CPU runtime passed diagnostics, the offline suite without fitting, the desktop form tests and separate Chromium checks with temporary SQLite projects. A verified local copy of the official checkpoint is in `data/models` on this installation. The build script excludes `data` from archives. See [verification](docs/verification.md) for the signals and limits of these checks.

Physical audio output and trained classifier quality remain untested. Run training only after approval and suitable coverage.

