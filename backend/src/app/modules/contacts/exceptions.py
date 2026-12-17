"""Contacts errors. Each carries a stable ``code``; ``details`` narrows it down."""

from __future__ import annotations

from app.core.errors import (
    ConflictError,
    NotFoundError,
    PayloadTooLargeError,
    ValidationFailedError,
)


class ContactNotFoundError(NotFoundError):
    code = "CONTACT_NOT_FOUND"
    default_message = "Contact not found."


class PhoneNumberNotFoundError(NotFoundError):
    code = "CONTACT_PHONE_NOT_FOUND"
    default_message = "Phone number not found."


class TagNotFoundError(NotFoundError):
    code = "TAG_NOT_FOUND"
    default_message = "Tag not found."


class CustomFieldNotFoundError(NotFoundError):
    code = "CUSTOM_FIELD_NOT_FOUND"
    default_message = "Custom field not found."


class ImportJobNotFoundError(NotFoundError):
    code = "IMPORT_NOT_FOUND"
    default_message = "Import not found."


class ExportJobNotFoundError(NotFoundError):
    code = "EXPORT_NOT_FOUND"
    default_message = "Export not found."


class InvalidPhoneNumberError(ValidationFailedError):
    code = "PHONE_INVALID"
    default_message = "This is not a valid phone number. Include the country code, e.g. +92."


class PhoneNumberInUseError(ConflictError):
    """The number already belongs to another contact. ``details.contact_id`` says which, so the
    caller can open it or merge the two."""

    code = "PHONE_IN_USE"
    default_message = "This phone number already belongs to another contact."


class TagNameTakenError(ConflictError):
    code = "TAG_NAME_TAKEN"
    default_message = "A tag with this name already exists."


class CustomFieldKeyTakenError(ConflictError):
    code = "CUSTOM_FIELD_KEY_TAKEN"
    default_message = "A custom field with this key already exists."


class InvalidCustomFieldValueError(ValidationFailedError):
    code = "CUSTOM_FIELD_VALUE_INVALID"
    default_message = "A custom field value does not fit the field's type."


class ContactNotEditableError(ConflictError):
    code = "CONTACT_MERGED"
    default_message = "This contact was merged into another one and can no longer be changed."


class MergeNotAllowedError(ValidationFailedError):
    code = "MERGE_NOT_ALLOWED"
    default_message = "These contacts cannot be merged."


class ImportFileInvalidError(ValidationFailedError):
    """The uploaded file is not a CSV we can read. ``details.reason`` is a ``CSV_*`` code."""

    code = "IMPORT_FILE_INVALID"
    default_message = "The file could not be read as a CSV with a header row."


class ImportFileTooLargeError(PayloadTooLargeError):
    code = "IMPORT_FILE_TOO_LARGE"
    default_message = "The file is too large to import."


class DuplicateImportFileError(ConflictError):
    """The same file (same SHA-256) was already imported. ``details.import_id`` says where.
    Upload again with ``allow_duplicate=true`` to import it anyway."""

    code = "IMPORT_DUPLICATE_FILE"
    default_message = "This file was already imported."


class ImportMappingInvalidError(ValidationFailedError):
    code = "IMPORT_MAPPING_INVALID"
    default_message = "The column mapping is not valid."


class ImportStateError(ConflictError):
    code = "IMPORT_STATE_CONFLICT"
    default_message = "The import cannot do that in its current state."


class ExportNotReadyError(ConflictError):
    code = "EXPORT_NOT_READY"
    default_message = "The export file is not available."
