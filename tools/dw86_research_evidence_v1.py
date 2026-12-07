"""DW8.6.4A: domain-independent, immutable input for evidence validation.
A validation result is evidence, never execution or completion authority.
"""
from dataclasses import dataclass
from typing import Protocol
import hashlib
import json
import re


class EvidenceError(ValueError):
    pass


def require(ok, reason):
    if not ok:
        raise EvidenceError(reason)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def digest(value):
    return sha(canonical(value).encode('utf-8'))


def hexstr(value, length):
    return type(value) is str and re.fullmatch('[0-9a-f]{'+str(length)+'}', value) is not None


def strict_json(raw, limit):
    require(type(raw) is bytes and 0 < len(raw) <= limit, 'JSON_SIZE_OR_TYPE')
    def pairs(items):
        out = {}
        for k, v in items:
            require(k not in out, 'DUPLICATE_JSON_KEY')
            out[k] = v
        return out
    def invalid(_):
        raise EvidenceError('NONFINITE_JSON_CONSTANT')
    try:
        obj = json.loads(raw.decode('utf-8'), object_pairs_hook=pairs, parse_constant=invalid)
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, EvidenceError):
            raise
        raise EvidenceError('INVALID_JSON') from exc
    require(type(obj) is dict, 'JSON_OBJECT_REQUIRED')
    return obj


@dataclass(frozen=True)
class ReportInput:
    """Expected identities come from a trusted caller, not the report itself."""
    mode: str
    run_id: int
    run_attempt: int
    report_sha256: str
    raw: bytes

    def __post_init__(self):
        require(type(self.mode) is str and 0 < len(self.mode) <= 64, 'MODE_INVALID')
        require(type(self.run_id) is int and self.run_id > 0 and type(self.run_attempt) is int and self.run_attempt > 0, 'RUN_IDENTITY_INVALID')
        require(hexstr(self.report_sha256, 64) and type(self.raw) is bytes and 0 < len(self.raw) <= 8192 and sha(self.raw) == self.report_sha256, 'REPORT_BYTES_CHANGED')


class DomainValidator(Protocol):
    """A domain plugin may accept a different scope; no implicit registration."""
    validator_id: str
    def validate(self, reports: tuple[ReportInput, ...]) -> dict: ...
