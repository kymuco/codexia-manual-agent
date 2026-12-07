"""DW6.4 guarded-advance adapter regression; no network or local project actions."""
from __future__ import annotations

from pathlib import Path

import pytest

from tools import dw6_unified_work_v1 as u
from tools import dw6_unified_armed_recover_v1 as r


def strict_advance(*, state, registry, client, store_path, requested, model,
                   reasoning_effort, reason):
    return {"status": "WORKER_CONTINUED_READBACK_VERIFIED"}


def extended_advance(*, state, registry, client, store_path, requested,
                     model, reasoning_effort, reason, supervisor_file, auth_file):
    return {"status": "WORKER_CONTINUED_READBACK_VERIFIED"}


def values():
    return dict(state={}, registry=None, client=None, store_path="store",
                requested="continue_worker", model="gpt-6",
                reasoning_effort="high", reason=None,
                supervisor_file="supervisor.py", auth_file="auth.json")


def test_legacy_dw6_advance_signature_omits_only_unsupported_transport_args():
    bound = u._governed_advance_kwargs(strict_advance, **values())
    assert set(bound) == (set(values()) - {"supervisor_file", "auth_file"})
    assert strict_advance(**bound)["status"] == "WORKER_CONTINUED_READBACK_VERIFIED"


def test_extended_dw6_advance_preserves_explicit_transport_args():
    bound = u._governed_advance_kwargs(extended_advance, **values())
    assert bound == values()
    assert extended_advance(**bound)["status"] == "WORKER_CONTINUED_READBACK_VERIFIED"


def test_variadic_advance_preserves_transport_args():
    def variadic(**kwargs):
        return kwargs
    assert variadic(**u._governed_advance_kwargs(variadic, **values())) == values()


def test_required_governed_arguments_are_never_dropped():
    args = values()
    args.pop("requested")
    with pytest.raises(TypeError):
        u._governed_advance_kwargs(strict_advance, **args)
    args = values()
    args["extra_unknown_safety_sensitive"] = "bad"
    with pytest.raises(TypeError):
        u._governed_advance_kwargs(strict_advance, **args)


def test_recovery_signature_failure_occurs_before_durable_claim(tmp_path, monkeypatch):
    # The proof is intentionally injected: exercise the signature guard's
    # ordering, not the unrelated GitHub/canonical-read proof construction.
    digest = "a" * 64
    proof = {"schema": r.CLAIM_SCHEMA, "grant_sha256": "b" * 64}
    monkeypatch.setattr(r, "inspect", lambda **kwargs: {
        "proof_sha256": digest, "proof": proof,
    })
    (tmp_path / "unified_work").mkdir()
    def incompatible(*, state, deliberately_required_unknown_parameter):
        raise AssertionError("must not send")
    with pytest.raises(r.ArmedRecoveryStop,
                       match="DW6_ADVANCE_SIGNATURE_INCOMPATIBLE_NO_SEND"):
        r.recover(directory=tmp_path, registry_path=Path("registry"),
                  store_path=Path("store"), auth_file=Path("auth"),
                  supervisor_file=Path("supervisor"),
                  model="gpt-6", effort="high",
                  confirm=lambda _: "RECOVER " + digest[:12],
                  advance_fn=incompatible)
    assert not r._claim_path(tmp_path).exists()
