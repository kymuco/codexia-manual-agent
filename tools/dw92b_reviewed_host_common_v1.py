"""Historical import path and transport adapter for the installed reviewed host."""
from codexia_manual_agent.standalone_host.reviewed_host import ReviewedWorkHost as InstalledReviewedWorkHost, ReviewedWorkMixin
from tools.dw92b_native_transport_compat_v1 import recover_saved_turn


class ReviewedWorkHost(InstalledReviewedWorkHost):
    """Supply only the existing saved-turn transport adapter."""
    recover_saved_turn=recover_saved_turn
