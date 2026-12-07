"""Pinned local Git source + disposable, network-disabled container verification.
The operator controls repository, image and argv; model output is never a command.
Docker isolation is not a proof against vulnerabilities in the daemon/kernel.
"""
import fnmatch
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tempfile
import threading
import time
from uuid import uuid4
from tools import dw89_program_v1 as j, dw92b_preparation_ports_v1 as prep
from tools import dw85_standalone_driver_v1 as rt

PAGE=120
READ_BYTES=24000
OUTPUT_BYTES=16000


def safe_name(p):
    j.require(type(p) is str and 0<len(p)<=512 and not any(c in p for c in '\\:\x00<>"|?*') and all(ord(c)>=32 for c in p),'PROJECT_FILE_PATH')
    q=PurePosixPath(p)
    j.require(not q.is_absolute() and q.as_posix()==p and all(x not in ('','.','..') and not x.endswith((' ','.')) and x.lower()!='.git' and not re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?',x) for x in q.parts),'PROJECT_FILE_PATH')
    return p


def allowed(p,patterns):
    try:safe_name(p)
    except (j.Blocked,ValueError):return False
    # No fixed language allowlist. Explicit patterns define source authority.
    parts=PurePosixPath(p).parts
    if any(x.lower().startswith('.env') or x.lower() in ('.ssh','.aws','.gnupg','auth_data.json','credentials.json','id_rsa','id_ed25519') or x.lower().endswith(('.pem','.pfx','.p12','.key')) for x in parts):return False
    return any(fnmatch.fnmatchcase(p,x) for x in patterns)


def patterns(xs):
    j.require(type(xs) is list and xs and len(xs)==len(set(xs)) and all(type(x) is str and x and len(x)<=512 and not x.startswith('/') and '\\' not in x and ':' not in x and '..' not in x.split('/') and '\x00' not in x for x in xs),'PROJECT_PATTERNS')
    return xs


def git_env():
    # Do not inherit Git object-store/config overrides or credential helpers.
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_')}
    env.update(GIT_NO_REPLACE_OBJECTS='1',GIT_OPTIONAL_LOCKS='0',GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT='0',GIT_NO_LAZY_FETCH='1')
    return env


def git(root,*args,stdout=subprocess.PIPE,timeout=120,ok=(0,)):
    from tools import dw92c_registry_v1 as reg
    root=reg.safe_path(root);j.require(root.is_dir(),'PROJECT_LOCAL_REPOSITORY')
    try:r=subprocess.run(['git','--no-replace-objects','-C',str(root),*args],stdin=subprocess.DEVNULL,stdout=stdout,stderr=subprocess.PIPE,timeout=timeout,env=git_env(),check=False)
    except (OSError,subprocess.TimeoutExpired):raise j.Blocked('PROJECT_GIT_READ_FAILED') from None
    j.require(r.returncode in ok,'PROJECT_GIT_READ_FAILED')
    return r.stdout


def inventory(root,commit=None):
    root=Path(root).resolve(strict=True)
    j.require(Path(os.fsdecode(git(root,'rev-parse','--show-toplevel')).strip()).resolve()==root,'PROJECT_LOCAL_ROOT')
    if commit is None:commit=git(root,'rev-parse','HEAD').decode('ascii').strip()
    j.require(prep.hex40(commit),'PROJECT_COMMIT')
    j.require(git(root,'rev-parse',commit+'^{commit}').decode('ascii').strip()==commit,'PROJECT_COMMIT_CHANGED')
    tree=git(root,'rev-parse',commit+'^{tree}').decode('ascii').strip();j.require(prep.hex40(tree),'PROJECT_TREE')
    raw=git(root,'ls-tree','-rlz','--full-tree',commit)
    out={};seen=set()
    for entry in raw.split(b'\0'):
        if not entry:continue
        meta,path=entry.split(b'\t',1);mode,kind,oid,size=meta.decode('ascii').split();p=safe_name(path.decode('utf-8'))
        j.require(p.casefold() not in seen and kind=='blob' and mode in ('100644','100755') and prep.hex40(oid) and size.isdecimal(),'PROJECT_TREE_UNSUPPORTED_ENTRY')
        seen.add(p.casefold());out[p]=dict(blob=oid,size=int(size),mode=mode)
    j.require(out,'PROJECT_EMPTY_TREE')
    return dict(commit=commit,tree=tree,files=out)


def pin(root,commit=None):
    v=inventory(root,commit)
    return dict(commit=v['commit'],tree=v['tree'],inventory_sha256=j.digest(v['files']),file_count=len(v['files']),total_bytes=sum(x['size'] for x in v['files'].values()))


def check_pin(profile):
    inv=inventory(profile['repository_path'],profile['pin']['commit'])
    actual=dict(commit=inv['commit'],tree=inv['tree'],inventory_sha256=j.digest(inv['files']),file_count=len(inv['files']),total_bytes=sum(x['size'] for x in inv['files'].values()))
    j.require(actual==profile['pin'],'PROJECT_PIN_CHANGED')
    return inv['files']


def blob(profile,files,path):
    safe_name(path);j.require(path in files,'PROJECT_PATH_NOT_IN_TREE')
    row=files[path];raw=git(profile['repository_path'],'cat-file','blob',row['blob'])
    j.require(len(raw)==row['size'] and prep.oid(raw)==row['blob'],'PROJECT_BLOB_CHANGED')
    return raw


def listing(profile,params):
    files=check_pin(profile);q=params['query'].casefold();paths=sorted(p for p in files if allowed(p,profile['source_patterns']) and q in p.casefold())
    start=params['offset'];rows=[dict(path=p,**files[p]) for p in paths[start:start+PAGE]]
    return dict(query=params['query'],offset=start,total=len(paths),rows=rows,next_offset=start+len(rows) if start+len(rows)<len(paths) else None)


def searching(profile,params):
    """Literal content search at the immutable commit; return paths only."""
    files=check_pin(profile);query=params['query'];j.require(query and '\n' not in query and '\r' not in query and '\x00' not in query,'PROJECT_SEARCH_QUERY')
    commit=profile['pin']['commit'];raw=git(profile['repository_path'],'grep','-l','-z','-I','-F','--no-textconv','--no-color','-e',query,commit,'--',ok=(0,1))
    paths=[];prefix=commit+':'
    for item in raw.split(b'\0'):
        if not item:continue
        name=item.decode('utf-8');j.require(name.startswith(prefix),'PROJECT_SEARCH_PIN');p=name[len(prefix):];j.require(p in files,'PROJECT_SEARCH_PATH')
        if allowed(p,profile['source_patterns']):paths.append(p)
    paths=sorted(set(paths));start=params['offset'];rows=[dict(path=p,**files[p]) for p in paths[start:start+PAGE]]
    return dict(query=query,offset=start,total=len(paths),rows=rows,next_offset=start+len(rows) if start+len(rows)<len(paths) else None)


def reading(profile,params):
    p=params['path'];j.require(allowed(p,profile['source_patterns']),'PROJECT_SOURCE_DENIED');files=check_pin(profile);raw=blob(profile,files,p)
    text=raw.decode('utf-8',errors='strict');j.require('\x00' not in text,'PROJECT_BINARY_SOURCE')
    # Character ranges, not bytes: never split a UTF-8 codepoint. Long files can
    # be paged rather than rejected at the old one-file/snapshot limit.
    start=params['offset'];j.require(start<=len(text),'PROJECT_READ_OFFSET');end=min(len(text),start+READ_BYTES//4)
    part=text[start:end];return dict(path=p,blob=files[p]['blob'],source_sha256=prep.sha(raw),offset=start,end=end,total=len(text),text=part,text_sha256=old_sha(part),next_offset=end if end<len(text) else None)


def old_sha(text):return hashlib.sha256(text.encode('utf-8')).hexdigest()


def validate_recipe(v):
    j.require(type(v) is dict and set(v)=={'image','argv','timeout_seconds','memory_mb','cpus','max_tree_bytes'},'PROJECT_RECIPE_FIELDS')
    j.require(type(v['image']) is str and re.fullmatch(r'sha256:[0-9a-f]{64}',v['image']),'PROJECT_IMAGE_PIN')
    a=v['argv'];j.require(type(a) is list and a and all(type(s) is str and s and '\x00' not in s and len(s)<=8192 for s in a) and len(j.canonical(a).encode())<=32000,'PROJECT_RECIPE_ARGV')
    for key,lo,hi in [('timeout_seconds',1,7200),('memory_mb',128,32768),('cpus',1,32),('max_tree_bytes',1,2**31)]:j.require(type(v[key]) is int and lo<=v[key]<=hi,'PROJECT_RECIPE_RESOURCE')
    return v


def docker(args,*,timeout=30):
    try:r=subprocess.run(['docker',*args],stdin=subprocess.DEVNULL,capture_output=True,timeout=timeout,check=False)
    except (OSError,subprocess.TimeoutExpired):raise j.Blocked('PROJECT_DOCKER_UNAVAILABLE') from None
    j.require(r.returncode==0,'PROJECT_DOCKER_PREFLIGHT_FAILED');return r.stdout


def preflight(recipe):
    validate_recipe(recipe)
    j.require(not any(os.environ.get(k) for k in ('DOCKER_HOST','DOCKER_CONTEXT','DOCKER_TLS_VERIFY','DOCKER_CERT_PATH')),'PROJECT_DOCKER_ENV_OVERRIDE')
    config=Path(os.environ.get('DOCKER_CONFIG',str(Path.home()/'.docker')))/'config.json'
    if config.is_file():
        import json
        j.require(not json.loads(config.read_bytes()).get('proxies'),'PROJECT_DOCKER_PROXY_CONFIG_REQUIRES_CLEAN_CONTEXT')
    endpoint=docker(['context','inspect','--format','{{.Endpoints.docker.Host}}']).decode().strip()
    j.require(endpoint.startswith(('unix:///','npipe:////./pipe/')),'PROJECT_DOCKER_NOT_LOCAL')
    info=docker(['info','--format','{{.OSType}}']).decode().strip();j.require(info=='linux','PROJECT_DOCKER_LINUX_REQUIRED')
    image=docker(['image','inspect','--format','{{.Id}}',recipe['image']]).decode().strip();j.require(image==recipe['image'],'PROJECT_DOCKER_IMAGE_CHANGED')
    volumes=docker(['image','inspect','--format','{{json .Config.Volumes}}',recipe['image']]).decode().strip();j.require(volumes in ('null','{}'),'PROJECT_DOCKER_IMAGE_VOLUMES')
    return dict(image=image,local_daemon=True,os='linux',network='none')


def command(recipe,source,name):
    validate_recipe(recipe);src=str(source.resolve(strict=True));j.require(',' not in src and '"' not in src,'PROJECT_MOUNT_PATH')
    return ['docker','run','--rm','--name',name,'--pull=never','--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges','--user=65534:65534','--pids-limit=256','--memory',str(recipe['memory_mb'])+'m','--cpus',str(recipe['cpus']),'--log-driver=none','--tmpfs','/tmp:rw,nosuid,nodev,size=512m','--mount',f'type=bind,source={src},target=/work,readonly','--workdir','/work','--env','HOME=/tmp','--env','PYTHONDONTWRITEBYTECODE=1','--entrypoint',recipe['argv'][0],recipe['image'],*recipe['argv'][1:]]


def run_container(recipe,source,guard,checkpoint,name):
    preflight(recipe);guard();args=command(recipe,source,name);checkpoint('container/intent',dict(name=name,argv_sha256=j.digest(args),image=recipe['image']))
    guard();p=subprocess.Popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    tail=bytearray();hasher=hashlib.sha256();count=0;errors=[]
    def drain():
        nonlocal count
        try:
            while True:
                data=p.stdout.read(4096)
                if not data:break
                count+=len(data);hasher.update(data);tail.extend(data)
                if len(tail)>OUTPUT_BYTES:del tail[:-OUTPUT_BYTES]
        except Exception as exc:errors.append(type(exc).__name__)
    t=threading.Thread(target=drain,daemon=True);t.start()
    try:code=p.wait(timeout=recipe['timeout_seconds'])
    except subprocess.TimeoutExpired:
        # A timeout is not a test failure. Never launch a second container.
        try:docker(['rm','-f',name],timeout=30)
        finally:
            if p.poll() is None:p.kill()
            p.wait(timeout=10)
        raise j.Blocked('PROJECT_EXECUTION_TIMEOUT_NO_REPLAY') from None
    except BaseException:
        try:docker(['rm','-f',name],timeout=30)
        finally:
            if p.poll() is None:p.kill()
            p.wait(timeout=10)
        raise
    t.join(10);j.require(not t.is_alive() and not errors,'PROJECT_OUTPUT_INCOMPLETE')
    # Docker CLI codes 125/126/127 denote execution/setup failure, not test failure.
    j.require(code not in (125,126,127) and code>=0,'PROJECT_EXECUTION_INFRASTRUCTURE')
    guard();out=dict(exit_code=code,output=bytes(tail).decode('utf-8',errors='replace'),output_sha256=hasher.hexdigest(),output_bytes=count,truncated=count>len(tail),image=recipe['image'])
    checkpoint('container/receipt',dict(name=name,result_sha256=j.digest(out)));return out


def materialize(profile,files,destination):
    # Exact archived tree, not working-tree contents, no .git, symlinks or
    # submodules. Reject export-ignore/subst if the archived bytes differ.
    j.require(sum(x['size'] for x in files.values())<=profile['recipe']['max_tree_bytes'],'PROJECT_TREE_RESOURCE')
    destination.mkdir(exist_ok=False)
    with tempfile.TemporaryFile() as archive:
        git(profile['repository_path'],'archive','--format=tar',profile['pin']['commit'],stdout=archive);archive.seek(0)
        seen=set()
        with tarfile.open(fileobj=archive,mode='r:') as tf:
            for m in tf:
                p=safe_name(m.name.rstrip('/'))
                if m.isdir():continue
                j.require(m.isfile() and p in files and p not in seen and m.size==files[p]['size'],'PROJECT_ARCHIVE_MEMBER')
                seen.add(p);raw=tf.extractfile(m).read();j.require(prep.oid(raw)==files[p]['blob'],'PROJECT_ARCHIVE_BLOB')
                target=destination/p;target.parent.mkdir(parents=True,exist_ok=True)
                with target.open('xb') as f:f.write(raw)
                if os.name!='nt':target.chmod(0o755 if files[p]['mode']=='100755' else 0o644)
        j.require(seen==set(files),'PROJECT_ARCHIVE_INCOMPLETE')


def verify_tree(destination,expected):
    from tools import dw92c_registry_v1 as reg
    actual={}
    for p in destination.rglob('*'):
        reg.safe_path(p)
        if p.is_dir():continue
        j.require(p.is_file(),'PROJECT_CANDIDATE_ENTRY');actual[p.relative_to(destination).as_posix()]=prep.oid(p.read_bytes())
    j.require(actual==expected,'PROJECT_CANDIDATE_TREE_CHANGED')


def test_candidate(profile,params,root,need_id,guard,checkpoint,*,runner=run_container):
    files=check_pin(profile);folder=root/('project-attempt-'+need_id);folder.mkdir(exist_ok=False);src=folder/'source'
    materialize(profile,files,src);expected={p:x['blob'] for p,x in files.items()};changes={}
    for edit in params['edits']:
        p=edit['path'];j.require(p in files and allowed(p,profile['edit_patterns']) and allowed(p,profile['source_patterns']),'PROJECT_EDIT_DENIED')
        target=src/p;original=target.read_bytes().decode('utf-8');before,after=edit['before'],edit['after'];j.require(original.count(before)==1,'PROJECT_EDIT_NOT_UNIQUE')
        raw=original.replace(before,after,1).encode();target.write_bytes(raw);expected[p]=prep.oid(raw);changes[p]=dict(before_blob=files[p]['blob'],after_blob=expected[p],sha256=prep.sha(raw))
    j.require(all(v['before_blob']!=v['after_blob'] for v in changes.values()),'PROJECT_EDIT_NO_CHANGE')
    verify_tree(src,expected);candidate=dict(commit=profile['pin']['commit'],edits=params['edits'],changes=changes,tree_sha256=j.digest(expected));rt.write_new(folder/'candidate.json',candidate)
    guard();result=runner(profile['recipe'],src,guard,checkpoint,'codexia-'+need_id);verify_tree(src,expected)
    receipt=dict(candidate=candidate,result=result,attempt=folder.name,recipe_sha256=j.digest(profile['recipe']));rt.write_new(folder/'result.json',receipt);return receipt
