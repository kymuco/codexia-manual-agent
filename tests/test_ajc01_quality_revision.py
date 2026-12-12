"""AJC-01: real Gen2 Work, deterministic external doubles, no live effects."""
import copy
import json
import time
from uuid import uuid4

import pytest

from codexia_manual_agent.attention_core import project_attention_needs
from codexia_manual_agent.capability_core import project_capability_needs
from codexia_manual_agent.completion_core import project_work_completion
from codexia_manual_agent.work_core import SqliteWorkStore, WorkState
from codexia_manual_agent.standalone_host import (
    adaptive_development_pack as p, adaptive_development_host as h,
    composition, program_authority as j, product_admission as admission,
    cwa_transport as u, product_registry as registry,
)
from codexia_manual_agent.standalone_host.persistent_cognition import VerifiedTurn
from test_dw92b_adaptive import TwoDraftApi, reopen
from test_dw92b_execution import xp
from test_dw92b_preparation import Transport, patch, finish
from test_dw92c_admission import env


class QualityTransport(Transport):
    def __init__(self, api, mode):
        super().__init__()
        self.api, self.mode = api, mode

    def send_once(self, grant, prompt):
        assert grant.parent_message_id == self.anchors[grant.conversation_id]["parent_message_id"]
        ctx = json.loads(json.loads(prompt)["context"])
        self.calls.append((grant, ctx))
        stage, round_ = ctx["stage"], ctx["round"]
        response = dict(response_binding=ctx["response_binding"])
        if stage == "plan":
            q = patch()
            if round_ == 1:
                self.api.current = self.api.second
            if self.mode != "adequate" and (round_ == 0 or self.mode == "duplicate"):
                q["edits"][0]["after"] = "return x*2\n"
            response.update(decision="propose", proposal=q)
        elif stage == "critique":
            response["decision"] = "approve"
        else:
            detail = None
            decision = "valid" if stage == "interpret" else "complete"
            target = "interpret" if self.mode == "revise-interpret" else "review"
            if round_ == 0 and stage == target and self.mode != "adequate":
                if self.mode == "attention":
                    decision = "attention"
                    detail = dict(basis=ctx["review_basis"], category="objective_change",
                                  question="Should the objective include vector inputs?",
                                  reason="The original objective concerns scalar square.",
                                  recommendation="Keep the scalar objective.",
                                  deferral_consequence="No broader implementation will be attempted.")
                else:
                    decision = "revise"
                    detail = dict(basis=copy.deepcopy(ctx["review_basis"]),
                                  criterion="square returns x*x", path="src/math.py",
                                  excerpt="return x*2", reason="For x=3 this returns 6 rather than 9.",
                                  correction="Multiply x by itself instead of two.")
                    if self.mode == "bad-binding":
                        detail["basis"]["ci_sha256"] = "0"*64
                    if self.mode == "bad-excerpt":
                        detail["excerpt"] = "not present"
                    if self.mode == "bad-path":
                        detail["path"] = "README.md"
                    if self.mode == "bad-criterion":
                        detail["criterion"] = "invented criterion"
                    if self.mode == "bad-reason":
                        detail["reason"] = " "
            response.update(decision=decision, detail=detail)
        text = j.canonical(response)
        digest = j.sha(text)
        mid = str(uuid4())
        self.anchors[grant.conversation_id] = dict(conversation_id=grant.conversation_id,
                                                    parent_message_id=mid, response_sha256=digest)
        return VerifiedTurn(grant.conversation_id, grant.parent_message_id, str(uuid4()),
                            mid, grant.prompt_sha256, digest, text, "stop")


