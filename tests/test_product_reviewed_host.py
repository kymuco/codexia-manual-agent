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


def test_native_and_reviewed_hosts_share_installed_reservation():
    from codexia_manual_agent.standalone_host.native_reservation import (
        NativeReservationMixin, request_cost,
    )
    from tools import dw92b_native_host_v1 as native
    assert native.request_cost is request_cost
    assert native.NativeHost.port_for is NativeReservationMixin.port_for
    for host in (reviewed.Host, adaptive.Host, research.Host):
        assert host.port_for is NativeReservationMixin.port_for
        assert host.validate_native_context is not native.NativeHost.validate_native_context


def test_native_request_primitives_and_context_are_installed():
    from codexia_manual_agent.standalone_host.native_reservation import NativeRequestMixin
    from codexia_manual_agent.standalone_host.pinned_context import Context
    from tools import dw92a_native_cognition_v1 as fixture
    from tools import dw92a_iterative_work_v1 as old
    from tools import dw92b_native_host_v1 as native
    assert old.Context is native.Context is Context
    for name in ("request_for", "reservation_material", "make_grant"):
        expected = getattr(NativeRequestMixin, name)
        for host in (fixture.NativeHost, native.NativeHost, reviewed.Host, adaptive.Host, research.Host):
            assert getattr(host, name) is expected
