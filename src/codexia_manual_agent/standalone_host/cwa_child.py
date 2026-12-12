"""Internal CWA child entrypoint. No standalone authority or replay.

The installed RuntimeFactory reconstructs the exact reservation. Only a
previously admitted request with matching durable intent may send.
"""
import argparse
from pathlib import Path

from codexia_manual_agent.standalone_host import cwa_transport as u, program_authority as j
from codexia_manual_agent.standalone_host.runtime_factory import RuntimeFactory
from codexia_manual_agent.standalone_host.persistent_cognition import render_prompt


def add_child_parsers(sub):
    for action in ('send','_observe'):
        p=sub.add_parser(action);p.add_argument('--root',type=Path,required=True);p.add_argument('--request',required=True)
    p=sub.add_parser('latest');p.add_argument('--auth-file',required=True);p.add_argument('--chat',required=True)


def execute(a,*,bind,client_for=None,confirm=None,canonical=None):
    """Shared child command implementation. Injection is trusted local code."""
    client_for=u.client_for if client_for is None else client_for
    if a.action=='latest':
        if canonical is None:
            from chatgpt_web_adapter.response_integrity import canonical_turn_text as canonical
        value=u.settings(a.auth_file);client=client_for(value)
        anchor,text=u.latest_from_payload(client._get_conversation_payload(a.chat),a.chat,canonical)
        return dict(anchor=anchor,text=text)
    j.require(a.action in ('send','_observe'),'UNIFIED_CHILD_ACTION')
    s,store,pending,grant,ledger,intent=bind(a.root,a.request,active=a.action=='send')
    path=u.record_path(store,a.request);j.require(u.read_sealed(path/'intent.json')==intent,'UNIFIED_INTENT_CHANGED')
    client=client_for(s['scope']['transport'],timeout=120 if a.action=='send' else 30)
    if confirm is None:
        from chatgpt_web_adapter.direct_stream_reconciliation import confirmed_answer as confirm
    if a.action=='_observe':
        j.require(ledger.read_outcome(pending) is None,'UNIFIED_USE_LOCAL_RECONCILE')
        u.observe(client,grant,render_prompt(pending.request),path,intent,confirm=confirm);return None
    def guard():
        _,_,current,exact,_,bound=bind(a.root,a.request,active=True)
        j.require(current==pending and exact==grant and bound==intent,'UNIFIED_FRONTIER_CHANGED')
    u.perform(client,grant,render_prompt(pending.request),path,intent,guard=guard,confirm=confirm)
    return None


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='action',required=True)
    add_child_parsers(sub)
    p=sub.add_parser('bootstrap');p.add_argument('--root',type=Path,required=True);p.add_argument('--lane',choices=('worker','controller'),required=True)
    p=sub.add_parser('semantic');p.add_argument('--root',type=Path,required=True)
    a=parser.parse_args(argv)
    if a.action=='semantic':
        from codexia_manual_agent.standalone_host.semantic_discovery import child
        child(a.root);return
    if a.action=='bootstrap':
        from codexia_manual_agent.standalone_host.chat_provisioning import bootstrap
        bootstrap(a.root,a.lane);return
    result=execute(a,bind=RuntimeFactory().request_binding)
    if result is not None:print(j.canonical(result),flush=True)


if __name__=='__main__':main()
