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
# in written text: an address, spaces around its @ too when a domain follows; and 7 digits or more (Arabic ones too)
# with what people type between them, every dash and a comma right between two digits included, but no date and no
# amount written in thousands (1,250,000). Characters nobody sees (direction marks, zero-width ones, an emoji's
# selectors) and the stroke that stretches an Arabic word may stand anywhere in all of these
_ADDRESS_IN_TEXT = re.compile(
    r"(?<![^\s@\uff20<>(),;:])[^\s@\uff20<>(),;:]++"
    r"(?:[@\uff20][^\s@\uff20<>(),;:]+"
    r"|\s{0,3}(?:[@\uff20]|[(\[]\s?(?i:at)\s?[)\]])\s{0,3}[^\s@\uff20<>(),;:.]+\.[^\s@\uff20<>(),;:]+)"
)
_UNSEEN = r"[\u00ad\u061c\u0640\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufe00-\ufe0f\ufeff]*+"
# a date; ~ is _UNSEEN, {0} and {1} are the numbers of its two groups
_DATE = (
    r"(?:(?:19|20)\d\d~([-/.])~\d\d?~\{0}~\d\d?"
    r"|\d\d?~([-/.])~\d\d?~\{1}~(?:19|20)\d\d)(?!~[-/.]?~\d)"
)


def _in_text(pattern: str) -> re.Pattern:
    return re.compile(pattern.replace("~", _UNSEEN))


# an address written for people only: "name [at] site [dot] com", "name @ site dot com", "name at site dot com", or in
# Arabic. A site always has its dot ("Look (at) this" is none). A lone point between spaces is one only after an "at" in
# brackets: elsewhere people end sentences so. "At" without brackets is a plain word too, so what follows must have a
# dot spelled out and letters after its last one ("at the dot com bubble" and "at 5 dot 30" are none). Every run of
# letters is taken whole (++): the stroke that stretches a word is both a letter and unseen, and giving letters back
# takes long
_AT, _DOT = r"(?:at|آت|أت|ات)", r"(?:dot|دوت|نقطة|نقطه)"
_OPEN, _CLOSE = r"~\s{0,3}~[\[({<]~\s{0,3}~", r"~\s{0,3}~[\])}>]~\s{0,3}~"
_WORD_DOT = rf"(?:{_OPEN}(?:{_DOT}|\.){_CLOSE}|~\s{{1,3}}~{_DOT}~\s{{1,3}}~)"
_ANY_DOT = rf"(?:{_WORD_DOT}|\.|~\s{{1,3}}~\.~\s{{1,3}}~)"
_SITE = r"(?!(?:the|a|an|our|my|this|that|your|his|her|their|its)\s)[\w.-]++"
_LAST = r"(?=[\w-]*[^\W\d_])[\w-]++"
_SPELLED_ADDRESS = re.compile(
    (
        rf"(?<![\w.+-])[\w.+-]++(?:{_OPEN}{_AT}{_CLOSE}[\w-]++(?:{_ANY_DOT}[\w-]++)+"
        rf"|~\s{{0,3}}~[@\uff20]~\s{{0,3}}~[\w.-]++(?:{_WORD_DOT}[\w.-]++)*{_WORD_DOT}{_LAST}"
        rf"|~\s{{1,3}}~{_AT}~\s{{1,3}}~{_SITE}(?:{_WORD_DOT}[\w.-]++)*{_WORD_DOT}{_LAST})"
    ).replace("~", _UNSEEN),
    re.IGNORECASE,
)
_NUMBER_IN_TEXT = _in_text(
    r"(?P<keep>" + _DATE.format(2, 3) + r"|(?<!\d)[1-9\u0661-\u0669]\d{0,2}(?:~[,\u066c]~\d{3})+(?!~[,\u066c]?~\d))"
    r"|(?:\+~)?\d(?:~(?:(?:[\s\-\u2010-\u2015\u2212\ufe58\ufe63\uff0d_()./*\u00b7\u2022\x7e]~){0,6}"
    r"|[,\u060c\u066c]~)\d){6,}"
)
# any other sign also stands in times, tables, lists, sums and ids, so between groups it makes a number only of a + and
# 8 digits or more, or of groups that together are one (``_numbers_in_groups``). A time and a date are kept
_SIGNS = r"~(?:[\W_]~){0,8}"
_NOT_A_DATE = (
    # it ends before a date
    r"(?!(?:(?:19|20)\d\d~[-/.]~\d\d?~[-/.]~\d\d?|\d\d?~[-/.]~\d\d?~[-/.]~(?:19|20)\d\d)(?!\d))"
)
_SPLIT_NUMBER_IN_TEXT = _in_text(
    r"(?P<keep>(?<!\d)(?:" + _DATE.format(2, 3) + r"|\d\d?~([:|])~\d\d?~\4~(?:19|20)\d\d(?!~[:|]?~\d)"
    r"|(?<!\d:)\d\d?~:~\d\d(?:~:~\d\d)?(?!~:?~\d)))"
    rf"|\+~\d(?:{_SIGNS}{_NOT_A_DATE}\d){{7,}}"
)
_GROUP = re.compile(r"\d+")
_ONLY_SIGNS = _in_text(_SIGNS)
# an Egyptian mobile, with its 0, 20 or 0020; a number with the 0 of its area (03 123 4567); 00 and a country
_WHOLE_NUMBER = re.compile(r"(?:(?:00)?20)?01[0125]\d{8}|(?:00)?201[0125]\d{8}|0[2-9]\d{7,8}|00[1-9]\d{8,13}")
_SHORTEST, _LONGEST = 9, 16


