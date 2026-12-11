"""Pinned native cognition scope validation, without transport construction."""
from codexia_manual_agent.standalone_host import program_authority as j
from codexia_manual_agent.standalone_host import cwa_transport as unified

def validate_scope(scope):
    j.require(type(scope) is dict and set(scope)=={'mode','anchors','transport','reasoning_effort'} and scope['mode'] in ('fixture-transport','supervisor-live','cwa-unified-live'),'NATIVE_SCOPE')
    j.require(scope['reasoning_effort'] in ('medium','high'),'NATIVE_EFFORT')
    anchors=scope['anchors'];j.require(type(anchors) is dict and set(anchors)=={'worker','controller'},'NATIVE_ANCHORS')
    for a in anchors.values():
        j.require(type(a) is dict and set(a)=={'conversation_id','parent_message_id','response_sha256'} and j.hex64(a['response_sha256']) and all(type(v) is str and v.strip()==v and v for v in a.values()),'NATIVE_ANCHOR')
    j.require(anchors['worker']['conversation_id']!=anchors['controller']['conversation_id'],'NATIVE_CHAT_COLLISION')
    t=scope['transport']
    if scope['mode']=='fixture-transport':j.require(t=={},'FIXTURE_TRANSPORT_SCOPE')
    elif scope['mode']=='cwa-unified-live':
        unified.validate_settings(t)
    else:j.require(type(t) is dict and set(t)=={'supervisor_file','supervisor_sha256','auth_file'} and j.hex64(t['supervisor_sha256']) and all(type(v) is str and v for v in t.values()),'NATIVE_TRANSPORT_SCOPE')


