"""Versioned candidate compiler. The v1 read/execution port is unchanged."""
from tools.dw92d_project_execution_ports_v1 import *  # shared immutable Git and Docker contract
from tools import dw92d_project_execution_ports_v1 as base


def touched(edits):
    return {path for e in edits for path in ([e['path'],e['to']] if e.get('op')=='rename' else [e['path']])}


def validate_edits(profile,edits,reads=None):
    j.require(type(edits) is list and edits and len(j.canonical(edits).encode())<=32000,'PROJECT_EDITS')
    exclusive=set();replaced=set()
    for e in edits:
        j.require(type(e) is dict,'PROJECT_EDIT_FIELDS')
        op=e.get('op','replace');fields={'replace':{'path','before','after'},'create':{'op','path','text'},'delete':{'op','path','blob'},'rename':{'op','path','to','blob'}}
        j.require(type(op) is str and op in fields and set(e)==fields[op] and all(type(x) is str for x in e.values()),'PROJECT_EDIT_FIELDS')
        p=e['path'];paths=[p,e['to']] if op=='rename' else [p]
        for path in paths:
            safe_name(path);j.require(allowed(path,profile['source_patterns']) and allowed(path,profile['edit_patterns']),'PROJECT_EDIT_SCOPE')
        keys={x.casefold() for x in paths};j.require(len(keys)==len(paths) and not keys&exclusive and (op=='replace' or not keys&replaced),'PROJECT_EDIT_CONFLICT')
        if op=='replace':
            replaced|=keys;a,b=e['before'],e['after'];j.require(a and a!=b and '\x00' not in a+b,'PROJECT_EDIT_SCOPE')
            if reads is not None:j.require(any(x['path']==p and a in x['text'] for x in reads),'PROJECT_EDIT_REQUIRES_SOURCE_EVIDENCE')
        else:
            exclusive|=keys
            if op=='create':j.require('\x00' not in e['text'],'PROJECT_EDIT_SCOPE')
            else:
                j.require(prep.hex40(e['blob']),'PROJECT_EDIT_FIELDS')
                if reads is not None:j.require(any(x['path']==p and x['blob']==e['blob'] for x in reads),'PROJECT_EDIT_REQUIRES_SOURCE_EVIDENCE')
    return edits


def compile_edits(profile,files,edits):
    validate_edits(profile,edits)
    expected={p:x['blob'] for p,x in files.items()};raws={};modes={}
    # Model operations always refer to the pinned base; no overwrite or
    # rename cycles. Replacements to one file can be sequential.
    for e in edits:
        p=e['path'];op=e.get('op','replace')
        if op=='create':
            j.require(p not in files,'PROJECT_EDIT_CONFLICT');raws[p]=e['text'].encode();modes[p]='100644'
        else:
            j.require(p in files,'PROJECT_EDIT_DENIED')
            raw=raws[p] if p in raws else blob(profile,files,p)
            if op=='replace':
                try:text=raw.decode('utf-8')
                except UnicodeError:raise j.Blocked('PROJECT_NON_UTF8') from None
                j.require(text.count(e['before'])==1,'PROJECT_EDIT_NOT_UNIQUE');raws[p]=text.replace(e['before'],e['after'],1).encode();modes[p]=files[p]['mode']
            else:
                j.require(files[p]['blob']==e['blob'],'PROJECT_EDIT_CONFLICT');raws[p]=None
                if op=='rename':
                    q=e['to'];j.require(q not in files,'PROJECT_EDIT_CONFLICT');raws[q]=raw;modes[q]=files[p]['mode']
    changes={}
    for p,raw in raws.items():
        before=files[p]['blob'] if p in files else None;after=prep.oid(raw) if raw is not None else None
        j.require(before!=after,'PROJECT_EDIT_NO_CHANGE')
        if raw is None:expected.pop(p)
        else:expected[p]=after
        changes[p]=dict(before_blob=before,after_blob=after,sha256=prep.sha(raw) if raw is not None else None)
    # Windows case folding includes directory names. Reject file/dir clashes.
    leaves=set();dirs={}
    for path in sorted(expected):
        parts=path.split('/');key=path.casefold();j.require(key not in leaves,'PROJECT_EDIT_CONFLICT');leaves.add(key)
        for i in range(1,len(parts)):
            d='/'.join(parts[:i]);k=d.casefold();j.require(k not in dirs or dirs[k]==d,'PROJECT_EDIT_CONFLICT');dirs[k]=d
    j.require(not leaves&dirs.keys(),'PROJECT_EDIT_CONFLICT')
    # Do not permit case-only aliasing against the original tree even when a
    # separate deletion would remove the old spelling.
    orig={x.casefold():x for x in files};j.require(all(x.casefold() not in orig or orig[x.casefold()]==x for x in expected),'PROJECT_EDIT_CONFLICT')
    size=sum(len(raws[p]) if p in raws else files[p]['size'] for p in expected)
    j.require(size<=profile['recipe']['max_tree_bytes'],'PROJECT_EDIT_RESOURCE')
    return expected,changes,(raws,modes)


