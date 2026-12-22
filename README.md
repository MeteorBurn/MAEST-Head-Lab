# MAEST Head Lab 0.8.0

[Русский](README.ru.md)

Label your tracks and train one portable head for several genres of your own. The base MAEST Discogs-519 stays unchanged. The interface comes in Russian and English, and data is stored in SQLite next to the app.

You work in rounds. MAEST analyses your collection once. You mark which tracks fit a genre and train a head. The app finds similar tracks among the rest. You listen to the candidates, correct mistakes and train again.

Press **F1** for the built-in help. It covers every step below in more detail.

## Start on Windows 10 or 11 x64

1. Download `MAEST-Head-Lab-0.8.0-Windows-x64.zip` from [Releases](https://github.com/MeteorBurn/MAEST-Head-Lab/releases/latest) and extract **all** of it to a folder you can write to, for example `D:\Lab`.
2. Double-click **MAEST Head Lab.exe**. The file is not signed, so Windows SmartScreen may show a warning on the first start.
3. To switch to English, open **Настройки** (Settings) at the bottom of the menu, set **Язык интерфейса** to **English** and press **Сохранить**. The page reloads in English.
4. Recognition and training need `data/models/discogs-maest-30s-pw-129e-519l-swa.ckpt`. If it is missing, run `GET-MODEL.cmd`. It downloads the official weights, about 329 MiB, from GitHub and verifies their SHA-256.
5. Run `CHECK.cmd` for diagnostics. It does not start training.

The app needs .NET Framework 4.8 and the Microsoft Edge WebView2 Runtime.

### NVIDIA GPU

A GPU is many times faster. An RTX 3090 takes about 0.5 seconds per track, an i9-10900K about 15 seconds. The portable build targets the CPU. For a GPU, create an environment on Python 3.12 x64 in the app folder

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

PyTorch with CUDA takes about 3 GB. The app prefers `.venv` over `runtime`. Choose the **CUDA** device in Settings.

## Teach the app a genre

1. In **Genres** create one or more genres.
2. Press **Add tracks** or **Add folder**. WAV, FLAC, AIFF, OGG, MP3 and M4A files up to 512 MiB are supported. The app stores the path and never copies or changes the music.
3. In **Labelling** answer “Yes” or “No”. Leave “?” if you are unsure, training skips it. Each genre needs at least three “Yes” and three “No” answers.
4. In **Training** press **Train head**. The app first holds out about 30% of the labels to choose thresholds and measure quality. The final head is then trained on all labels.
5. In **Candidates** analyse all tracks or a given number. You can stop at any time, finished tracks are saved.
6. Listen to the candidates and answer right in the list. **Most similar** helps you find music, **Uncertain** teaches the model the most.
7. Train again. No new analysis is needed, not even for a new genre.
8. In **Head export** download a ZIP with `custom-head.safetensors` and `custom-head.json`. It holds all your genres and no audio.

A track can fit several genres. “Yes” for one genre never means “No” for another.

Metrics come from randomly held-out tracks. These may include other works by artists used in training, so results on new music are usually lower. Rely on the share of candidates you confirm.

## Data

- `data/lab.sqlite` holds genres, labels, notes, candidate scores and settings.
- `data/links` holds paths to the originals. `data/features` holds analysis results, about 75 KB per track, separately for CPU and CUDA.
- `data/runs` holds trained heads and reports.
- Before you move a project, use **Settings → Advanced → Prepare transfer** while the originals are available. Then close the app and copy the whole `data` folder.

Files that libsndfile cannot open go through FFmpeg, which skips damaged parts. If that fails too, the track is listed in Candidates and the analysis continues.

## Development

Technical documents are in Russian: [build and checks](docs/development.md) · [technical contract](docs/contract.md) · [verification record](docs/verification.md). Project rules are in [AGENTS.md](AGENTS.md).

The app opens no browser and listens on no network port.

## License

The project code is licensed under the [GNU AGPL 3.0](LICENSE), like the `maest-infer` library that runs MAEST. The MAEST weights are not part of this repository and are downloaded separately under their authors' terms. Licenses of FFmpeg and PyAV are in [libs/ffmpeg/licenses](libs/ffmpeg/licenses), those of the font and icons in [frontend/NOTICES.txt](frontend/NOTICES.txt).
