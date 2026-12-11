"""Trusted development effect adapter. No semantic Work ownership.
Only new isolated draft branches; no force, merge, workflow edits or reruns.
A failed or interrupted write is never retried by this adapter.
"""
import base64
import json
import re
import subprocess
import time
from tools import dw92b_execution_ports_v1 as prior
from urllib.parse import urlencode
from tools import dw92b_preparation_ports_v1 as p, dw89_program_v1 as j

from codexia_manual_agent.standalone_host.adaptive_development_ports import (
    Profile, slot_for, branch_for, pr_projection, validate_post, GhApi,
    Port, verify_publication, verify_ci, passed, repairable, verify_write_checkpoints,
)

check=j.require
