"""Finite, explicit host composition over StandaloneWorkSurface (DW8.4.1).

Trusted caller supplies factories for exact routes and independently authorized
ports. This module owns no semantic state, grants, retry policy or scheduler.
One owner of the Work is required. A handed-off lane is recovery-only; this
slice deliberately does not invoke recovery callbacks.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from codexia_manual_agent.capability_core import (
    CapabilityBinding, CapabilityNeedState, project_capability_handoffs,
    project_capability_needs,
)
from codexia_manual_agent.invariant_bridge import InvariantPackDistributionBridge
from codexia_manual_agent.pack_core import project_workflow_pack_binding
from codexia_manual_agent.role_core import (
    RoleBinding, RoleRunState, project_cognition_handoffs, project_role_runs,
)
from codexia_manual_agent.standalone_work import (
    StandaloneWorkHost, StandaloneWorkSelector, StandaloneWorkSurface,
)
from codexia_manual_agent.work_core import WorkState, WorkConcurrencyError
from codexia_manual_agent.workflow_core import project_workflow_runs
from codexia_manual_agent.workflow_orchestration import project_durable_work_yield


class CompositionError(RuntimeError):
    pass


@dataclass(frozen=True)
class CapabilityRoute:
    binding: CapabilityBinding
    operation: str
    host_id: str
    factory: Callable  # (canonical pending need) -> independently authorized port | None


@dataclass(frozen=True)
class CognitionRoute:
    binding: RoleBinding
    port_id: str
    factory: Callable  # (canonical role snapshot) -> independently authorized port | None


class ComposedWorkHost:
    """Caller of existing one-step progression, not a replacement interpreter.

    Factories must be side-effect-free with respect to Work and external systems;
    authorization and exact request checks remain the responsibility of the port.
    No default route, automatic grant construction, or automatic replay.
    """
    def __init__(self, *, store, selector: StandaloneWorkSelector, plugin_service,
                 capability_routes=(), cognition_routes=(), instructions=None, context=None):
        self.store = store
        self.selector = selector
        self.surface = StandaloneWorkSurface(store)
        self.base_host = StandaloneWorkHost(plugin_service=plugin_service, instructions=instructions, context=context)
        self.capabilities = {}
        self.roles = {}
        for route in capability_routes:
            if not isinstance(route, CapabilityRoute) or not isinstance(route.binding, CapabilityBinding) or not callable(route.factory) or not route.operation or not route.host_id:
                raise CompositionError('INVALID_CAPABILITY_ROUTE')
            key = (route.binding.binding_digest, route.operation)
            if key in self.capabilities:
                raise CompositionError('DUPLICATE_CAPABILITY_ROUTE')
            self.capabilities[key] = route
        for route in cognition_routes:
            if not isinstance(route, CognitionRoute) or not isinstance(route.binding, RoleBinding) or not callable(route.factory) or not route.port_id:
                raise CompositionError('INVALID_COGNITION_ROUTE')
            key = route.binding.binding_digest
            if key in self.roles:
                raise CompositionError('DUPLICATE_COGNITION_ROUTE')
            self.roles[key] = route

    def start(self, *, objective, source_id):
        if type(source_id) is not str or not source_id or source_id != source_id.strip():
            raise ValueError('source_id must be explicit non-empty canonical text')
        return self.surface.start(objective=objective, source_id=source_id,
                                  selector=self.selector, host_factory=lambda: self.base_host)

    def _view(self, work_id):
        frontier = project_durable_work_yield(work_id, store=self.store)
        snapshot = frontier.snapshot
        events = self.store.events(work_id)
        if (len(events) != snapshot.revision or
            (events[-1].event_digest if events else None) != snapshot.last_event_digest or
            self.store.snapshot(work_id) != snapshot):
            raise WorkConcurrencyError('COMPOSITION_FRONTIER_CHANGED')
        workflows = project_workflow_runs(events)
        if len(workflows) != 1 or (workflows[0].run.binding.workflow_id, workflows[0].run.binding.version) != (self.selector.workflow_id, self.selector.workflow_version):
            raise CompositionError('COMPOSITION_WORKFLOW_MISMATCH')
        return frontier, events

    def drive(self, work_id, *, max_steps):
        if type(max_steps) is not int or not 1 <= max_steps <= 64:
            raise ValueError('max_steps must be an integer in [1, 64]')
        used = 0
        def result(reason, **details):
            return {'reason': reason, 'steps_used': used, 'status': self.surface.status(work_id), **details}
        while True:
            frontier, events = self._view(work_id)
            snapshot = frontier.snapshot
            if frontier.kind.value != 'none':
                return result('yielded')
            if snapshot.state is not WorkState.ACTIVE:
                return result('terminal_non_yield')
            if used >= max_steps:
                return result('bound_exhausted')
            workflow = project_workflow_runs(events)[0]
            pin = project_workflow_pack_binding(events, workflow.run.workflow_run_id)
            distribution = InvariantPackDistributionBridge(self.base_host.plugin_service).resolve(self.selector.provider_ref)
            if pin is None or pin.pack != distribution.pack or workflow.run.binding not in distribution.workflows:
                raise CompositionError('COMPOSITION_PACK_MISMATCH')
            capabilities = [n for n in project_capability_needs(events) if n.state is CapabilityNeedState.PENDING]
            roles = [r for r in project_role_runs(events) if r.state in {RoleRunState.ACTIVE, RoleRunState.REQUESTED}]
            if len(capabilities) + len(roles) > 1:
                raise CompositionError('MULTIPLE_UNRESOLVED_LANES')
            host = self.base_host
            if capabilities:
                n = capabilities[0]
                handoff = next((h for h in project_capability_handoffs(events) if h.need_id == n.need.need_id), None)
                if handoff is not None:
                    return result('recovery_required', need_id=n.need.need_id, host_id=handoff.host_id)
                route = self.capabilities.get((n.need.binding.binding_digest, n.need.operation))
                if route is None or route.binding != n.need.binding:
                    return result('route_missing', need_id=n.need.need_id)
                port = route.factory(n)
                if port is None:
                    return result('authority_required', need_id=n.need.need_id)
                if getattr(port, 'host_id', None) != route.host_id or not callable(getattr(port, 'submit', None)):
                    raise CompositionError('CAPABILITY_PORT_IDENTITY_MISMATCH')
                host = StandaloneWorkHost(plugin_service=host.plugin_service, capability_port=port, instructions=host.instructions, context=host.context)
            elif roles:
                role = roles[0]
                handoff = next((h for h in project_cognition_handoffs(events) if h.request_id == role.request_id), None)
                if handoff is not None:
                    return result('recovery_required', request_id=role.request_id, port_id=handoff.port_id)
                route = self.roles.get(role.run.binding.binding_digest)
                if route is None or route.binding != role.run.binding:
                    return result('route_missing', role_run_id=role.run.role_run_id)
                port = route.factory(role)
                if port is None:
                    return result('authority_required', role_run_id=role.run.role_run_id)
                if getattr(port, 'port_id', None) != route.port_id or not callable(getattr(port, 'complete', None)):
                    raise CompositionError('COGNITION_PORT_IDENTITY_MISMATCH')
                if host.instructions is None or host.context is None:
                    raise CompositionError('COGNITION_MATERIAL_REQUIRED')
                host = StandaloneWorkHost(plugin_service=host.plugin_service, cognition_port=port, instructions=host.instructions, context=host.context)
            def factory():
                if self.store.snapshot(work_id) != snapshot:
                    raise WorkConcurrencyError('COMPOSITION_FRONTIER_CHANGED')
                return host
            if self.store.snapshot(work_id) != snapshot:
                raise WorkConcurrencyError('COMPOSITION_FRONTIER_CHANGED')
            advanced = self.surface.advance(work_id, selector=self.selector, host_factory=factory, max_steps=1)
            used += advanced['progression']['steps_used']
            status = advanced['progression']['status']
            if status != 'bound_exhausted':
                return result(status)
            if advanced['status']['work']['revision'] == snapshot.revision:
                return result('quiescent')
