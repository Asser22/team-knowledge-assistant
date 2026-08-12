"""Text cleaning, Phase 2 Step 2.

Cleaning is light, not aggressive. Arabic letter variants are standardised to
improve keyword matching without changing meaning. Mixed Arabic and English is
kept exactly as written; nothing is ever translated. The original text is kept
separately so citations show the person exactly what was written.
"""

from __future__ import annotations

import re

# Alef variants (أ إ آ ٱ) collapse to bare alef, and the common ya/ta-marbuta
# variations are standardised. This is the standard normalisation for Arabic
# keyword search and does not change how a reader understands the word.
_ALEF_VARIANTS = "أإآٱ"  # أ إ آ ٱ
_ARABIC_DIACRITICS = re.compile(r"[ً-ٰٟۖ-ۭ]")
_TATWEEL = "ـ"

_AUTOMATIC_MESSAGE_PATTERNS = [
    re.compile(r"^\s*$"),
    re.compile(r"^\s*(task|تاسك)\s+(created|updated|assigned|closed)\s*$", re.IGNORECASE),
    re.compile(r"^\s*<(joined|left|added|removed)[^>]*>\s*$", re.IGNORECASE),
    re.compile(r"^\s*(status changed|assignee changed|due date changed)\b", re.IGNORECASE),
]


def normalise_arabic(text: str) -> str:
    """Standardise Arabic letter forms. Does not touch Latin characters."""
    for variant in _ALEF_VARIANTS:
        text = text.replace(variant, "ا")  # ا
    text = text.replace("ى", "ي")  # ى -> ي
    text = text.replace("ة", "ه")  # ة -> ه
    text = text.replace(_TATWEEL, "")
    text = _ARABIC_DIACRITICS.sub("", text)
    return text


def collapse_whitespace(text: str) -> str:
    return re.sub(r"[ \t]+", " ", text).strip()


def clean_text(text: str) -> str:
    """Produce the cleaned form used for search. The original is kept elsewhere."""
    return collapse_whitespace(normalise_arabic(text))


def is_automatic_or_empty(text: str) -> bool:
    """True for messages that carry no information and should be dropped."""
    if not text or not text.strip():
        return True
    return any(pattern.match(text) for pattern in _AUTOMATIC_MESSAGE_PATTERNS)