def make(tmp_path, mode="revise-review", *, rounds=2, **kwargs):
    api = TwoDraftApi("normal")
    profile = p.Profile.create("Correct square and verify CI.", api.basis, xp(),
                               repair_steps=(("test (3.11)", "Tests"),),
                               max_rounds=rounds, quality_revision=True)
    store = SqliteWorkStore(tmp_path/"work.sqlite")
    provider = p.Provider(profile)
    wid = composition.ComposedWorkHost(
        store=store, selector=provider.selector, plugin_service=provider
    ).start(objective=profile.objective, source_id="ajc-01")["work"]["work_id"]
    transport = QualityTransport(api, mode)
    scope = dict(mode="fixture-transport", anchors=copy.deepcopy(transport.anchors),
                 transport={}, reasoning_effort="medium")
    now = int(time.time())
    cfg = h.config_for(store, provider, wid, scope, "fixture-api",
                       budget=j.Budget(16,7,7,rounds,8), created=now, expires=now+1800)
    host = h.Host.admit_native(store, provider, wid, cfg, approved_digest=j.digest(cfg),
                              scope=scope, effect_mode="fixture-api", api=api,
                              transport=transport, latest=transport.latest,
                              sleep=lambda _:None, **kwargs)
    return host, transport, api


def evidence(host):
    events = host.store.events(host.wid)
    caps = project_capability_needs(events)
    pubs = [x.outcome.observation for x in caps if x.need.binding == p.PUBLISH]
    cis = [x.outcome.observation for x in caps if x.need.binding == p.CI]
    return events, pubs, cis


@pytest.mark.parametrize("mode", ["revise-review", "revise-interpret"])
def test_green_ci_defect_is_revised_without_human(mode, tmp_path):
    host, t, api = make(tmp_path, mode)
    assert finish(host)["reason"] == "yielded"
    events, pubs, cis = evidence(host)
    assert host.store.snapshot(host.wid).state is WorkState.COMPLETED
    assert project_work_completion(events) and not project_attention_needs(events)
    assert [x["pr"] for x in pubs] == [7,8]
    assert all(x["draft"] and not x["merged"] for x in pubs)
    assert pubs[0]["head"] != pubs[1]["head"]
    assert pubs[0]["files"]["src/math.py"] != pubs[1]["files"]["src/math.py"]
    assert [x["conclusion"] for x in cis] == ["success","success"]
    assert [x["run_id"] for x in cis] == [33,34]
    assert len(api.writes) == 10 and api.first.refs["main"] == api.second.refs["main"] == api.git.commit
    plans = [ctx for _,ctx in t.calls if ctx["stage"] == "plan"]
    assert len(plans) == 2
    assert "return x*2" in j.canonical(plans[1]["trace"])
    assert "Multiply x by itself" in j.canonical(plans[1]["feedback"])
    assert all(g.work_id == host.wid for g,_ in t.calls)
    assert host.journal.events()[-1]["kind"] == "stop"
    counts = len(t.calls),len(api.calls)
    assert finish(reopen(host,t,api))["reason"] == "yielded"
    assert (len(t.calls),len(api.calls)) == counts


def test_adequate_result_does_not_churn(tmp_path):
    host,t,api = make(tmp_path, "adequate")
    assert finish(host)["reason"] == "yielded"
    events,pubs,cis = evidence(host)
    assert project_work_completion(events) and not project_attention_needs(events)
    assert len(pubs) == len(cis) == 1 and len(t.calls) == 4 and len(api.writes) == 5


def test_material_direction_change_is_meaningful_attention(tmp_path):
    host,t,api = make(tmp_path, "attention")
    assert finish(host)["reason"] == "yielded"
    events,pubs,_ = evidence(host)
    needs = project_attention_needs(events)
    assert len(needs) == 1 and "vector inputs" in needs[0].question
    assert "Keep the scalar objective" in needs[0].question
    assert "objective_change" in needs[0].reason
    assert not project_work_completion(events) and len(pubs) == 1 and len(api.writes) == 5
    assert host.journal.events()[-1]["kind"] == "stop"


@pytest.mark.parametrize("mode", ["bad-binding","bad-excerpt","bad-path","bad-criterion","bad-reason"])
def test_ungrounded_judgment_cannot_publish_another_draft(tmp_path,mode):
    host,t,api = make(tmp_path,mode)
    finish(host)
    events,pubs,_ = evidence(host)
    assert len(pubs) == 1 and len(api.writes) == 5
    assert not project_work_completion(events)
    assert len([ctx for _,ctx in t.calls if ctx["stage"]=="plan"]) == 1


