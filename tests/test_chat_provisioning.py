"""Automatic READY provisioning: real admission, deterministic CWA boundary."""
import copy
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from codexia_manual_agent.standalone_host import (
    chat_provisioning as cp, product_admission as a, product_registry as r,
    cwa_transport as u, program_authority as j,
)
from test_dw92c_admission import env


class ChatFixture:
    def __init__(self):
        self.sends=[]
        self.payloads={}
        self.mode="normal"
        self.reads=[]
        self.last=None
        self.media=[]

    def response_text(self,prompt):
        return prompt.splitlines()[-1]

    def send(self,prompt,*,model,temporary,conversation,on_dispatch_identity,on_event,**kw):
        assert model=="gpt-6-2" and temporary is False
        assert kw["reasoning_effort"] is None
        cid,uid,parent,mid=(str(uuid4()) for _ in range(4))
        if conversation is not None:
            assert set(conversation)=={"conversation_id","parent_message_id"}
            cid=conversation["conversation_id"];parent=conversation["parent_message_id"]
            assert parent==self.payloads[cid]["current_node"]
        ident=dict(conversation_id=cid if conversation is not None else None,user_message_id=uid,parent_message_id=parent,temporary=False)
        msg=dict(id=uid,author=dict(role="user"),content=dict(parts=[prompt]))
        items=kw.get("media") or []
        self.media.append(copy.deepcopy(items))
        if items:
            msg["content"]["content_type"]="text"
            import mimetypes
            msg["metadata"]=dict(attachments=[dict(id="file-"+str(uuid4()),name=name,size=len(data),mimeType=mimetypes.guess_type(name)[0]) for data,name in items])
            images=[row for row in msg["metadata"]["attachments"] if row["mimeType"].startswith("image/")]
            if images:
                for row in images:row.update(height=1,width=1)
                msg["content"]=dict(content_type="multimodal_text",parts=[dict(asset_pointer="file-service://"+row["id"],height=1,width=1,size_bytes=row["size"]) for row in images]+[prompt])
        on_dispatch_identity(ident)
        on_event(dict(type="request_payload_prepared",payload=dict(conversation_id=ident["conversation_id"],parent_message_id=parent,messages=[msg])))
        self.sends.append((cid,prompt))
        text=self.response_text(prompt)
        mapping=copy.deepcopy(self.payloads[cid]["mapping"]) if conversation is not None else {parent:dict(parent=None,message=None)}
        mapping.update({uid:dict(parent=parent,message=msg),
                        mid:dict(parent=uid,message=dict(id=mid,author=dict(role="assistant"),content=dict(parts=[text])))})
        self.payloads[cid]=dict(id=cid,current_node=mid,mapping=mapping)
        self.last=cid
        if self.mode=="lost":raise TimeoutError("lost response")
        return NS(conversation=NS(conversation_id=cid,message_id=mid),submitted_user_message_id=uid,text=text)

    def _get_conversation_payload(self,cid):
        self.reads.append(cid)
        if self.mode=="read-error":raise TimeoutError("read unavailable")
        return self.payloads[cid]

    @staticmethod
    def canonical(payload,*,conversation_id,user_id,message_id):
        assert payload["id"]==conversation_id and payload["current_node"]==message_id
        m=payload["mapping"]
        assert m[message_id]["parent"]==user_id
        return m[message_id]["message"]["content"]["parts"][0]

    def latest(self,cid):
        return u.latest_from_payload(self._get_conversation_payload(cid),cid,self.canonical)

    def launch(self,args,timeout,*,capture=False):
        assert args[0]=="bootstrap" and not capture
        cp.bootstrap(Path(args[2]),args[4],client_for=lambda *a,**k:self,canonical=self.canonical)


def setup(env,monkeypatch):
    registry,pilots,request,api,_=env
    request=copy.deepcopy(request)
    request["transport"].pop("supervisor_file")
    request.pop("chats")
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    return registry,pilots,request,api,ChatFixture(),pilots.parent/"plan.json"


def prepare(s):
    registry,_,request,api,chat,path=s
    return cp.prepare(registry,request,path,api=api,latest=chat.latest,launch=chat.launch)


