# Implementation

The Windows executable hosts the original HTML, CSS and JavaScript in a private WebView2 control. The window uses a child Python process over standard input and output. FastAPI handles local ASGI requests without opening a socket. The separate browser test mode uses loopback. The backend stores references to selected files, metadata and separate run folders. It reads the originals in place, computes waveform peaks on demand and streams PCM ranges in memory. Legacy local audio remains readable. The frontend contains no example scores. The runtime loads Torch only for ML operations.

A launch validates group coverage, snapshots annotations, extracts native MAEST features in bounded transformer batches and sends them to the head pipeline. The report is published after a validated export. Inference can use the original 519 classes with or without an additional head. There is no dependency on DJTS.

See [project guidance](../../AGENTS.md), [technical contract](../../docs/contract.md) and [operational handoff](../../HANDOFF.md).

