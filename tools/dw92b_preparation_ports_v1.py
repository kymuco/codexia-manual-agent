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


from codexia_manual_agent.standalone_host.research_preparation import (
    compile_protocol, verify_protocol, score_trace, verify_score,
)
