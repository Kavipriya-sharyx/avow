"""Avow Monitor: a self-hosted dashboard for agents protected by avow.guard. It verifies every
receipt the guards send, shows activity and alerts, emails alerts, and has a Stop switch per agent."""
from .core import Monitor, SyncError
from .mailer import Mailer
from .server import MonitorServer
from .store import MonitorStore

__all__ = ["Monitor", "MonitorServer", "MonitorStore", "Mailer", "SyncError"]
