"""Compatibility adapter for recovery of a saved CWA native turn.

No send or new grant is performed by this adapter.
"""

def recover_saved_turn(self,pending,grant):
    if self.scope['mode']=='cwa-unified-live':
        from tools import dw92d_native_transport_v1 as unified
        return unified.recover_saved(self.store,pending,grant)
    return None
