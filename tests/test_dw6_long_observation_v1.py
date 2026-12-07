"""Native Core tests; fake remote, no model or external GitHub actions."""
import json
from uuid import uuid4

import pytest
from codexia_manual_agent.workflow_runtime.chat_command_plan_v1 import (
    ChatCommandSource, CommandPlan, _sha, MAX_SOURCE, MAX_SOURCE_JSON,
)
from codexia_manual_agent.workflow_runtime.controller_command_v1 import ControllerCommandDecision
COMMAND = "Write-Output 'DW6_OFFLINE_NATIVE_EXECUTION_8B1E'"

def plan(text, command=False):
    return json.dumps(dict(schema_version=1, source_sha256=_sha(text),
        decision='commands' if command else 'no_commands',
        steps=[dict(step=1,shell='powershell',command=COMMAND,cwd='.',purpose='Print a synthetic marker')] if command else [],
        reason='Synthetic fixture only'),ensure_ascii=False)

REPORT = ('Исследование\n<svg>{literal markup}</svg>\n' * 800)[:20056]
assert len(REPORT)==20056


def fields(text):
    return dict(project='offline-long',repo='synthetic/long',workspace=r'C:\temp\workspace',
        conversation_id=str(uuid4()),source_message_id=str(uuid4()),source_text=text,source_sha256=_sha(text))


def decision(source, commands=False):
    return ControllerCommandDecision.from_messages(source=source,controller_conversation_id=str(uuid4()),
        controller_message_id=str(uuid4()),controller_text=plan(source.source_text,command=commands))


def test_old_constructor_and_work_parse_stay_bounded():
    assert MAX_SOURCE==10000 and MAX_SOURCE_JSON==15000
    f=fields(REPORT)
    with pytest.raises(ValueError):ChatCommandSource(**f)
    source=ChatCommandSource.for_controller_observation(**f)
    assert source.source_text==REPORT and source.source_sha256==_sha(REPORT)
    assert 'controller_observation' not in source.to_dict()
    with pytest.raises(ValueError):ChatCommandSource.parse(source.to_json())
    assert decision(source).plan.decision=='no_commands'


@pytest.mark.parametrize('text',[REPORT, '\\"'*4500], ids=['long_unicode_report', 'serialized_escape_budget'])
def test_long_char_or_serialized_shell_budget_blocks_commands(text):
    source=ChatCommandSource.for_controller_observation(**fields(text))
    with pytest.raises(ValueError):CommandPlan.parse(plan(text,command=True),source=source)
    with pytest.raises(ValueError):decision(source,commands=True)


def test_small_commands_still_valid_and_parse_exact():
    f=fields('Run '+COMMAND)
    original=ChatCommandSource(**f)
    observed=ChatCommandSource.for_controller_observation(**f)
    assert original.to_json()==observed.to_json()
    d=decision(observed,commands=True)
    assert ControllerCommandDecision.parse(d.to_json()).digest==d.digest


def test_new_observation_limits_and_hash():
    assert len(ChatCommandSource.for_controller_observation(**fields('a'*32768)).source_text)==32768
    for text in ('a'*32769,'\\'*32768):
        with pytest.raises(ValueError):ChatCommandSource.for_controller_observation(**fields(text))
    f=fields(REPORT);f['source_sha256']='0'*64
    with pytest.raises(ValueError):ChatCommandSource.for_controller_observation(**f)

