"""A prospect's contacts: normalised, encrypted, digested and masked (docs/design/crm.md §2.6).

- **Normalised first**, so the same number or address always gives the same digest: phone numbers to E.164 (Egypt
  ``+20`` when no country code is typed: a leading single ``0`` is the national prefix; ``00`` is the international
  one; Arabic-Indic digits are read as digits), email addresses trimmed and lower-cased.
- **Encrypted** with ``vault.services.encrypt`` under DATA_KEK, AAD ``crm_prospect|<row id>|<field>|<key version>``:
  a ciphertext copied to another prospect or another field does not decrypt.
- **Digested** with ``vault.services.keyed_digest``: purpose ``crm.phone`` for phone AND WhatsApp (a number matches
  across the two fields), ``crm.email`` for email. A search computes the digest under every key of the ring, so rows
  written before a DATA_KEK rotation are still found.
- **Masked** for the detail: the last two digits of a number, the first character of an address.

Nothing here logs, and no error message repeats the value it refused.
"""

from __future__ import annotations

import re

from django.core.exceptions import ValidationError
from django.core.validators import EmailValidator

from vault import services as vault

TABLE = "crm_prospect"
PURPOSES = {"phone": "crm.phone", "whatsapp": "crm.phone", "email": "crm.email"}
DEFAULT_COUNTRY = "20"  # Egypt, when no country code is typed (§2.1)
MASK = "•"  # •

_SEPARATORS = re.compile("[\\s\\-().\u00a0/]")
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "0123456789" * 2)
_E164_DIGITS = re.compile(r"[1-9][0-9]{7,14}")
_email = EmailValidator()
# in written text: an address; and 7 digits or more (Arabic ones too) with what people type between them, every dash
# and a comma right between two digits included, but no date and no amount written in thousands (1,250,000). Characters
# nobody sees (direction marks, zero-width ones) may stand anywhere in all of these: Arabic text is full of them
_ADDRESS_IN_TEXT = re.compile(r"(?<![^\s@<>(),;:])[^\s@<>(),;:]++@[^\s@<>(),;:]+")
_UNSEEN = r"[\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff]*+"
# a date; ~ is _UNSEEN, {0} and {1} are the numbers of its two groups
_DATE = (
    r"(?:(?:19|20)\d\d~([-/.])~\d\d?~\{0}~\d\d?"
    r"|\d\d?~([-/.])~\d\d?~\{1}~(?:19|20)\d\d)(?!~[-/.]?~\d)"
)


def _in_text(pattern: str) -> re.Pattern:
    return re.compile(pattern.replace("~", _UNSEEN))


_NUMBER_IN_TEXT = _in_text(
    r"(?P<keep>" + _DATE.format(2, 3) + r"|(?<!\d)[1-9\u0661-\u0669]\d{0,2}(?:~[,\u066c]~\d{3})+(?!~[,\u066c]?~\d))"
    r"|(?:\+~)?\d(?:~(?:(?:[\s\-\u2010-\u2015\u2212_()./]~){0,3}|[,\u060c\u066c]~)\d){6,}"
)
# a colon or a bar also stands in times, tables and ids, so with one of them only what starts as a phone number does is
# one: +, 0 or Egypt's 20 1.., with as many digits as such a number has. A time and a date are stepped over whole, and
# a number ends before a date
_GAP = (
    r"~(?:(?:[\s\-\u2010-\u2015\u2212_()./:|]~){0,3}|[,\u060c\u066c]~)"
    r"(?!(?:(?:19|20)\d\d~[-/.]~\d\d?~[-/.]~\d\d?|\d\d?~[-/.]~\d\d?~[-/.]~(?:19|20)\d\d)(?!\d))"
)
_START = r"(?<!\d)(?<!\d[,\u066c])"  # not inside a number, nor in the thousands of an amount
_ZERO, _ONE, _TWO = "[0\u0660\u06f0]", "[1\u0661\u06f1]", "[2\u0662\u06f2]"
_SPLIT_NUMBER_IN_TEXT = _in_text(
    r"(?P<keep>(?<!\d)(?:" + _DATE.format(2, 3) + r"|\d\d?~([:|])~\d\d?~\4~(?:19|20)\d\d(?!~[:|]?~\d)"
    r"|\d\d?~:~\d\d(?:~:~\d\d)?(?!~:?~\d)))"
    rf"|\+~\d(?:{_GAP}\d){{7,}}"
    rf"|{_START}(?={_ZERO}~\d(?:~\d|{_GAP}\d{{3}}))\d(?:{_GAP}\d){{9,}}"
    rf"|{_START}(?={_TWO}~{_ZERO}{_GAP}{_ONE}~\d~\d)\d(?:{_GAP}\d){{11,}}"
)


