"""Shared reviewed Pack contracts, without an executable fixture ancestor.

These helpers preserve the DW9.2 role order, format repair classification and
provider lookup contract. They do not select a domain policy or grant effects.
"""
from codexia_manual_agent.standalone_host.program_authority import require
from codexia_manual_agent.standalone_host.reviewed_projection import evidence, trace_of


STAGES=('plan','critique','interpret','review')
FORMAT_ERRORS={'RESPONSE_SIZE','ENVELOPE_END','JSON_OBJECT_REQUIRED','DUPLICATE_KEY','NONFINITE_JSON','INVALID_JSON','ROLE_FIELDS','ROLE_DECISION'}


def role_next(stage,round_,repair=None): return dict(kind='role',stage=stage,round=round_,repair=repair)

def attention(reason): return dict(kind='attention',reason=reason)


class ReviewedProvider:
    """Lookup and exact binding resolution for a concrete reviewed Pack."""

    def get(self, ref):
        require(ref == self.provider_ref, 'UNKNOWN_PROVIDER'); return self

    def resolve(self, binding):
        require(binding in self.roles, 'UNKNOWN_ROLE'); return self.instructions[STAGES[self.roles.index(binding)]]

    def codexia_workflow_implementation(self, raw):
        require(raw == self.binding.to_dict(), 'WORKFLOW_CHANGED'); return self