def test_prepare_creates_pair_then_real_ungranted_plan(env,monkeypatch):
    s=setup(env,monkeypatch)
    registry,pilots,request,api,chat,path=s
    plan=prepare(s)
    assert len(chat.sends)==2 and len(chat.payloads)==2
    assert set(plan["request"]["chats"].values())==set(chat.payloads)
    assert plan["scope"]["anchors"]["worker"]["conversation_id"]!=plan["scope"]["anchors"]["controller"]["conversation_id"]
    assert plan["request"]["purpose"]==request["purpose"]
    assert not r.ids(registry) and not list(pilots.iterdir()) and not api.writes
    out=a.submit(registry,plan,plan["plan_sha256"],api=api,latest=chat.latest)
    assert not out["execution_authorized"] and not api.writes
    assert r.status(registry,out["work_id"])["observed_phase"]=="approval_required"
    assert len(chat.sends)==2
    with pytest.raises(j.Blocked,match="PREPARE_PLAN_EXISTS"):
        prepare(s)
    assert len(chat.sends)==2


def test_lost_creation_is_not_replayed(env,monkeypatch):
    s=setup(env,monkeypatch)
    s[4].mode="lost"
    with pytest.raises(Exception):
        prepare(s)
    assert len(s[4].sends)==1 and not s[5].exists()
    s[4].mode="normal"
    with pytest.raises(j.Blocked,match="BOOTSTRAP_OUTCOME_UNKNOWN"):
        prepare(s)
    assert len(s[4].sends)==1 and not s[3].writes


def test_known_identity_recovers_by_read_without_resend(env,monkeypatch):
    s=setup(env,monkeypatch)
    s[4].mode="read-error"
    with pytest.raises(Exception):
        prepare(s)
    assert len(s[4].sends)==1 and not s[5].exists()
    s[4].mode="normal"
    plan=prepare(s)
    assert len(s[4].sends)==2 and len(s[4].payloads)==2
    assert set(plan["request"]["chats"].values())==set(s[4].payloads)


def test_changed_request_cannot_reuse_incomplete_preparation(env,monkeypatch):
    s=setup(env,monkeypatch)
    s[4].mode="read-error"
    with pytest.raises(Exception):
        prepare(s)
    s[2]["purpose"]="Different task"
    s[4].mode="normal"
    with pytest.raises(j.Blocked,match="PREPARE_INTENT_CHANGED"):
        prepare(s)
    assert len(s[4].sends)==1


def test_invalid_scope_fails_before_model_send(env,monkeypatch):
    s=setup(env,monkeypatch)
    s[2]["edit_paths"]=["../outside.py"]
    with pytest.raises(Exception):
        prepare(s)
    assert not s[4].sends and not s[3].writes


def test_changed_canonical_prompt_blocks_readback(env,monkeypatch):
    s=setup(env,monkeypatch)
    s[4].mode="read-error"
    with pytest.raises(Exception):
        prepare(s)
    payload=s[4].payloads[s[4].last]
    user=payload["mapping"][payload["mapping"][payload["current_node"]]["parent"]]["message"]
    user["content"]["parts"]=["changed"]
    s[4].mode="normal"
    with pytest.raises(j.Blocked,match="BOOTSTRAP_PROMPT_CHANGED"):
        prepare(s)
    assert len(s[4].sends)==1 and not s[5].exists()


def test_public_prepare_cli_hides_identifiers_and_keeps_plan_ungranted(env,monkeypatch,capsys):
    import json
    from codexia_manual_agent import cli
    from codexia_manual_agent.standalone_host import product_cli as pc, local_storage as rt
    s=setup(env,monkeypatch)
    registry,pilots,request,api,chat,plan_path=s
    request_path=pilots.parent/"request.json"
    rt.write_new(request_path,request)
    monkeypatch.setattr(pc,"launch",chat.launch)
    monkeypatch.setattr(a,"adapters",lambda request,**kwargs:dict(api=api,latest=chat.latest))
    args=["runtime","prepare","--registry",str(registry),"--request",str(request_path),"--plan",str(plan_path)]
    assert cli.main(args)==0
    result=capsys.readouterr()
    out=json.loads(result.out)
    assert out["bootstrap_turns_verified"]==2 and not out["execution_authorized"]
    assert out["github_writes"]==0 and out["plan_sha256"]==rt.read_json(plan_path)["plan_sha256"]
    assert "Worker ready." in result.err and "Controller ready." in result.err
    assert all(cid not in result.out+result.err for cid in chat.payloads)
    assert not r.ids(registry) and not list(pilots.iterdir()) and not api.writes
    assert cli.main(args)==1
    assert "PREPARE_PLAN_EXISTS" in capsys.readouterr().err
    assert len(chat.sends)==2