def _numbers_in_groups(text: str, kept: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Where groups of digits with nothing but signs between them are one phone number when read together, however it
    is cut: 0100 | 555 | 0123. ``kept``: the times and dates, whose digits are in no number."""
    inside = {place for start, end in kept for place in range(start, end)}
    groups = []  # its place, its digits, and whether nothing but signs stands between it and the group before
    before = None
    for hit in _GROUP.finditer(text):
        start, end = hit.span()
        joined = before is not None and _ONLY_SIGNS.fullmatch(text, before, start) is not None
        # a longer one is in no phone number: its digits are not read
        digits = "".join(str(int(one)) for one in hit.group()) if end - start <= _LONGEST else ""
        groups.append((start, end, digits, joined))
        before = end
    found = []
    for first, (begin, _, _, _) in enumerate(groups):
        whole = ""
        for start, end, digits, joined in groups[first : first + _LONGEST]:
            if start in inside or not digits or len(whole) + len(digits) > _LONGEST or (whole and not joined):
                break
            whole += digits
            if len(whole) >= _SHORTEST and _WHOLE_NUMBER.fullmatch(whole):
                found.append((begin, end))
    return found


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
    """``text`` with every phone number and email address in it, one spelled out ("name [at] site [dot] com") too,
    replaced by ``•••``: for a list of many leads, where a contact somebody typed into a note would be read outside the
    reveal, its budget and its audit event."""
    # all of them on the text as written: one that hides first would leave half of what another finds (0100@555@0123)
    spans, kept = [], []
    for one in (_ADDRESS_IN_TEXT, _SPELLED_ADDRESS):
        spans += [hit.span() for hit in one.finditer(text)]
    for one in (_NUMBER_IN_TEXT, _SPLIT_NUMBER_IN_TEXT):
        for hit in one.finditer(text):
            (spans if hit.group("keep") is None else kept).append(hit.span())
    spans += _numbers_in_groups(text, kept)
    spans.sort()
    parts, end = [], 0
    for start, stop in spans:
        if start >= end:
            parts += [text[end:start], MASK * 3]
        end = max(end, stop)
    return "".join(parts) + text[end:]
