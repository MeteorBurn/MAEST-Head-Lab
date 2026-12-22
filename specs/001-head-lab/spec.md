# Standalone MAEST Head Lab

Users import local audio, create several independent genres, annotate tracks with yes/no/unknown and save a group for each labelled example. One frozen MAEST feature extractor serves every genre. The additional head is portable as two files, with a separate report. The original model and its label order remain intact.

## Acceptance

- No artificial records or metrics on first launch. Keep references to original files without copying audio. Persist references and annotations across restarts. Support multi-file and folder selection, cancellation and closing during analysis.
- Whole groups must be disjoint across training, validation and test. Detect inadequate coverage before running extraction.
- Fit only after confirmation. Choose thresholds using validation data. Report test AP and F1 for the head and the mean-vector baseline.
- Support local playback, waveform, keyboard annotation, progress, old reports, model-only and model-plus-head inference, export and reattachment.
- Provide a CPU package and a diagnostic command. See [verification](../../docs/verification.md) for the boundary between verified and pending work.

