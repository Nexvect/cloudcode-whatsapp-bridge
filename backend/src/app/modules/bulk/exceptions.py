"""Bulk messaging errors. Each carries a stable ``code``; ``details["reason"]`` narrows it."""

from __future__ import annotations

from app.core.errors import ConflictError, NotFoundError, ValidationFailedError


class JobNotFoundError(NotFoundError):
    code = "BULK_JOB_NOT_FOUND"
    default_message = "Bulk job not found."


class JobRevisionConflictError(ConflictError):
    """The job changed since the client read it. Reload and apply the change again."""

    code = "BULK_JOB_CHANGED"
    default_message = "This job was changed by someone else. Reload it and try again."


class JobArchivedError(ConflictError):
    code = "BULK_JOB_ARCHIVED"
    default_message = "This job was deleted and cannot be changed or run."


class JobNotActiveError(ConflictError):
    code = "BULK_JOB_NOT_ACTIVE"
    default_message = "Activate this job before you run it."


class JobInvalidError(ValidationFailedError):
    """The settings are well formed but point at something that does not exist or cannot be
    used. ``details["reason"]`` says what."""

    code = "BULK_JOB_INVALID"
    default_message = "This job cannot be saved or run as it is."


class RunAlreadyActiveError(ConflictError):
    """A job runs once at a time: finish, cancel or wait for the current run first."""

    code = "BULK_RUN_ALREADY_ACTIVE"
    default_message = "This job already has a run that has not finished."


class RunNotFoundError(NotFoundError):
    code = "BULK_RUN_NOT_FOUND"
    default_message = "Bulk run not found."


class RunStateConflictError(ConflictError):
    """The run is not in a state that allows this (``details["status"]`` is its state)."""

    code = "BULK_RUN_STATE_CONFLICT"
    default_message = "The run cannot do that in its current state."


class RunCannotStartError(ConflictError):
    """The sender or template cannot be used right now (``details["reason"]``)."""

    code = "BULK_RUN_CANNOT_START"
    default_message = "This run cannot start right now."


class IdempotencyKeyReusedError(ConflictError):
    code = "IDEMPOTENCY_KEY_REUSED"
    default_message = "This Idempotency-Key was already used for a different request."
