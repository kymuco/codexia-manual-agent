"""Product host primitives are shared without inheriting fixture execution."""
from tools import dw92a_fixture_host_v1 as fixture
from tools import dw92a_native_cognition_v1 as native_fixture
from tools import dw92b_dynamic_host_v1 as dynamic
from tools import dw92b_native_host_v1 as native
from tools import dw92b_execution_host_v1 as reviewed
from tools import dw92b_adaptive_host_v1 as adaptive
from tools import dw92b_research_host_v1 as research


def test_product_host_ancestry_is_independent_of_fixture_host():
    from codexia_manual_agent.standalone_host.journaled_host import JournaledWorkHost
    for host in (dynamic.Host, native.NativeHost, reviewed.Host, adaptive.Host, research.Host):
        assert issubclass(host, JournaledWorkHost)
        assert not issubclass(host, fixture.Host)
    assert issubclass(native_fixture.NativeHost, fixture.Host)


def test_host_primitives_have_one_installed_implementation():
    from codexia_manual_agent.standalone_host.journaled_host import JournaledWorkHost
    for name in ('view', 'live', 'room', 'request_data', 'receipt', 'validate_frontier'):
        method = getattr(JournaledWorkHost, name)
        for host in (fixture.Host, dynamic.Host, native.NativeHost, reviewed.Host,
                     adaptive.Host, research.Host):
            assert getattr(host, name) is method, (host, name)
    assert fixture.Host.drive is JournaledWorkHost.drive
