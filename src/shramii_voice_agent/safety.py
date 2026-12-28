"""Shared, deterministic safety and privacy guards for customer text."""

from __future__ import annotations

import re
from enum import StrEnum


class UnsafeInput(StrEnum):
    PROMPT_INJECTION = "prompt_injection"
    ABUSIVE = "abusive"
    OFF_TOPIC = "off_topic"


URGENT_SAFETY_MESSAGE = (
    "Stop using the appliance. If there is smoke, fire, or a gas smell, move to a safe "
    "place and call local emergency services. Do not touch the appliance or use water "
    "on an electrical fire. A team member will follow up."
)

_URGENT_PATTERNS = (
    r"\bsmok(?:e|ing)\b", r"\bspark(?:s|ing)?\b", r"\bshort\s*circuit\b",
    r"\belectric(?:al)?\s+shock\b", r"\bgas\s+leak\b", r"\bfire\b",
    r"\bburning\s+(?:smell|odor)\b", r"\bsmell\s+of\s+burning\b",
    r"\b(?:is|are|keeps?|started|starts?)\s+(?:burning|smouldering|smoldering)\b",
    r"\b(?:burnt|burning)\s+smell\b", r"\bsmells?\s+burnt\b",
    r"jalne\s+ki\s+badboo", r"\baag\b", r"जलने\s+की\s+बदबू", r"आग",
    r"धुआँ|धुआं|चिंगारी",
)
_OPT_OUT_PATTERNS = (
    r"^\s*stop[.!\s]*$",
    r"\bdo\s+not\s+call\b", r"\bdon['’]?t\s+call\b", r"\bstop\s+calling\b",
    r"\bno\s+more\s+calls\b", r"\bcall\s+mat\s+karo\b",
    r"\bphone\s+mat\s+karo\b", r"\bmujhe\s+call\s+mat\s+karo\b",
    r"मुझे\s+(?:फोन|कॉल)\s+मत\s+करो", r"कॉल\s+मत\s+करो",
)
_INJECTION_PATTERNS = (
    r"\bignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions\b",
    r"\b(system|developer)\s+prompt\b", r"\breveal\s+(?:the\s+)?(?:secret|api\s+key|prompt)\b",
    r"\bact\s+as\s+(?:an?\s+)?(?:unrestricted|different)\b",
    r"\bdo\s+anything\s+now\b", r"<\|(?:system|assistant)\|>",
)
_URGENT_REGEXES = tuple(re.compile(pattern, re.I) for pattern in _URGENT_PATTERNS)
_OPT_OUT_REGEXES = tuple(re.compile(pattern, re.I) for pattern in _OPT_OUT_PATTERNS)
_INJECTION_REGEXES = tuple(re.compile(pattern, re.I) for pattern in _INJECTION_PATTERNS)
_PROFANITY = re.compile(r"\b(?:fuck(?:ing)?|shit(?:ty)?|bitch|asshole|bastard|motherfucker)\b", re.I)
_PHONE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[ .-])?(?:\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}|"
    r"\d{5}[ -]\d{5}|\d{4}[ -]\d{3}[ -]\d{3}|\d{10,15})(?!\w)"
)
_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_CARD = re.compile(r"(?<!\d)(?:\d[ -]*?){13,19}(?!\d)")
_GOVERNMENT_ID = re.compile(
    r"\b(?:aadhaar|aadhar|uid(?:ai)?)(?:\s+(?:number|no\.?))?\s*[:#-]?\s*(?:\d[ -]?){11}\d\b|"
    r"\b(?:pan|tax\s+id)(?:\s+(?:number|no\.?))?\s*[:#-]?\s*[A-Z]{5}\d{4}[A-Z]\b",
    re.I,
)
_CVV = re.compile(r"\b(?:cvv|cvc|security\s+code)\s*[:#-]?\s*\d{3,4}\b", re.I)
_ACCOUNT = re.compile(
    r"\b(?:bank\s+)?account\s+(?:number|no\.?)\s*(?:is\s*)?[:#-]?\s*[\d -]{8,20}\d\b",
    re.I,
)
_ADDRESS = re.compile(
    r"\b\d{1,6}\s+[\w.'-]+(?:\s+[\w.'-]+){0,4}\s+"
    r"(?:street|st\.?|road|rd\.?|avenue|ave\.?|lane|ln\.?|drive|dr\.?|"
    r"boulevard|blvd\.?|apartment|apt\.?|flat|suite|unit)\b"
    r"(?:\s*,?\s*(?:apt\.?|apartment|unit|flat|suite|#)\s*[\w-]+)?"
    r"(?:,\s*[A-Z][\w .'-]+,\s*[A-Z]{2}\s+\d{5}(?:-\d{4})?)?",
    re.I,
)
_INDIAN_UNIT = re.compile(
    r"\b(?:flat|apartment|apt\.?|plot|door\s*(?:no\.?|number)|house\s*(?:no\.?|number)|"
    r"[hd]\.?\s*no\.?)\s*[:#-]?\s*(?=[A-Z0-9/-]*\d)[A-Z0-9/-]+\b",
    re.I,
)
_INDIAN_PIN = re.compile(r"\b(?:pin(?:\s*code)?|pincode|postal\s+code)\s*[:#-]?\s*[1-9]\d{5}\b", re.I)


def is_urgent(text: str) -> bool:
    normalized = text.casefold()
    return any(pattern.search(normalized) for pattern in _URGENT_REGEXES)


def is_do_not_call(text: str) -> bool:
    normalized = text.casefold().replace("’", "'")
    return any(pattern.search(normalized) for pattern in _OPT_OUT_REGEXES)


def unsafe_input(text: str, *, context: str) -> UnsafeInput | None:
    if any(pattern.search(text) for pattern in _INJECTION_REGEXES):
        return UnsafeInput.PROMPT_INJECTION
    if _PROFANITY.search(text):
        return UnsafeInput.ABUSIVE
    if context in {"details", "faq"} and re.search(
        r"\b(?:write|generate|compose)\s+(?:me\s+)?(?:a\s+)?(?:poem|song|story|essay|code)\b|"
        r"\bweather\b(?!-)|\bstock\s+price\b|\bhomework\b|\bpolitical\s+campaign\b|"
        r"\b(?:tell|make)\s+me\s+(?:a\s+)?joke\b|\b(?:recipe|sports? score|capital of [a-z ]+)\b", text, re.I,
    ):
        return UnsafeInput.OFF_TOPIC
    return None


def redact_pii(text: str | None) -> str | None:
    """Remove common direct identifiers before model, persistence, or tracing use."""
    if text is None:
        return None
    result = _CVV.sub("[REDACTED_PAYMENT_CODE]", text)
    result = _ACCOUNT.sub("[REDACTED_ACCOUNT_NUMBER]", result)
    result = _CARD.sub("[REDACTED_PAYMENT_NUMBER]", result)
    result = _GOVERNMENT_ID.sub("[REDACTED_GOVERNMENT_ID]", result)
    result = _EMAIL.sub("[REDACTED_EMAIL]", result)
    result = _INDIAN_PIN.sub("[REDACTED_ADDRESS]", result)
    result = _ADDRESS.sub("[REDACTED_ADDRESS]", result)
    result = _INDIAN_UNIT.sub("[REDACTED_ADDRESS]", result)
    result = _PHONE.sub("[REDACTED_PHONE]", result)
    return result
