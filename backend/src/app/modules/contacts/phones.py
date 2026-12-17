"""Phone numbers: everything we store is E.164 (``+`` then up to 15 digits, no spaces).

People type numbers in many ways (``0300 1234567``, ``+92-300-1234567``, ``92 300 1234567``).
``phonenumbers`` (Google's libphonenumber rules) turns them into one canonical form, so the
same customer is found whichever way the number was written.

A number without ``+`` or ``00`` is ambiguous: ``03001234567`` is a Pakistani mobile only if
we know the file is Pakistani. So national numbers need a default country; without one they
are rejected rather than guessed.
"""

from __future__ import annotations

from dataclasses import dataclass

import phonenumbers
from phonenumbers import NumberParseException, PhoneNumberFormat

_MAX_INPUT = 64


@dataclass(frozen=True, slots=True)
class PhoneProblem:
    code: str  # PHONE_INVALID | PHONE_NEEDS_COUNTRY | PHONE_TOO_LONG


def normalize_phone(raw: str, default_region: str | None = None) -> str | PhoneProblem:
    """Return the E.164 form, or the reason the text is not a usable phone number.

    A leading apostrophe is dropped: our own exports add one so spreadsheets do not treat
    ``+92...`` as a formula, and a re-import must still read the number.
    """
    text = raw.strip().lstrip("'").strip()
    if len(text) > _MAX_INPUT:
        return PhoneProblem("PHONE_TOO_LONG")
    if text.startswith("00"):
        text = "+" + text[2:]
    has_country = text.startswith("+")
    if not has_country and default_region is None:
        return PhoneProblem("PHONE_NEEDS_COUNTRY")
    try:
        number = phonenumbers.parse(text, None if has_country else default_region)
    except NumberParseException:
        return PhoneProblem("PHONE_INVALID")
    if not phonenumbers.is_valid_number(number):
        return PhoneProblem("PHONE_INVALID")
    return phonenumbers.format_number(number, PhoneNumberFormat.E164)


def e164_from_wa_id(wa_id: str) -> str | None:
    """WhatsApp IDs are the number's digits without ``+``. Returns None if they are not a valid
    number (a WA_ID is not guaranteed to be one forever, so this never raises)."""
    result = normalize_phone("+" + wa_id)
    return result if isinstance(result, str) else None


def wa_id_from_e164(e164: str) -> str:
    return e164.removeprefix("+")


def is_supported_region(region: str) -> bool:
    return region.upper() in phonenumbers.SUPPORTED_REGIONS
