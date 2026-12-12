# Autonomous Execution — isolated test feedback

Reuse v8 virtual workspace and project dialogue. Introduce v9 only when
the operator explicitly configures an already installed trusted Linux Python
container image by immutable image ID. No install/pull or fallback to host
Python. Model chooses unittest/pytest, target and baseline/candidate; test
execution may interleave with any edits. Use exact tracked Git bytes, overlay,
a bounded snapshot, explicit omissions and content hashes. No credentials,
host mounts, network, arbitrary shell, or model-chosen image. Docker isolation
is conditional on trusted local daemon/image/runtime, not a security proof.
Runplane process control is not by itself a sandbox; no Runplane integration
claimed. A future Runplane sandbox provider can replace this adapter.

Persist exact run intent and claim before start; store bounded process outcome;
replay returns the saved outcome, unknown outcome never reruns automatically.
Return actual exit status, output/truncation and candidate identity, not a
semantic pass verdict. A later mutation invalidates exact-candidate association.
Baseline and candidate can be compared, but candidate-authored tests are not
independent evidence. Preserve v8 prompts/identity and ordinary delegate.
No GitHub writes or completion claims. New route via optional --runner-image.
No new per-action human permission. Resource limits are operational, not an
imposed development sequence. Live Docker/Windows and CWA acceptance separate.
