"""Text cleaning, Phase 2 Step 2.

Cleaning is light, not aggressive. Arabic letter variants are standardised to
improve keyword matching without changing meaning. Mixed Arabic and English is
kept exactly as written; nothing is ever translated. The original text is kept
separately so citations show the person exactly what was written.
"""

from __future__ import annotations

import html
import re

from src.ingest.coerce import normalise_digits

# Alef variants (أ إ آ ٱ) collapse to bare alef, and the common ya/ta-marbuta
# variations are standardised. This is the standard normalisation for Arabic
# keyword search and does not change how a reader understands the word.
_ALEF_VARIANTS = "أإآٱ"  # أ إ آ ٱ
_ARABIC_DIACRITICS = re.compile(r"[ً-ٰٟۖ-ۭ]")
_TATWEEL = "ـ"

# Characters that are invisible but not whitespace: right-to-left and left-to-right
# marks, zero-width space and joiners, non-breaking space, byte order mark. Arabic
# text copied between applications collects these, and an invisible character in the
# middle of a word stops any exact match from finding it.
_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]")
_NON_BREAKING_SPACE = "\u00a0"

# Task descriptions written in a rich text editor arrive as HTML. Left in place the
# markup is embedded, shown to the model, and displayed in citations as though a
# person had typed it.
_BLOCK_TAGS = re.compile(r"</?(p|div|br|li|tr|h[1-6])\b[^>]*>", re.IGNORECASE)
_ANY_TAG = re.compile(r"<[^>]+>")

# Elements whose contents are not text a person wrote. Removing only the tags would
# leave the stylesheet body behind as prose: 3,772 real descriptions were pasted out
# of a rich text editor and begin with rules like "p.p1 {margin: 0.0px; font: 14.0px
# 'Geeza Pro'}". Indexed, that is noise competing with the actual task, and shown in
# a citation it is gibberish attributed to the author.
_ELEMENTS_WITH_NON_TEXT_CONTENT = re.compile(
    r"<(style|script|head)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL
)
# Stylesheets that arrive without their <style> wrapper, which happens when the
# paste kept the rule text but not the element.
_BARE_CSS_RULE = re.compile(
    r"^\s*[a-z]+(?:\.[\w-]+)?(?:\s*,\s*[a-z]+(?:\.[\w-]+)?)*\s*\{[^{}]*\}\s*$",
    re.IGNORECASE | re.MULTILINE,
)

_AUTOMATIC_MESSAGE_PATTERNS = [
    re.compile(r"^\s*$"),
    re.compile(r"^\s*(task|تاسك)\s+(created|updated|assigned|closed)\s*$", re.IGNORECASE),
    re.compile(r"^\s*<(joined|left|added|removed)[^>]*>\s*$", re.IGNORECASE),
    re.compile(r"^\s*(status changed|assignee changed|due date changed)\b", re.IGNORECASE),
]


def strip_html(text: str) -> str:
    """Remove markup an editor added, keeping the text and its line structure.

    The design document says to keep the original so a citation shows exactly what
    was written. Markup is not what a person wrote — the editor added it — so
    removing it makes the citation closer to their words, not further from them.
    """
    if "<" not in text and "&" not in text and "{" not in text:
        return text

    # Style and script contents go first. Once the tags are gone there is nothing
    # left to tell a stylesheet apart from a paragraph.
    text = _ELEMENTS_WITH_NON_TEXT_CONTENT.sub("\n", text)
    # Block tags carried a line break; inline tags did not.
    text = _BLOCK_TAGS.sub("\n", text)
    text = _ANY_TAG.sub("", text)
    text = html.unescape(text)
    text = _BARE_CSS_RULE.sub("", text)
    return re.sub(r"\n{3,}", "\n\n", text)


def remove_invisible(text: str) -> str:
    """Drop zero-width and direction marks, and turn non-breaking spaces into spaces."""
    return _INVISIBLE.sub("", text).replace(_NON_BREAKING_SPACE, " ")


def clean_for_display(text: str) -> str:
    """The form shown in citations: the person's words, without editor artefacts.

    Digits and diacritics are left exactly as written, because this is what the
    reader sees and it should match the source.
    """
    return collapse_whitespace(remove_invisible(strip_html(text)))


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
    """Produce the cleaned form used for search. The original is kept elsewhere.

    Arabic-Indic digits become ASCII here but not in the displayed form, so that a
    task written as "التاسك رقم ١٢٣٤" is findable by searching for 1234 while still
    being shown to the reader as it was written.
    """
    return collapse_whitespace(
        normalise_digits(normalise_arabic(remove_invisible(strip_html(text))))
    )


def is_automatic_or_empty(text: str) -> bool:
    """True for messages that carry no information and should be dropped."""
    if not text or not text.strip():
        return True
    # A message that is only markup or invisible characters carries nothing either.
    if not clean_for_display(text).strip():
        return True
    return any(pattern.match(text) for pattern in _AUTOMATIC_MESSAGE_PATTERNS)