def verify_candidate_tree(destination,expected,files,modes):
    verify_tree(destination,expected)
    if os.name!='nt':
        import stat
        for name in expected:
            mode=modes.get(name,files.get(name,{}).get('mode'))
            j.require(bool((destination/name).stat().st_mode & stat.S_IXUSR)==(mode=='100755'),'PROJECT_CANDIDATE_MODE_CHANGED')


def test_candidate(profile,params,root,need_id,guard,checkpoint,*,runner=None):
    runner=runner or base.run_container
    files=check_pin(profile);expected,changes,(raws,modes)=compile_edits(profile,files,params['edits'])
    folder=root/('project-attempt-'+need_id);folder.mkdir(exist_ok=False);src=folder/'source';materialize(profile,files,src)
    for p,raw in raws.items():
        if raw is None:
            target=src/p;target.unlink();parent=target.parent
            while parent!=src and not any(parent.iterdir()):
                parent.rmdir();parent=parent.parent
    for p,raw in raws.items():
        if raw is None:continue
        target=src/p;target.parent.mkdir(parents=True,exist_ok=True)
        if p in files:target.write_bytes(raw)
        else:
            with target.open('xb') as f:f.write(raw)
        if os.name!='nt':target.chmod(0o755 if modes[p]=='100755' else 0o644)
    verify_candidate_tree(src,expected,files,modes);candidate=dict(commit=profile['pin']['commit'],edits=params['edits'],changes=changes,tree_sha256=j.digest(expected));rt.write_new(folder/'candidate.json',candidate)
    guard();result=runner(profile['recipe'],src,guard,checkpoint,'codexia-'+need_id);verify_candidate_tree(src,expected,files,modes)
    receipt=dict(candidate=candidate,result=result,attempt=folder.name,recipe_sha256=j.digest(profile['recipe']));rt.write_new(folder/'result.json',receipt);return receipt


def verified_patch(profile,files,edits):
    """Build and independently apply a full-index patch in an isolated Git ODB.
    The original object store is an alternate for reads only. No user config,
    hooks, original index or working tree are used. No remote is configured.
    """
    expected,changes,(raws,modes)=compile_edits(profile,files,edits)
    from tools import dw92c_registry_v1 as reg
    objects=reg.safe_path(os.fsdecode(git(profile['repository_path'],'rev-parse','--path-format=absolute','--git-path','objects')).strip())
    j.require(objects.is_dir() and os.pathsep not in str(objects) and '"' not in str(objects),'DEVELOPER_OBJECT_PATH')
    with tempfile.TemporaryDirectory(prefix='codexia-patch-') as tmp:
        env=git_env()
        def call(*args,data=None):
            proc=subprocess.run(['git','-C',tmp,'-c','core.autocrlf=false','-c','core.hooksPath='+os.devnull,*args],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,env=env,timeout=120,check=False)
            j.require(proc.returncode==0,'DEVELOPER_PATCH_GIT_FAILED');return proc.stdout
        call('init','--bare','--template=','--object-format=sha1')
        env['GIT_ALTERNATE_OBJECT_DIRECTORIES']=str(objects)
        base_tree=profile['pin']['tree'];call('read-tree',base_tree)
        rows=[]
        for path,raw in sorted(raws.items()):
            if raw is None:row='0 '+'0'*40+'\t'+path
            else:
                oid=call('hash-object','-w','--stdin',data=raw).decode().strip();j.require(oid==expected[path],'DEVELOPER_PATCH_BLOB');row=modes[path]+' '+oid+'\t'+path
            rows.append(row.encode('utf-8')+b'\0')
        call('update-index','-z','--index-info',data=b''.join(rows));tree=call('write-tree').decode().strip()
        listing=call('ls-tree','-rz',tree);actual={}
        for entry in listing.split(b'\0'):
            if not entry:continue
            meta,path=entry.split(b'\t',1);mode,kind,oid=meta.decode().split();name=path.decode('utf-8');j.require(kind=='blob' and mode==modes.get(name,files.get(name,{}).get('mode')),'DEVELOPER_PATCH_MODE');actual[name]=oid
        j.require(actual==expected,'DEVELOPER_PATCH_TREE')
        patch=call('diff','--no-ext-diff','--no-textconv','--binary','--full-index','--no-renames','--src-prefix=a/','--dst-prefix=b/',base_tree,tree,'--')
        j.require(patch,'DEVELOPER_PATCH_EMPTY');call('read-tree',base_tree);call('apply','--cached','--check','-',data=patch);call('apply','--cached','-',data=patch)
        j.require(call('write-tree').decode().strip()==tree,'DEVELOPER_PATCH_REPLAY');return patch,tree
