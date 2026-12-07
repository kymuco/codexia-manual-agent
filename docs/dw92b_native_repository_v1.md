# DW9.2B.2 — native dynamic cognition and explicit repository pins

Status: bounded integration, not live acceptance. DW9.2A and DW9.2B.1 remain unchanged.

## Composition

`dw92b_native_host_v1.NativeHost` binds the existing dynamic Pack to the existing `PersistentCognitionPort` and single-turn authority. It reuses the original dynamic capability host, role materialization, canonical evidence, completion and WorkStore. The finite driver has no semantic decisions; the Pack derives the next stage from canonical history. A single owner is required, as before. The injected transport must supply verified responses and exact current anchors. This package does not call a provider or implement a standalone live CLI.

A parent reservation binds the exact SingleTurnGrant digest, sends, and either cycles (new plan) or repairs (format repair). It is not a provider receipt. The native ledger owns the actual verified response. On subsequent roles the host reconstructs prior grants, costs and responses from canonical role history and checks the native receipts to derive chat anchors. The current request, canonical frontier and current anchor are checked before send. Unknown outcomes, existing pre-handoff reservations and missing native receipts block instead of replay. The latter is deliberately conservative; reconciliation from Supervisor journal is not implemented. Recovery of existing verified native or capability receipts does not create authority. Completion revokes the parent grant. Revocation cannot undo an in-flight effect.

`dw92b_repository_profile_v1.pin` produces a profile from 1–4 explicitly selected relative source/document paths, UTF-8, <=4096 bytes each; only hashes and paths are pinned, not a Git tree or commit. The trusted operator must inspect selected bytes before external disclosure; suffix/name filtering does not identify embedded secrets. Local filesystem is trusted; no OS sandbox, no protection against concurrent hostile replacement. `restore` reconstructs the exact manifest, without re-pinning a changed file. Read-only actions retain the existing size/path/hash checks. No automatic directory walk, shell, git publication or remote dispatch. A failed read is a known failed capability, not an unknown effect.

Example (local trusted caller, no network):

```python
from tools.dw92b_repository_profile_v1 import pin, restore
profile = pin(repo_root, purpose='Review selected public modules',
              paths=['src/example.py'], max_rounds=2)
assert restore(profile.manifest) == profile
```

`config_for` and `NativeHost.admit_native` require the exact pinned Work/Pack/profile/root, transport scope, approval digest, budget and expiry. The model cannot alter them. Native transport testing uses an injected deterministic transport, not actual ChatGPT. The profile goal remains independently verified and reviewed coverage, not bug detection, code changes, repository-wide correctness or a substantive report. No new dynamic semantic repair for failed capabilities, no continuation from Attention, no GitHub or research adapter in this increment.

## Acceptance

13 new tests passed in three groups under Python 3.13.5/Linux (4+6+3). Tests cover one/two rounds, corrected malformed response, rejected-plan continuation, stable Work ID, exact native handoff, budget accounting and terminal revocation, reopening, native and capability receipt recovery, unknown send, binding mismatch, changed anchor, repair budget, explicit repository path and manifest validation, changed file, and parent reservation crash before native admission. No real model sends or network effects. Windows and combined targeted regression remain unverified in this package.