@pytest.mark.parametrize("mode,rounds", [("revise-review",1),("duplicate",2)])
def test_exhausted_or_identical_revision_stops_without_fake_attention(tmp_path,mode,rounds):
    host,t,api = make(tmp_path,mode,rounds=rounds)
    out=finish(host)
    events,pubs,_=evidence(host)
    assert out["reason"] == "operational_blocked"
    assert not project_work_completion(events) and not project_attention_needs(events)
    assert len(pubs)==1 and len(api.writes)==5
    assert host.journal.events()[-1]["kind"]=="stop"
    before=len(api.calls),len(t.calls)
    finish(reopen(host,t,api))
    assert (len(api.calls),len(t.calls))==before


def test_unknown_revision_publication_never_replayed(tmp_path):
    host,t,api=make(tmp_path)
    api.second.mode="unknown"
    with pytest.raises(Exception):
        finish(host)
    assert len(api.writes)==6
    api.second.mode="normal"
    with pytest.raises(j.Blocked,match="RECOVERY_RECEIPT_MISSING_OR_CHANGED"):
        finish(reopen(host,t,api))
    assert len(api.writes)==6 and not project_work_completion(host.store.events(host.wid))


def test_legacy_profile_is_not_reinterpreted(tmp_path):
    api=TwoDraftApi("normal")
    old=p.Profile.create("Correct square.",api.basis,xp(),repair_steps=(("test (3.11)","Tests"),))
    new=p.Profile.create("Correct square.",api.basis,xp(),repair_steps=(("test (3.11)","Tests"),),
                         quality_revision=True)
    assert "quality_revision" not in old.manifest
    assert p.Profile.restore(old.manifest)==old
    assert p.Profile.restore(new.manifest)==new
    a,b=p.Provider(old),p.Provider(new)
    assert a.binding.version=="2.0.0" and b.binding.version=="2.1.0"
    assert a.pack != b.pack and a.roles != b.roles
    assert a.instructions==p.INSTRUCTIONS


def test_installed_admission_preserves_opt_in_without_authority(env,monkeypatch):
    reg,pilots,request,api,responses=env
    request["transport"].pop("supervisor_file")
    request.update(pack="adaptive-development",repair_steps=[["test (3.11)","Tests"]],
                   quality_revision=True)
    monkeypatch.setattr(u,"check_settings",u.validate_settings)
    plan=admission.make_plan(reg,request,api=api,latest=responses.__getitem__)
    assert plan["profile"]["quality_revision"] is True and not list(pilots.iterdir())
    out=admission.submit(reg,plan,plan["plan_sha256"],api=api,latest=responses.__getitem__)
    assert not out["execution_authorized"] and not api.writes
    assert registry.status(reg,out["work_id"])["observed_phase"]=="approval_required"
    s,*_=registry.load_session(out["root"])
    assert s["profile"]["quality_revision"] is True


def test_recover_saved_quality_review_without_repeating_effect(tmp_path):
    received=[]
    def interrupt():
        received.append(1)
        if len(received)==4:
            raise RuntimeError("saved review receipt before Work outcome")
    host,t,api=make(tmp_path,after_native_receipt=interrupt)
    with pytest.raises(Exception):
        finish(host)
    assert len(t.calls)==4 and len(api.writes)==5
    assert not project_work_completion(host.store.events(host.wid))
    recovered=reopen(host,t,api)
    before=len(t.calls),len(api.calls),len(api.writes)
    assert recovered.recover()
    assert (len(t.calls),len(api.calls),len(api.writes))==before
    assert finish(recovered)["reason"]=="yielded"
    events,pubs,cis=evidence(recovered)
    assert project_work_completion(events) and not project_attention_needs(events)
    assert [x["pr"] for x in pubs]==[7,8] and [x["conclusion"] for x in cis]==["success","success"]
    assert len(t.calls)==8 and len(api.writes)==10


@pytest.mark.parametrize("value",[False,0,1,"true",None])
def test_admission_requires_explicit_version_opt_in(env,value):
    _,_,request,api,_=env
    request["transport"].pop("supervisor_file")
    request.update(pack="adaptive-development",repair_steps=[["test (3.11)","Tests"]],
                   quality_revision=value)
    with pytest.raises(j.Blocked,match="ADMISSION_QUALITY_REVISION"):
        admission.normalize(request)
    assert not api.writes
