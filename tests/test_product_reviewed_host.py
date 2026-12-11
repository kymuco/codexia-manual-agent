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


def test_native_progression_uses_installed_implementation():
    from codexia_manual_agent.standalone_host.native_progression import NativeProgressionMixin
    from tools import dw92b_native_host_v1 as native
    from tools import dw92a_native_cognition_v1 as fixture
    assert issubclass(native.NativeHost, NativeProgressionMixin)
    assert not issubclass(fixture.NativeHost, NativeProgressionMixin)
    for name in ("check_reservation", "exact_grant", "recover", "drive"):
        assert getattr(native.NativeHost, name) is getattr(NativeProgressionMixin, name)
    for host in (reviewed.Host, adaptive.Host, research.Host):
        for name in ("check_reservation", "exact_grant"):
            assert getattr(host, name) is getattr(NativeProgressionMixin, name)


def test_fixture_transport_never_reads_cwa_recovery():
    from types import SimpleNamespace
    from tools import dw92b_native_host_v1 as native
    for mode in ("fixture-transport", "supervisor-live"):
        owner = SimpleNamespace(scope={"mode": mode})
        assert native.NativeHost.recover_saved_turn(owner, object(), object()) is None


def test_reviewed_mechanics_and_projections_are_installed():
    from codexia_manual_agent.standalone_host.reviewed_host import ReviewedWorkMixin
    from codexia_manual_agent.standalone_host import reviewed_projection as projection
    from tools import dw92a_iterative_work_v1 as old, dw92b_dynamic_work_v1 as dynamic
    from tools.dw92b_reviewed_host_common_v1 import ReviewedWorkHost
    assert issubclass(ReviewedWorkHost, ReviewedWorkMixin)
    for name in ("semantic_frontier", "validate_native_context", "submit", "recover", "register_one", "composed", "drive"):
        for host in (reviewed.Host, adaptive.Host, research.Host):
            assert getattr(host, name) is getattr(ReviewedWorkMixin, name)
    for name in ("plain", "same", "role_ref", "outcome_ref"):
        assert getattr(old, name) is getattr(projection, name)
    for name in ("trace_of", "evidence"):
        assert getattr(dynamic, name) is getattr(projection, name)
