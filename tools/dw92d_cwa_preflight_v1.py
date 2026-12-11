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

from codexia_manual_agent.standalone_host.cwa_preflight import VERSION, COMMIT, require, inspect_distribution

SUPERVISOR_SHA = "7828999b2df59869a457ecf4e6f2689caeed864cd6565c93c92a9652d4d5e2d8"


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
