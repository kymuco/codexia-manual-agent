"""Offline migration checks; tests using real CWA require its installed distribution."""
import hashlib
import json
from types import SimpleNamespace

import pytest
from tools import dw92d_cwa_preflight_v1 as pre


def test_source_inspection_does_not_execute_or_include_literal_values(tmp_path):
    p = tmp_path / "http_probe.py"
    p.write_text('from chatgpt_web_adapter import BrowserlessHTTPClient\n'
                 'raise RuntimeError("not executed")\n'
                 'x = "PYTHONPATH=secret-source-path"\n'
                 'client.send("sensitive-prompt", verify_final_text=True)\n', encoding="utf-8")
    report = pre.inspect_source(p)
    assert report["sha256"] == hashlib.sha256(p.read_bytes()).hexdigest()
    assert report["calls"] == [{"line": 4, "call": "send", "keywords": ["verify_final_text"]}]
    assert report["path_reference_lines"] == [3]
    assert "sensitive-prompt" not in json.dumps(report)
    assert "secret-source-path" not in json.dumps(report)


@pytest.mark.parametrize("version,commit,url,reason", [
    ("0.4.1", pre.COMMIT, "https://github.com/kymuco/chatgpt-web-adapter.git", "VERSION"),
    (pre.VERSION, "wrong", "https://github.com/kymuco/chatgpt-web-adapter.git", "COMMIT"),
    (pre.VERSION, pre.COMMIT, "https://example.org/wrong.git", "SOURCE"),
])
def test_wrong_distribution_rejected_before_import(monkeypatch, version, commit, url, reason):
    dist = SimpleNamespace(version=version, read_text=lambda _: json.dumps({
        "url": url, "vcs_info": {"vcs": "git", "commit_id": commit}}))
    monkeypatch.setattr(pre.importlib.metadata, "distribution", lambda _: dist)
    monkeypatch.setattr(pre.importlib, "import_module", lambda _: pytest.fail("must not import"))
    with pytest.raises(ValueError, match=reason):
        pre.inspect_distribution()


def test_real_installed_contract():
    pytest.importorskip("chatgpt_web_adapter")
    assert pre.inspect_distribution()["version"] == "0.4.2"


@pytest.mark.parametrize("cid", [None, "chat"])
def test_bound_client_uses_unified_options_without_resend(cid):
    pytest.importorskip("chatgpt_web_adapter")
    from codexia_manual_agent.providers.cwa_durable_cognition import _BoundClient
    calls, saved = [], []
    def send(*args, **kwargs):
        calls.append(kwargs)
        kwargs["on_dispatch_identity"]({"conversation_id": cid, "user_message_id": "user", "parent_message_id": "parent", "temporary": False})
        raise TimeoutError("unknown result")
    handoff = object()
    bound = _BoundClient(SimpleNamespace(send=send), SimpleNamespace(save_identity=lambda h, i: saved.append((h, i))), handoff, cid)
    with pytest.raises(TimeoutError):
        bound.send("prompt", conversation=cid, temporary=False)
    assert len(calls) == len(saved) == 1
    assert calls[0]["verify_final_text"] is True
    assert calls[0]["reconcile_stalled_stream"] is (cid is not None)
    assert saved[0][0] is handoff
    with pytest.raises(ValueError, match="duplicate"):
        bound.send("prompt", verify_final_text=False)
    assert len(calls) == 1
