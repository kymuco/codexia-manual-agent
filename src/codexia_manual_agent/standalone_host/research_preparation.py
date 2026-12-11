"""Pure local short-protocol compilation and verification of supplied traces."""
from codexia_manual_agent.standalone_host import program_authority as j, research_protocol as science
from codexia_manual_agent.standalone_host import research_science as c
from codexia_manual_agent.standalone_host.program_authority import require
from codexia_manual_agent.standalone_host.git_preparation import MAX_PROPOSAL, check, plain, text

s=science


def verify_online(plan,trace,online):
    rows=s.trace_rows(plan,trace)
    require(type(online) is list and len(online)==6,'ONLINE_SCOPE')
    found=set(); total=0
    for item in online:
        require(type(item) is dict and set(item)=={'schedule','seed','decisions','output_sha256','model_steps'},'ONLINE_ROW')
        i,seed=item['schedule'],item['seed']
        require(type(i) is int and type(seed) is int and (i,seed) in rows and (i,seed) not in found,'ONLINE_IDENTITY')
        found.add((i,seed));samples=rows[i,seed]
        selected=c.policy_selection(samples,{'candidate':'joint','thresholds':plan['selector']['thresholds']})
        expected=[[t,selected[t]] for t in c.TIMES]
        require(c.canonical(item['decisions'])==c.canonical(expected),'ONLINE_DECISION_MISMATCH')
        output=[v[3 if selected[t] else 2] for t,v in enumerate(samples)]
        require(item['output_sha256']==c.digest(output),'ONLINE_OUTPUT_MISMATCH')
        require(type(item['model_steps']) is int and item['model_steps']==8192,'ONLINE_STEP_COUNT')
        total+=item['model_steps']
    require(total==49152,'ONLINE_BUDGET')
    return dict(model_steps=total,selector_decisions=360,online_sha256=c.digest(online),
                trace_sha256=c.digest(trace),execution_authorized=False)



def protocol_constraints():
    return dict(modes=list(science.MODES),schedules=2,samples_per_schedule=4096,segments_per_schedule=[4,6],first_mode='clean',non_target_min=512,target_durations=[256,384],target_predecessors=['clean','input-0.8'],each_predecessor_duration_pair_once_across_schedules=True,step_multiple=64,frozen_source=science.c.FROZEN,model_steps=49152,gates=plain(science.GATES),scoring=science.CONTRACT)


def compile_protocol(predecessor,cycle,proposal):
    check(type(proposal) is dict and len(j.canonical(proposal).encode())<=MAX_PROPOSAL,'PROTOCOL_FIELDS')
    return science.compile_proposal(proposal,predecessor=predecessor,cycle=cycle)


def verify_protocol(predecessor,cycle,proposal,result):
    check(j.canonical(result)==j.canonical(compile_protocol(predecessor,cycle,proposal)),'PROTOCOL_CHANGED');return result


def score_trace(plan,trace,online):
    """Reuse DW8.9 scorer and online replay. Verify supplied data only: external
    run provenance, source authenticity and scientific validity are NOT proved.
    """
    science.check_plan(plan)
    verification=verify_online(plan,trace,online)
    scored=science.score(plan,trace)
    body=dict(schema='codexia.dw92b.scored-trace.v1',protocol_sha256=plan['protocol_sha256'],trace_sha256=j.digest(trace),online_sha256=j.digest(online),score=scored,replay=verification,external_provenance_verified=False,execution_authorized=False,scientific_validity_verified=False)
    return dict(body,receipt_sha256=j.digest(body))


def verify_score(plan,trace,online,result):
    check(j.canonical(result)==j.canonical(score_trace(plan,trace,online)),'SCORE_RECEIPT_CHANGED');return result

