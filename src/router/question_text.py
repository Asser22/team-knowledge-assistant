"""One spelling of a question, for every pattern in the system to match against.

Arabic is written several ways. "اللي" and "اللى" are the same word with a different
final letter, "السنة" and "السنه" the same word with a different last letter, and
people use both within one sentence. Every pattern here that mentions Arabic was
written with whichever spelling the author happened to type.

The consequence, found by asking "وريني التاسكات اللي خلصتها السنة اللي فاتت", show me
the tasks I completed last year. The period marker in `date_filter` was spelled with
"اللى" and the question used "اللي", so the question was read as naming no period at
all, and the guard that removes an invented date range removed a correct one. The
answer was the person's all time total presented as last year's.

Listing both spellings of every phrase would work until the next phrase. Normalising
instead means a pattern can be written once, in any spelling, and match all of them.
The normalised form is used for matching only; the model always receives the question
as it was typed.

Latin text passes through untouched, so this is safe to apply to every question
regardless of language.
"""

from __future__ import annotations

from src.ingest.clean import normalise_arabic

# Arabic-Indic and extended Arabic-Indic digits, mapped to the Latin ones every
# pattern here is written with.
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def for_matching(text: str) -> str:
    """The form every pattern in this system should be matched against.

    Digits are converted as well as letters, and for the same reason. Python matches
    Arabic-Indic digits with \\d, so "كام تاسك بدأت في ٢٠٢١" contained a four digit
    run and looked like an employee number, while the rule that recognises a year is
    written with the literal characters "19" and "20" and could not see one. The
    question was refused as being about another person.
    """
    return normalise_arabic(text.translate(_DIGITS))
