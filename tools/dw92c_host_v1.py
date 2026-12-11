"""Persistent local host for explicitly armed reviewed-draft sessions.
Serial bounded slices. Service records are operational fences, not Work state.
No automatic grant renewal, ambiguous resend, or child-process cancellation.
"""
import argparse
import json
from pathlib import Path
import time
from tools import dw92c_registry_v1 as r, dw92b_execution_cli_v1 as dev
from tools import dw89_program_v1 as j, dw85_standalone_driver_v1 as rt

from codexia_manual_agent.standalone_host.persistent_host import (
    PersistentHost, SCHEMA, SLICE, MAX_SLICES, sealed, read, directory, binding, history,
)

from codexia_manual_agent.standalone_host.runtime_factory import RuntimeFactory


def runtime(root,*,admit=False,approved=None,recovery_only=False):
    from tools import dw92d_native_transport_v1 as unified
    factory=RuntimeFactory(transport_factory=dev.native.transport_for,
                           saved_turn_reader=unified.recover_saved)
    return factory(root,admit=admit,approved=approved,recovery_only=recovery_only)


def _service():
    # Resolve trusted compatibility adapters at invocation, including test seams.
    return PersistentHost(r,runtime,write_record=rt.write_new,owner_lock=rt.owner)


def load_arm(registry,wid):return _service().load_arm(registry,wid)


def arm(registry,wid,approval):return _service().arm(registry,wid,approval)


def tick(registry,wid,*,steps=8):return _service().tick(registry,wid,steps=steps)


def reconcile(registry,wid,approval,*,previous_owner_stopped=False):
    return _service().reconcile(registry,wid,approval,previous_owner_stopped=previous_owner_stopped)


def enrolled(registry):return _service().enrolled(registry)


def inspect(registry):return _service().inspect(registry)


def sweep(registry,*,steps=8):return _service().sweep(registry,steps=steps)


def serve(registry,*,sweeps=120,poll_seconds=5,steps=8,emit=print,sleep=time.sleep):
    return _service().serve(registry,sweeps=sweeps,poll_seconds=poll_seconds,steps=steps,emit=emit,sleep=sleep)


def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('action',choices=('arm','tick','sweep','serve','reconcile','status'));a.add_argument('--registry',type=Path,required=True);a.add_argument('--work');a.add_argument('--session-sha256');a.add_argument('--intent-sha256');a.add_argument('--previous-owner-stopped',action='store_true');a.add_argument('--steps',type=int,default=8);a.add_argument('--sweeps',type=int,default=120);a.add_argument('--poll-seconds',type=int,default=5);x=a.parse_args(argv)
    emit=lambda v:print(json.dumps(v,ensure_ascii=False),flush=True)
    if x.action=='arm':
        rec=r.entry(x.registry,x.work);s,*_=r.load_session(rec['root']);j.require(x.session_sha256==rec['session_sha256'],'HOST_EXACT_FRESH_APPROVAL')
        print(json.dumps(s,ensure_ascii=False,indent=2),flush=True);print('WARNING: up to two bounded remote experiments on pinned DW89 infrastructure; review scope and budget.' if rec['kind']=='reviewed-research' else 'WARNING: candidate code can run in CI. Isolated public repository only; no merge. Review the scope before approval.',flush=True)
        challenge='START '+x.session_sha256;j.require(input('Type '+challenge+': ').strip()==challenge,'START_DECLINED');emit(arm(x.registry,x.work,x.session_sha256))
    elif x.action=='status':emit(inspect(x.registry))
    elif x.action=='tick':emit(tick(x.registry,x.work,steps=x.steps))
    elif x.action=='sweep':emit(sweep(x.registry,steps=x.steps))
    elif x.action=='reconcile':emit(reconcile(x.registry,x.work,x.intent_sha256,previous_owner_stopped=x.previous_owner_stopped))
    else:serve(x.registry,sweeps=x.sweeps,poll_seconds=x.poll_seconds,steps=x.steps,emit=emit)


if __name__=='__main__':main()
