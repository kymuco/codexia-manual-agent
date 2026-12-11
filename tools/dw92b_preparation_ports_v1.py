"""Pure preparation and read-only repository adapters. No publication, execution
of candidate code, dispatch or semantic Work ownership. A read port is trusted.
"""
from dataclasses import dataclass
import ast
import base64
import hashlib
import re
import subprocess
from tools import dw89_program_v1 as j, dw92b_repository_profile_v1 as repo
from tools import dw89_short_protocol_v1 as science, dw89_short_runner_v1 as runner

from codexia_manual_agent.standalone_host.git_preparation import (
    MAX_FILE, MAX_SNAPSHOT, MAX_PROPOSAL, VERSION, sha, oid, hex40, check, plain, text,
    GitProfile, GhRead, file_record, snapshot, verify_snapshot, compile_patch, verify_patch,
)


def compile_protocol(predecessor,cycle,proposal):
    check(type(proposal) is dict and len(j.canonical(proposal).encode())<=MAX_PROPOSAL,'PROTOCOL_FIELDS')
    return science.compile_proposal(proposal,predecessor=predecessor,cycle=cycle)


def verify_protocol(predecessor,cycle,proposal,result):
    check(j.canonical(result)==j.canonical(compile_protocol(predecessor,cycle,proposal)),'PROTOCOL_CHANGED');return result


def score_trace(plan,trace,online):
    """Reuse DW8.9 scorer and online replay. Verify supplied data only: external
    run provenance, source authenticity and scientific validity are NOT proved.
    """
    science.check_plan(plan)
    verification=runner.verify_online(plan,trace,online)
    scored=science.score(plan,trace)
    body=dict(schema='codexia.dw92b.scored-trace.v1',protocol_sha256=plan['protocol_sha256'],trace_sha256=j.digest(trace),online_sha256=j.digest(online),score=scored,replay=verification,external_provenance_verified=False,execution_authorized=False,scientific_validity_verified=False)
    return dict(body,receipt_sha256=j.digest(body))


def verify_score(plan,trace,online,result):
    check(j.canonical(result)==j.canonical(score_trace(plan,trace,online)),'SCORE_RECEIPT_CHANGED');return result
