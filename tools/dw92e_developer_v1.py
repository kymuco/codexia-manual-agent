"""User-facing local developer preview. No implicit publication or model send."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from tools import dw92e_developer_session_v2 as session, dw92e_developer_ports_v2 as ports, dw92e_developer_pack_v2 as pack
from tools import dw92c_registry_v1 as reg, dw85_standalone_driver_v1 as rt, dw89_program_v1 as j
from codexia_manual_agent.capability_core import project_capability_needs,CapabilityNeedState


def new_path(path):
    path=Path(path).absolute();reg.safe_path(path.parent);j.require(not path.exists() and not path.is_symlink(),'DEVELOPER_DESTINATION_EXISTS');return path


def init_project(path,title):
    """Create only a new, standalone local repo. No remote, hooks or user config."""
    j.require(type(title) is str and title.strip() and len(title)<=200 and '\n' not in title and '\r' not in title,'DEVELOPER_TITLE')
    dest=new_path(path);dest.mkdir(exist_ok=False)
    with (dest/'README.md').open('x',encoding='utf-8',newline='\n') as f:f.write('# '+title+'\n')
    args=['git','-C',str(dest),'-c','core.hooksPath='+os.devnull,'-c','commit.gpgsign=false','-c','user.name=Codexia Local','-c','user.email=codexia@local.invalid']
    for command in (['init','--initial-branch=main','--template='],['add','--','README.md'],['commit','-m','Initialize project']):
        subprocess.run(args+command,env=ports.git_env(),stdin=subprocess.DEVNULL,capture_output=True,timeout=60,check=True)
    return dict(repository_path=str(dest),pin=ports.pin(dest),github_writes=0,model_sends=0)


def deliver(registry,wid,destination):
    """Read only completed, sealed Work; export exact verified tree to new dir."""
    registry,pilots=reg.base(registry);entry=reg.entry(registry,wid);root=Path(entry['root']);dest=new_path(destination)
    j.require(not dest.is_relative_to(registry) and not dest.is_relative_to(pilots),'DEVELOPER_DESTINATION_SCOPE')
    with rt.owner(registry),rt.owner(root):
        view=reg.inspect(root);j.require(view['observed_phase']=='completed' and view['revoked'] is True,'DEVELOPER_COMPLETION_REQUIRED')
        s,_,_,_,module=reg.load_session(root);j.require(module is session,'DEVELOPER_SESSION_V2_REQUIRED')
        profile=s['profile'];repo=reg.safe_path(profile['repository_path']);j.require(not dest.is_relative_to(repo),'DEVELOPER_DESTINATION_SCOPE')
        runtime=session.runtime(root,recovery_only=True);caps=project_capability_needs(runtime.store.events(wid));seals=[n for n in caps if n.need.binding==pack.SEAL and n.state is CapabilityNeedState.SUCCEEDED]
        j.require(len(seals)==1,'DEVELOPER_SEAL_REQUIRED');seal=pack.old.plain(seals[0].need.parameters);runtime.verify_effect(seals[0],seals[0].outcome)
        matches=[n for n in caps if n.need.binding==pack.TEST and n.state is CapabilityNeedState.SUCCEEDED and j.digest(pack.old.plain(n.outcome.observation))==seal['test_sha256']]
        j.require(len(matches)==1,'DEVELOPER_TEST_REQUIRED');n=matches[0];runtime.verify_effect(n,n.outcome);obs=pack.old.plain(n.outcome.observation);j.require(obs['result']['exit_code']==0,'DEVELOPER_TEST_REQUIRED')
        files=ports.check_pin(profile);expected,changes,(_,modes)=ports.compile_edits(profile,files,obs['candidate']['edits']);src=reg.safe_path(root/obs['attempt']/'source');ports.verify_candidate_tree(src,expected,files,modes)
        patch,git_tree=ports.verified_patch(profile,files,obs['candidate']['edits'])
        dest.mkdir(exist_ok=False);target=dest/'source';target.mkdir()
        with (dest/'changes.patch').open('xb') as f:f.write(patch)
        for name,digest in sorted(expected.items()):
            data=reg.safe_path(src/name).read_bytes();j.require(ports.prep.oid(data)==digest,'DEVELOPER_EXPORT_CHANGED');out=target/name;out.parent.mkdir(parents=True,exist_ok=True)
            with out.open('xb') as f:f.write(data)
            if os.name!='nt':out.chmod(0o755 if modes.get(name,files.get(name,{}).get('mode'))=='100755' else 0o644)
        ports.verify_candidate_tree(target,expected,files,modes)
        receipt=dict(schema='codexia.dw92e.delivery.v1',work_id=wid,completion_id=view['completion_id'],session_sha256=s['session_sha256'],commit=profile['pin']['commit'],tree_sha256=j.digest(expected),git_tree=git_tree,patch_sha256=ports.prep.sha(patch),changes=changes,test_sha256=seal['test_sha256'],source=str(target),github_writes=0)
        rt.write_new(dest/'receipt.json',dict(receipt,receipt_sha256=j.digest(receipt)));return receipt


def configure(registry,project,path,auth_file,recipe,*,approved=False):
    j.require(approved is True,'DEVELOPER_EXPLICIT_PROJECT_APPROVAL')
    spec=dict(schema=session.SPEC,project=project,repository_path=str(reg.safe_path(path)),source_patterns=['*'],edit_patterns=['*'],allow_model_source=True,allow_candidate_execution=True,recipe=recipe,auth_file=str(reg.safe_path(auth_file)),budget=dict(sends=80,dispatches=20,steps=20,cycles=20,repairs=10),lifetime_seconds=14400)
    return session.register(registry,spec)


def main(argv=None):
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('action',choices=['init','configure','register','projects','run','status','deliver']);a.add_argument('--registry',type=Path,default=Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'.local/share')))/'Codexia/registry_v1');a.add_argument('--path',type=Path);a.add_argument('--output',type=Path);a.add_argument('--title');a.add_argument('--spec',type=Path);a.add_argument('--project');a.add_argument('--purpose');a.add_argument('--commit');a.add_argument('--worker');a.add_argument('--controller');a.add_argument('--work');a.add_argument('--image');a.add_argument('--recipe',type=Path);a.add_argument('--auth-file',type=Path,default=Path(r'W:\dev\chatgpt-web-adapter\auth_data.json'));a.add_argument('--allow-source-and-execution',action='store_true');a.add_argument('--test',nargs=argparse.REMAINDER);x=a.parse_args(argv)
    if x.action=='init':out=init_project(x.path,x.title or x.path.name)
    elif x.action=='configure':
        if x.recipe:
            j.require(x.image is None and x.test is None,'DEVELOPER_RECIPE_AMBIGUOUS');value=rt.read_json(x.recipe);recipe=value.get('recipe',value)
        else:
            j.require(x.image is not None,'DEVELOPER_IMAGE_REQUIRED');recipe=dict(image=x.image,argv=x.test or ['python','-B','-m','pytest','-q','-p','no:cacheprovider','tests'],timeout_seconds=1800,memory_mb=8192,cpus=4,max_tree_bytes=134217728)
        out=configure(x.registry,x.project,x.path,x.auth_file,recipe,approved=x.allow_source_and_execution)
    elif x.action=='register':out=session.register(x.registry,rt.read_json(x.spec))
    elif x.action=='projects':
        folder=reg.base(x.registry)[0]/'local-projects-v1';out=[session.load_project(x.registry,p.stem)['spec']['project'] for p in sorted(reg.safe_path(folder).glob('*.json'))] if folder.exists() else []
    elif x.action=='status':out=reg.status(x.registry,x.work) if x.work else [reg.status(x.registry,w) for w in reg.ids(x.registry)]
    elif x.action=='deliver':out=deliver(x.registry,x.work,x.path)
    else:
        if x.output:new_path(x.output)
        result=session.prepare(x.registry,x.project,x.purpose or input('Goal: '),x.worker or input('Fresh worker chat URL: '),x.controller or input('Fresh controller chat URL: '),commit=x.commit);out=session.launch(x.registry,result)
        if x.output and out['observed_phase']=='completed':out=dict(work=out,delivery=deliver(x.registry,result['work_id'],x.output))
    print(json.dumps(out,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':main()
