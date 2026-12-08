"""All reviewed packs use one effect/recovery path; domain decisions remain separate."""
from tools import dw92b_execution_host_v1 as reviewed
from tools import dw92b_adaptive_host_v1 as adaptive
from tools import dw92b_research_host_v1 as research


def test_reviewed_hosts_share_effect_and_recovery_implementation():
    for name in ('semantic_frontier', 'port_for', 'submit', 'recover',
                 'register_one', 'composed', 'drive'):
        method = getattr(reviewed.Host, name)
        assert method is getattr(adaptive.Host, name), name
        assert method is getattr(research.Host, name), name


def test_domain_contracts_and_effects_remain_distinct():
    hosts = (reviewed.Host, adaptive.Host, research.Host)
    assert len({host.host_id for host in hosts}) == 3
    assert len({host.contract for host in hosts}) == 3
    assert len({host.execute_capability for host in hosts}) == 3
    assert len({host.verify_effect for host in hosts}) == 3
