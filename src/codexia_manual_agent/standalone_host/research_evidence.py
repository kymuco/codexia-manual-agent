"""Bounded local projection of frozen DW89 archive and remote evidence formats.

No API calls, credential access, dispatch or authority. Historical deployment
source files remain unchanged for exact source verification.
"""
import hashlib
import io
import json
import stat
import zipfile

from codexia_manual_agent.standalone_host import research_science as c
from codexia_manual_agent.standalone_host import research_protocol as s
from codexia_manual_agent.standalone_host import research_preparation as runner
from codexia_manual_agent.standalone_host.research_identity import MAX_ZIP
from codexia_manual_agent.standalone_host.research_science import ContractError, require

MAX_TRACE_BYTES = 16_000_000
LIMITS={'trace.json':16_000_000,'online.json':128_000,'result.json':256_000,'manifest.json':16_000}
SOURCE_TREE = '7c9ff9b612393ac3d4c2cee751bae01d7bb296f140d86179c2bc2601c8707faa'

def strict_json(raw):
    def unique(pairs):
        value = {}
        for k, v in pairs:
            require(k not in value, 'DUPLICATE_KEY')
            value[k] = v
        return value
    def invalid(_):
        raise ContractError('NONFINITE_JSON')
    require(type(raw) is bytes and 0 < len(raw) <= MAX_TRACE_BYTES, 'TRACE_SIZE')
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=unique, parse_constant=invalid)
    except (ValueError, RecursionError) as exc:
        raise ContractError('INVALID_JSON') from exc



def raw_json(value): return c.canonical(value)+b'\n'

def parse_exact(raw):
    value=strict_json(raw)
    c.require(raw==raw_json(value),'NONCANONICAL_EVIDENCE')
    return value


def read_zip(raw):
    require(type(raw) is bytes and 0<len(raw)<=MAX_ZIP,'ARCHIVE_SIZE');out={}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries=z.infolist();require(len(entries)==len(LIMITS) and {x.filename for x in entries}==set(LIMITS),'ZIP_MEMBERS')
        for x in entries:
            require(not x.is_dir() and stat.S_IFMT(x.external_attr>>16) in (0,stat.S_IFREG) and not x.flag_bits&1 and x.compress_type in (0,8) and 0<x.file_size<=LIMITS[x.filename],'ZIP_ENTRY')
            with z.open(x) as f:b=f.read(LIMITS[x.filename]+1)
            require(len(b)==x.file_size,'ZIP_LENGTH');out[x.filename]=b
    return out


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def encode(value):
    return c.canonical(value) + b'\n'



def manifest(plan, trace, online, identity, result=None):
    verification = runner.verify_online(plan, trace, online)
    if result is None:
        result = s.score(plan, trace)
    files = {'trace.json': encode(trace), 'online.json': encode(online),
             'result.json': encode(result)}
    body = dict(schema='codexia.dw89.short-evidence.v1', identity=identity,
                protocol_sha256=plan['protocol_sha256'], frozen_source=c.FROZEN,
                source_tree_sha256=SOURCE_TREE, verification=verification,
                model_steps=49152, python='3.11.9', numpy='1.26.4',
                files={key: sha(raw) for key, raw in files.items()},
                execution_authorized=False, publication_authorized=False,
                scientific_validity_verified=False)
    files['manifest.json'] = encode(body)
    return files


