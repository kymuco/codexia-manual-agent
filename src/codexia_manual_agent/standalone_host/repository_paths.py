"""Conservative repository path policy shared by local and Git adapters.
Filename filtering is not a data-loss prevention boundary.
"""
from pathlib import PurePosixPath
import re
from codexia_manual_agent.standalone_host.program_authority import require


def relative_path(path):
    require(type(path) is str and 0 < len(path) <= 240 and '\\' not in path and ':' not in path, 'PATH_SCOPE')
    p = PurePosixPath(path)
    require(not p.is_absolute() and p.as_posix() == path and bool(p.parts) and all(re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', x) and not x.endswith('.') for x in p.parts), 'PATH_SCOPE')
    require(all(x.lower().split('.')[0] not in {'con','prn','aux','nul',*[f'com{i}' for i in range(1,10)],*[f'lpt{i}' for i in range(1,10)]} for x in p.parts), 'PATH_DEVICE')
    return p


# Conservative initial allowlist: source and documentation only. No credentials,
# hidden paths, dotenv, Git metadata, notebooks, or arbitrary configuration.
SUFFIXES={'.py','.md','.rst','.txt','.js','.ts','.jsx','.tsx','.html','.css'}
DENY={'auth','credential','credentials','secret','secrets','token','tokens','password','passwords','private','key','keys','env','config','settings','session','sessions','cookie','cookies'}


def allowed_path(relative):
    path=relative_path(relative)
    import re
    require(path.suffix.lower() in SUFFIXES and all(not x.startswith('.') and not (set(re.split(r'[^a-z0-9]+',x.lower())) & DENY) for x in path.parts),'REPOSITORY_PATH_NOT_ALLOWED')
    return path.as_posix()

