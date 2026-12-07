"""Static historical pins and exact run identity checks, no network."""
import hashlib
import pytest
from tools import dw92d_research_deployment_v1 as p, dw89_program_v1 as j


def test_template_and_publication_exact():
    pub=p.publication();raw=(p.FIXTURES/'dw89-short.yml').read_bytes()
    assert hashlib.sha256(raw).hexdigest()==p.TEMPLATE_SHA
    assert j.digest(pub['plan'])==p.PLAN
    wf=p.d.workflow(p.pins_for(pub));assert p.d.sha(wf)=='f06c43488ea9b47545c45b7f39e831ab452e3dc7740f89963aef2ba555c2fe9c'
    assert p.d.blob(wf)=='230d17792fbb678580a0e56fdcddc430c10f5468'


def test_exact_run_name_and_identity():
    w=p.d.w;title='DW89 Short '+p.HEAD
    row=dict(id=p.AUDIT_RUN,workflow_id=p.AUDIT_ID,path=p.d.WORKFLOW+'@refs/pull/76/merge',display_title=title,name=title,head_sha=p.HEAD,event='pull_request',run_attempt=1,status='completed',conclusion='success',repository={'id':w.REPO_ID},head_repository={'id':w.REPO_ID},actor={'login':w.ACTOR},triggering_actor={'login':w.ACTOR})
    def verify(r):p.check_exact_run(r,p.d.WORKFLOW,p.AUDIT_ID,p.AUDIT_RUN,title,title)
    verify(row)
    for k,v in [('id',1),('workflow_id',1),('name','DW89 short episode capability'),('path',p.d.WORKFLOW+'@refs/pull/77/merge'),('run_attempt',2),('head_sha','a'*40)]:
        with pytest.raises(j.Blocked):verify(dict(row,**{k:v}))


def test_offline_verifier_cannot_read():
    with pytest.raises(j.Blocked,match='HOST_RECOVERY_EXTERNAL_EFFECT_DENIED'):p.verified(p.api_for(offline=True))
