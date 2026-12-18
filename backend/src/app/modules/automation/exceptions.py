"""Automation errors. Each carries a stable ``code``."""

from __future__ import annotations

from app.core.errors import ConflictError, NotFoundError, ValidationFailedError


class RuleNotFoundError(NotFoundError):
    code = "AUTOMATION_RULE_NOT_FOUND"
    default_message = "Automation rule not found."


class RuleVersionConflictError(ConflictError):
    """The rule changed since the client read it. Reload and apply the change again."""

    code = "AUTOMATION_RULE_CHANGED"
    default_message = "This rule was changed by someone else. Reload it and try again."


class RuleArchivedError(ConflictError):
    code = "AUTOMATION_RULE_ARCHIVED"
    default_message = "This rule was deleted and cannot be changed."


class RuleInvalidError(ValidationFailedError):
    """The rule's shape is valid but it points at something that does not exist or does not
    fit its trigger. ``details["reason"]`` says what."""

    code = "AUTOMATION_RULE_INVALID"
    default_message = "This rule cannot be saved as it is."


class ReorderMismatchError(ValidationFailedError):
    code = "AUTOMATION_REORDER_MISMATCH"
    default_message = "Send every active and disabled rule exactly once, in the new order."


class ExecutionNotFoundError(NotFoundError):
    code = "AUTOMATION_EXECUTION_NOT_FOUND"
    default_message = "Automation run not found."
