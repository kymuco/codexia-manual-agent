"""Read-only DW9.2D.1 preflight. No client construction or live effects."""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib
import importlib.metadata
import inspect
import json
from pathlib import Path

VERSION = "0.4.2"
COMMIT = "a99e6df6317651649e6b3cad601c6ea4ec8604f6"
SUPERVISOR_SHA = "7828999b2df59869a457ecf4e6f2689caeed864cd6565c93c92a9652d4d5e2d8"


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


def inspect_source(path):
    """Report only source hashes and syntactic references, not literal values."""
    raw = Path(path).read_bytes()
    tree = ast.parse(raw, filename=Path(path).name)
    imports = []
    calls = []
    path_refs = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""])
            if any(n.startswith("chatgpt_web_adapter") or n == "http_probe" for n in names):
                imports.append({"line": node.lineno, "modules": names})
        if isinstance(node, ast.Call):
            name = (node.func.attr if isinstance(node.func, ast.Attribute) else
                    node.func.id if isinstance(node.func, ast.Name) else "")
            if name in {"send", "send_to_conversation", "get_messages", "get_status", "confirmed_answer",
                        "BrowserlessHTTPClient", "attach_conversation", "Popen", "run", "start_sender"}:
                calls.append({"line": node.lineno, "call": name, "keywords": [k.arg or "**kwargs" for k in node.keywords]})
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and (
                "PYTHONPATH" in node.value or "chatgpt-web-adapter" in node.value.lower()):
            path_refs.append(node.lineno)
    return {"file": Path(path).name, "sha256": hashlib.sha256(raw).hexdigest(),
            "imports": sorted(imports, key=lambda x: x["line"]),
            "calls": sorted(calls, key=lambda x: x["line"]), "path_reference_lines": sorted(set(path_refs))}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--supervisor-file", required=True, type=Path)
    a = p.parse_args()
    supervisor = a.supervisor_file.resolve(strict=True)
    require(supervisor.name == "chat_turn_supervisor.py", "SUPERVISOR_NAME")
    source = inspect_source(supervisor)
    require(source["sha256"] == SUPERVISOR_SHA, "SUPERVISOR_HASH_CHANGED")
    probe = inspect_source(supervisor.with_name("http_probe.py"))
    result = {"schema": "codexia.dw92d.cwa-preflight.v1", "cwa": inspect_distribution(),
              "supervisor": source, "http_probe": probe, "supervisor_compatibility_verified": False,
              "live_execution_authorized": False, "model_sends": 0, "github_writes": 0}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    print("DW92D_CWA042_STATIC_PREFLIGHT_PASS")


if __name__ == "__main__":
    main()
