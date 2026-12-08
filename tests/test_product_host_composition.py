"""Product composition has exactly one implementation in the installed package."""
import importlib
import subprocess
import sys
from pathlib import Path


def test_legacy_and_product_routes_share_identity():
    product = importlib.import_module('codexia_manual_agent.standalone_host.composition')
    legacy = importlib.import_module('tools.dw84_host_composition_v1')
    for name in ('ComposedWorkHost', 'CompositionError', 'CapabilityRoute',
                 'CognitionRoute', 'StandaloneWorkSelector'):
        assert getattr(legacy, name) is getattr(product, name)
    assert product.ComposedWorkHost.__module__ == product.__name__


def test_product_composition_without_checkout_on_import_path(tmp_path):
    # Isolate the import from repository root (and thus tools). The wheel
    # smoke is separate; here a fresh process sees only the src package.
    src = Path(__file__).resolve().parents[1] / 'src'
    script = '''
import sys
sys.path.insert(0, sys.argv[1])
from codexia_manual_agent.standalone_host.composition import ComposedWorkHost
assert not any(n == 'tools' or n.startswith('tools.') for n in sys.modules)
assert ComposedWorkHost.__module__ == 'codexia_manual_agent.standalone_host.composition'
'''
    result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(src)],
                            cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
