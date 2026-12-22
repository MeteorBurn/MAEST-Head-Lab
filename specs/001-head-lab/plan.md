# Implementation

The Windows executable hosts the original HTML, CSS and JavaScript in a private WebView2 control. The window uses a child Python process over standard input and output. FastAPI handles local ASGI requests without opening a socket. The separate browser test mode uses loopback. The backend stores references to selected files, metadata and separate run folders. It reads the originals in place, computes waveform peaks on demand and streams PCM ranges in memory. Legacy local audio remains readable. The frontend contains no example scores. The runtime loads Torch only for ML operations.

Library analysis runs in a background thread. One thread reads files, several decode, MAEST consumes them in order and writes one feature file per track. A training launch validates label coverage, snapshots annotations, analyses the missing labelled tracks and sends the cached features to the head pipeline. It measures a head on held-out tracks, fits the published head on every label and then scores the analysed tracks without an answer. The report is published after a validated export. Inference can use the original 519 classes with or without an additional head. There is no runtime dependency on DJTS. The FFmpeg and PyAV builds in `libs` were copied from it.

See [project guidance](../../AGENTS.md), [technical contract](../../docs/contract.md) and [operational handoff](../../HANDOFF.md).

