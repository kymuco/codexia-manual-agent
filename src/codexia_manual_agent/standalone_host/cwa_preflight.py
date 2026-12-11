"""Verify the exact supported installed CWA distribution without live effects."""
from __future__ import annotations

import importlib
import importlib.metadata
import inspect
import json
from pathlib import Path

VERSION = "0.4.2"
COMMIT = "a99e6df6317651649e6b3cad601c6ea4ec8604f6"

def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def inspect_distribution():
    dist = importlib.metadata.distribution("chatgpt-web-adapter")
    require(dist.version == VERSION, "CWA_VERSION_MISMATCH")
    direct = json.loads(dist.read_text("direct_url.json") or "{}")
    vcs = direct.get("vcs_info") or {}
    require(vcs.get("vcs") == "git" and vcs.get("commit_id") == COMMIT,
            "CWA_COMMIT_MISMATCH")
    require(direct.get("url") == "https://github.com/kymuco/chatgpt-web-adapter.git",
            "CWA_SOURCE_MISMATCH")
    for name in ("chatgpt_web_adapter", "chatgpt_web_adapter.browserless_http",
                 "chatgpt_web_adapter.direct_stream_reconciliation",
                 "chatgpt_web_adapter.response_integrity"):
        module = importlib.import_module(name)
        file = name.replace(".", "/") + ("/__init__.py" if name == "chatgpt_web_adapter" else ".py")
        require(Path(module.__file__).resolve() == Path(dist.locate_file(file)).resolve(),
                "CWA_MIXED_SOURCE_IMPORT:" + name)
    from chatgpt_web_adapter import BrowserlessHTTPClient
    from chatgpt_web_adapter.direct_stream_reconciliation import confirmed_answer
    params = inspect.signature(BrowserlessHTTPClient.send).parameters
    require(all(x in params for x in ("on_dispatch_identity", "verify_final_text", "reconcile_stalled_stream")),
            "CWA_SEND_CONTRACT_MISMATCH")
    params = inspect.signature(confirmed_answer).parameters
    require(all(x in params and params[x].kind == inspect.Parameter.KEYWORD_ONLY
                for x in ("conversation_id", "user_message_id", "parent_message_id")),
            "CWA_READBACK_CONTRACT_MISMATCH")
    return {"version": VERSION, "commit": COMMIT, "import_origin": str(Path(inspect.getfile(BrowserlessHTTPClient)).resolve()),
            "dispatch_hook": True, "strict_final_text": True, "stalled_reconciliation_available": True}


