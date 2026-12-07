"""Explicit, small read-only repository profile. No discovery, git writes or secrets lookup.
A trusted operator selects every file. Paths/hashes, not a whole-repository snapshot.
"""
from pathlib import Path
from tools import dw92b_capabilities_v1 as cap, dw92b_dynamic_work_v1 as p
from tools.dw89_program_v1 import require

# Conservative initial allowlist: source and documentation only. No credentials,
# hidden paths, dotenv, Git metadata, notebooks, or arbitrary configuration.
SUFFIXES={'.py','.md','.rst','.txt','.js','.ts','.jsx','.tsx','.html','.css'}
DENY={'auth','credential','credentials','secret','secrets','token','tokens','password','passwords','private','key','keys','env','config','settings','session','sessions','cookie','cookies'}


def allowed_path(relative):
    path=cap.relative_path(relative)
    import re
    require(path.suffix.lower() in SUFFIXES and all(not x.startswith('.') and not (set(re.split(r'[^a-z0-9]+',x.lower())) & DENY) for x in path.parts),'REPOSITORY_PATH_NOT_ALLOWED')
    return path.as_posix()


def pin(root,*,purpose,paths,kind='development',max_rounds=4):
    """Returns profile, not a grant; reads only explicit selected paths.
    Operator must inspect selected bytes for embedded sensitive data before
    authorizing external cognition. Filename filtering is not a DLP boundary.
    """
    root=Path(root).resolve(strict=True);require(root.is_dir(),'ROOT_REQUIRED')
    require(type(paths) in (tuple,list) and 1<=len(paths)<=4 and len({x.casefold() for x in paths if type(x) is str})==len(paths),'REPOSITORY_PATHS')
    specs=[]
    for i,relative in enumerate(paths):
        name=allowed_path(relative);data=cap.local_read(root,name)
        try:data.decode('utf-8',errors='strict')
        except UnicodeError:raise ValueError('REPOSITORY_NOT_UTF8') from None
        specs.append(cap.Spec.create(f'file{i+1}','read-text',dict(path=name,sha256=cap.sha_bytes(data))))
    return p.Profile(kind,purpose,tuple(specs),max_rounds)


def restore(manifest):
    require(type(manifest) is dict and type(manifest.get('specs')) is list,'REPOSITORY_MANIFEST')
    specs=[]
    paths=set()
    for i,s in enumerate(manifest['specs']):
        require(type(s) is dict and set(s)=={'key','operation','version','payload'} and s['operation']=='read-text' and s['version']==cap.VERSION,'REPOSITORY_SPEC')
        name=allowed_path(s['payload']['path']).casefold()
        require(name not in paths and s['key']==f'file{i+1}','REPOSITORY_SPEC_IDENTITY');paths.add(name)
        specs.append(cap.Spec.create(s['key'],s['operation'],s['payload']))
    profile=p.Profile(manifest['kind'],manifest['purpose'],tuple(specs),manifest['max_rounds'])
    require(profile.manifest==manifest,'REPOSITORY_MANIFEST_CHANGED')
    return profile
