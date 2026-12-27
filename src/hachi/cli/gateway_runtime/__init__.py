"""The in-process gateway runtime: gateway API calls served by an AgentSession in this process.

``_InProcessGatewayRuntime`` combines one mixin per area of the gateway API with the
core in ``_base``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from hachi.cli.gateway_runtime._authoring import _AuthoringMixin

if TYPE_CHECKING:
    from collections.abc import Callable

    from hachi.gateway.orchestrator import AgentSession
from hachi.cli.gateway_runtime._base import (
    _RuntimeBase,
    active_runtime,
    resident_worker,
    set_active_runtime,
)
from hachi.cli.gateway_runtime._config import _ConfigMixin
from hachi.cli.gateway_runtime._mcp import _MCPMixin
from hachi.cli.gateway_runtime._ownership import _OwnershipMixin
from hachi.cli.gateway_runtime._permissions import _PermissionsMixin
from hachi.cli.gateway_runtime._providers import _ProvidersMixin
from hachi.cli.gateway_runtime._skills import _SkillsMixin


class _InProcessGatewayRuntime(
    _ConfigMixin,
    _SkillsMixin,
    _AuthoringMixin,
    _ProvidersMixin,
    _PermissionsMixin,
    _MCPMixin,
    _OwnershipMixin,
    _RuntimeBase,
):
    """Bridge gateway API calls to the in-process AgentSession runtime."""

    _on_rehydrate: Callable[[str], None] | None = None

    def set_on_rehydrate(self, callback: Callable[[str], None]) -> None:
        """Register a callback notified when cold-start rehydration installs a session."""
        self._on_rehydrate = callback

    def _boot_session_agent(
        self, session_id: str, resume_session_id: str | None = None
    ) -> AgentSession:
        agent = super()._boot_session_agent(session_id, resume_session_id=resume_session_id)
        if hasattr(agent, "__dict__"):
            agent._schedule_lock_runner = self.run_with_session_lock  # type: ignore[attr-defined]
        return agent

    def rehydrate_session(self, session_id: str) -> AgentSession | None:
        agent = super().rehydrate_session(session_id)
        if agent is not None and self._on_rehydrate is not None:
            self._on_rehydrate(session_id)
        return agent

    def run_with_session_lock(self, session_id: str, fn: Callable[[], str]) -> str:
        """Execute *fn* under *session_id*'s chat lock when the session is registered."""
        with self._agents_lock:
            session_lock = self._chat_locks.get(session_id)
        if session_lock is None:
            return fn()
        try:
            with session_lock:
                return fn()
        finally:
            self._finish_agent_retirement(session_lock)


__all__ = [
    "_InProcessGatewayRuntime",
    "active_runtime",
    "resident_worker",
    "set_active_runtime",
]
