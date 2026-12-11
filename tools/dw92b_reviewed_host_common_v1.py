"""Historical compatibility composition for the installed reviewed host mechanics.

Keep the native/dynamic fallback MRO until the concrete product adapters are
separated from the historical dynamic host. All reviewed methods are installed.
"""
from codexia_manual_agent.standalone_host.reviewed_host import ReviewedWorkMixin
from tools import dw92b_native_host_v1 as native


class ReviewedWorkHost(ReviewedWorkMixin, native.NativeHost):
    """Compatibility composition; no independent reviewed implementation."""
