# MAEST Head Lab

Read [.specify/memory/constitution.md](.specify/memory/constitution.md), [specification](specs/001-head-lab/spec.md), [plan](specs/001-head-lab/plan.md), [tasks](specs/001-head-lab/tasks.md), [contract](docs/contract.md) and [verification](docs/verification.md).

- Keep original 519 weights, labels, score order and checkpoint hash unchanged. Use the native features described in the contract.
- Keep unknown labels masked. Splits are random per track, never ask the user for artists or groups. Preserve existing project data across changes.
- Audio is read in place. Never write next to the originals. `libs` holds unmodified third-party builds.
- Never start fitting or expensive training tests without explicit approval. Default pytest must not train. Never publish user audio, weights, caches or project databases.
- Run the offline suite and actual browser checks from [development.md](docs/development.md). Record OS, flags, fixtures and skipped checks honestly.
- The portable runtime is a generated build output. Keep code in the source tree. Do not edit vendor files.

