"""avow.guard: rules, approvals, kill switch and signed receipts for agents that operate
browsers, desktop apps and devices (AP-0001)."""
from .core import (
    Action,
    ActionBlocked,
    ActionGuard,
    Approval,
    Decision,
    GuardSetupError,
    console_approver,
    deny_all_approver,
)
from .receipt_log import ReceiptLog
from .alerts import email_alert, fan_out, only, webhook_alert
from .monitor_link import MonitorLink

__all__ = [
    "Action",
    "ActionBlocked",
    "ActionGuard",
    "Approval",
    "Decision",
    "GuardSetupError",
    "MonitorLink",
    "ReceiptLog",
    "console_approver",
    "deny_all_approver",
    "email_alert",
    "fan_out",
    "only",
    "webhook_alert",
]
