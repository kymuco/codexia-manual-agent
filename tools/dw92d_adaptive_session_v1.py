"""Adaptive Development v2 session binding. Only the accepted CWA native mode.
The existing Work, budget, native ledger and common Persistent Host own progress.
No direct CLI to bypass the common Host arm/slice protocol.
"""
from pathlib import Path
import time
from codexia_manual_agent.work_core import SqliteWorkStore
from tools import dw92b_adaptive_pack_v1 as p, dw92b_adaptive_host_v1 as host
from tools import dw92b_adaptive_ports_v1 as e, dw84_host_composition_v1 as h
from tools import dw89_program_v1 as j, dw85_standalone_driver_v1 as rt

from codexia_manual_agent.standalone_host.adaptive_development_session import SCHEMA, FIELDS, validate, create, load

