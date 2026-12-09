"""Recovery reads durable receipts without renewing or executing authority."""
import pytest

from codexia_manual_agent.standalone_host import program_authority as authority


@pytest.fixture
def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(authority.time, 'time', lambda: 150)
    cfg = dict(schema='codexia.dw89.program.v1', objective='Receipt recovery',
               basis_sha256='a'*64, registry=[],
               budget=dict(sends=2, dispatches=1, steps=1, cycles=1, repairs=0),
               created=100, expires=200)
    return authority.Journal(tmp_path/'program.sqlite3', cfg, approval=authority.digest(cfg))


@pytest.mark.parametrize('boundary', ['active', 'expired', 'revoked'])
def test_read_receipt_does_not_require_active_authority(journal, monkeypatch, boundary):
    request, cost = {'handoff': 'exact'}, {'sends': 1}
    calls = []
    def execute(_):
        calls.append(1)
        return {'result': 42}
    journal.effect('turn', request, cost, execute, lambda raw: raw)
    if boundary == 'expired':
        monkeypatch.setattr(authority.time, 'time', lambda: 201)
    elif boundary == 'revoked':
        journal.stop('OPERATOR_REVOKED')
    reopened = authority.Journal(journal.path, journal.config)
    before = reopened.events()
    assert reopened.read_receipt('turn', request, cost) == {'result': 42}
    assert reopened.read_receipt('turn', request, cost) == {'result': 42}
    assert reopened.events() == before and reopened.usage()['sends'] == 1 and calls == [1]


@pytest.mark.parametrize('key,request_data,cost', [
    ('other', {'handoff': 'exact'}, {'sends': 1}),
    ('turn', {'handoff': 'changed'}, {'sends': 1}),
    ('turn', {'handoff': 'exact'}, {'sends': 2}),
])
def test_read_receipt_requires_exact_intent(journal, key, request_data, cost):
    journal.effect('turn', {'handoff': 'exact'}, {'sends': 1}, lambda _: 42, lambda raw: raw)
    before = journal.events()
    with pytest.raises(authority.Blocked, match='RECOVERY_INTENT_CHANGED'):
        journal.read_receipt(key, request_data, cost)
    assert journal.events() == before


def test_missing_receipt_remains_unknown(journal):
    def lost(_):
        raise TimeoutError('fixture lost after intent')
    with pytest.raises(TimeoutError):
        journal.effect('turn', {}, {'sends': 1}, lost, lambda raw: raw)
    before = journal.events()
    with pytest.raises(authority.Blocked, match='RECOVERY_RECEIPT_MISSING_OR_CHANGED'):
        journal.read_receipt('turn', {}, {'sends': 1})
    assert journal.events() == before and journal.usage()['sends'] == 1


def test_inconsistent_receipt_digest_rejected(journal):
    # Inject a hash-chain-valid but internally inconsistent receipt into a fixture.
    with journal.tx() as db:
        journal._append(db, journal._read(db), 'intent',
                        dict(key='turn', request_sha256=authority.digest({}), cost={'sends': 1}))
        journal._append(db, journal._read(db), 'receipt',
                        dict(key='turn', raw=42, raw_sha256=authority.digest(43)))
    before = journal.events()
    with pytest.raises(authority.Blocked, match='RECOVERY_RECEIPT_MISSING_OR_CHANGED'):
        journal.read_receipt('turn', {}, {'sends': 1})
    assert journal.events() == before
