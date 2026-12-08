"""The installed authority owns the original journal format and identities."""
import hashlib

import pytest

from tools import dw89_program_v1 as legacy
from tools import dw89_deployment_v1 as deployment


def config():
    return dict(schema='codexia.dw89.program.v1', objective='Compatibility proof',
                basis_sha256='a'*64, registry=[],
                budget=dict(sends=2, dispatches=1, steps=4, cycles=1, repairs=1),
                created=100, expires=200)


def test_installed_authority_identity():
    from codexia_manual_agent.standalone_host import program_authority as authority
    for name in ('Blocked', 'require', 'canonical', 'digest', 'sha', 'hex64',
                 'strict', 'Budget', 'Capability', 'Registry', 'Journal'):
        assert getattr(legacy, name) is getattr(authority, name)


def test_legacy_journal_format_and_receipt_recovery(tmp_path, monkeypatch):
    from codexia_manual_agent.standalone_host import program_authority as authority
    monkeypatch.setattr(legacy.time, 'time', lambda: 150)
    cfg=config(); path=tmp_path/'program.sqlite3'
    old=legacy.Journal(path, cfg, approval=legacy.digest(cfg))
    assert old.id=='34317f2127f56da6e6a0082c726fd4cb58f84eadb80707719590b987a26e7df6'
    assert old.effect('step', {'x':1}, {'sends':1}, lambda _: {'value':2}, lambda x:x)=={'value':2}
    old.checkpoint('note', {'ok':True})
    # Golden event hashes measured before the extraction, not from the new code.
    assert [e['hash'] for e in old.events()]==[
        '7f3c8f28a4f8f18c9df9c9a4790cdcc89f50aeb795452d62d7c3e6b9fc81ba84',
        '647e2cf146380a4f8d6c6b5b562a245213bd6fec3a35ecf56838cc9a1af6cf79',
        '0b00218febd42d7c7ad5130ef01c1a38fed21dcbda9b3a8dcf3db81a07902fa5',
        '39bf60715893d68a132585ed05ab923069e5dfd01a4479322e89b7a1b18e145f',
    ]
    reopened=authority.Journal(path,cfg); before=reopened.events()
    assert reopened.effect('step', {'x':1}, {'sends':1},
                           lambda _: pytest.fail('receipt replayed'), lambda x:x)=={'value':2}
    assert reopened.events()==before and reopened.usage()['sends']==1


def test_unknown_legacy_effect_is_not_replayed(tmp_path, monkeypatch):
    from codexia_manual_agent.standalone_host import program_authority as authority
    monkeypatch.setattr(authority.time,'time',lambda:150)
    cfg=config(); path=tmp_path/'program.sqlite3'
    old=legacy.Journal(path,cfg,approval=legacy.digest(cfg))
    def lost(_):raise TimeoutError('fixture lost')
    with pytest.raises(TimeoutError):old.effect('step',{}, {'sends':1},lost,lambda x:x)
    reopened=authority.Journal(path,cfg); before=reopened.events()
    for key in ('step','other'):
        with pytest.raises(authority.Blocked,match='AMBIGUOUS_INTENT_NO_REPLAY'):
            reopened.effect(key,{}, {'sends':1},lambda _:pytest.fail('unknown effect replayed'),lambda x:x)
    assert reopened.events()==before and reopened.usage()['sends']==1


def test_remote_guard_projection_is_byte_identical():
    from codexia_manual_agent.standalone_host import program_authority
    raw=deployment.sources()[deployment.PREFIX+'dw89_program_v1.py'].encode()
    assert hashlib.sha256(raw).hexdigest()=='54e42aafcc9af23c691f1f8e115eba937735efebde54d80231be6b26082f0b2c'
