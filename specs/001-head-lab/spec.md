# Standalone MAEST Head Lab

Users import local audio, create several independent genres, annotate tracks with yes/no/unknown, train a head and listen to the candidates it finds in the rest of the collection. New answers feed the next training round. One frozen MAEST feature extractor serves every genre. The additional head is portable as two files, with a separate report. The original model and its label order remain intact.

## Acceptance

- No artificial records or metrics on first launch. Keep references to original files without copying audio. Persist references and annotations across restarts. Support multi-file and folder selection, cancellation and closing during analysis.
- Analyse the whole collection or a given number of tracks once, on CPU or CUDA, with progress, cancellation and resume. One unreadable file must not stop the rest.
- Hold out random tracks for thresholds and metrics, at least one per answer and genre. Detect inadequate coverage before running extraction. Fit the published head on every label.
- Rank analysed tracks without an answer per genre, by score or by distance to the threshold. Never list answered tracks. Show how many positive answers of the head the user confirmed.
- Fit only after confirmation. Choose thresholds using validation data. Report test AP and F1 for the head and the mean-vector baseline.
- Support local playback, waveform, keyboard annotation, progress, old reports, model-only and model-plus-head inference, export and reattachment.
- Offer the interface, help and messages in Russian and English, chosen in the project settings.
- Provide a CPU package, a CUDA environment and a diagnostic command. See [verification](../../docs/verification.md) for the boundary between verified and pending work.

