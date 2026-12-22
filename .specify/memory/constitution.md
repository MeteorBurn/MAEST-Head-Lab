# Project rules

1. Keep the 519 original outputs and frozen MAEST weights intact.
2. Use native 768-dimensional features after the existing head LayerNorm. Apply sigmoid to each block before averaging the scores.
3. Never treat an unknown annotation as a negative.
4. Report quality only on tracks held out from the measured head. Splits are random per track and ignore artists by the owner's decision, say so wherever metrics are explained.
5. Record model identity, label order, preprocessing and pooling. Verify round trips against fixed weights.
6. Use a local project. Training and library analysis require an explicit action.

See [AGENTS.md](../../AGENTS.md) and [contract](../../docs/contract.md).
