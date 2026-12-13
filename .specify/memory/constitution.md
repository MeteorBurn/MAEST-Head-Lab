# Project rules

1. Keep the 519 original outputs and frozen MAEST weights intact.
2. Use native 768-dimensional features after the existing head LayerNorm. Apply sigmoid to each block before averaging the scores.
3. Never treat an unknown annotation as a negative.
4. No artist, release or duplicate group may cross dataset splits.
5. Record model identity, label order, preprocessing and pooling. Verify round trips against fixed weights.
6. Use a local project. Training requires an explicit action.

See [AGENTS.md](../../AGENTS.md) and [contract](../../docs/contract.md).

