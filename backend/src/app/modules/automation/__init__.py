"""Automation module (Phase 7): rules that answer, route, tag and note conversations.

A rule has a trigger (a customer message, a new or reopened conversation, or no reply for a
while), conditions (keywords, a pattern, business hours, contact tags, first message, message
type) and up to five actions. Rules run in priority order and the first match wins.

Public API for other modules: the event names it publishes.
"""

from app.modules.automation.events import NOTIFICATION_REQUESTED
from app.modules.automation.reports import AutomationReport, automation_report

__all__ = [
    "NOTIFICATION_REQUESTED",
    "AutomationReport",
    "automation_report",
]