class InvalidContact(ValueError):
    """The value is not a phone number or an email address the panel accepts (the message never repeats it)."""


def normalize_phone(raw: str) -> str:
    text = _SEPARATORS.sub("", (raw or "").translate(_ARABIC_DIGITS))
    if not text:
        return ""
    if text.startswith("+"):
        digits = text[1:]
    elif text.startswith("00"):
        digits = text[2:]
    elif text.startswith("0"):
        digits = DEFAULT_COUNTRY + text[1:]
    else:
        digits = DEFAULT_COUNTRY + text
    if not digits.isascii() or not _E164_DIGITS.fullmatch(digits):
        raise InvalidContact("Enter a phone number with its country code (+...), or an Egyptian number.")
    return "+" + digits


def normalize_email(raw: str) -> str:
    text = (raw or "").strip().lower()
    if not text:
        return ""
    if len(text) > 254:
        raise InvalidContact("Enter a valid email address.")
    try:
        _email(text)
    except ValidationError:
        raise InvalidContact("Enter a valid email address.") from None
    return text


def normalize(field: str, raw: str) -> str:
    return normalize_email(raw) if field == "email" else normalize_phone(raw)


def digest(field: str, value: str) -> str:
    """The stored digest of a normalised value (the ring's current key)."""
    return vault.keyed_digest(PURPOSES[field], value)


def candidates(field: str, value: str) -> list[str]:
    """Every digest ``value`` may be stored under: one per key of the DATA_KEK ring."""
    purpose = PURPOSES[field]
    return sorted(f"{key_id}${vault.keyed_mac(purpose, key_id, value.encode())}" for key_id in vault.key_ids())


def seal(row_id, field: str, value: str) -> dict:
    """The model fields that store ``value`` (normalised) for ``field`` of the prospect ``row_id``; an empty value
    clears them."""
    if not value:
        return {
            f"{field}_key_version": None,
            f"{field}_nonce": None,
            f"{field}_ciphertext": None,
            f"{field}_digest": "",
        }
    sealed = vault.encrypt(value.encode(), table=TABLE, row_id=str(row_id), field=field)
    return {
        f"{field}_key_version": sealed.key_version,
        f"{field}_nonce": sealed.nonce,
        f"{field}_ciphertext": sealed.ciphertext,
        f"{field}_digest": digest(field, value),
    }


def unseal(prospect, field: str) -> str | None:
    """The plaintext of ``field``, or None when it is not set. Raises ``vault.DecryptionError`` on a tampered or moved
    value."""
    if not getattr(prospect, f"{field}_digest"):
        return None
    value = vault.EncryptedValue(
        getattr(prospect, f"{field}_key_version"),
        bytes(getattr(prospect, f"{field}_nonce")),
        bytes(getattr(prospect, f"{field}_ciphertext")),
        "",
    )
    return vault.decrypt(value, table=TABLE, row_id=str(prospect.pk), field=field).decode()


def matches(prospect, field: str, value: str) -> bool:
    """True if ``field`` of ``prospect`` holds ``value`` (normalised), compared through the digest."""
    stored = getattr(prospect, f"{field}_digest")
    if not stored or not value:
        return not stored and not value
    return vault.verify_digest(PURPOSES[field], value, stored)


def mask(field: str, value: str | None) -> str | None:
    if not value:
        return None
    if field == "email":
        return value[0] + MASK * 3 + "@" + MASK * 3
    return MASK * 4 + " " + value[-2:]


def hide_in_text(text: str) -> str:
    """``text`` with every phone number and email address in it replaced by ``•••``: for a list of many leads, where a
    contact somebody typed into a note would be read outside the reveal, its budget and its audit event."""
    text = _ADDRESS_IN_TEXT.sub(MASK * 3, text)
    patterns = (_NUMBER_IN_TEXT, _SPLIT_NUMBER_IN_TEXT)
    spans = sorted(hit.span() for one in patterns for hit in one.finditer(text) if hit.group("keep") is None)
    parts, end = [], 0
    for start, stop in spans:
        if start >= end:
            parts += [text[end:start], MASK * 3]
        end = max(end, stop)
    return "".join(parts) + text[end:]
