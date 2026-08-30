"""Words that mean the same thing to more than one guard.

Arabic has many verbs for finishing, and two separate guards need to recognise them.
`state_filter` reads them as naming a state, so that a completed condition the model
wrote is not stripped as unasked for. `identity_filter` reads them as the person
saying they did the work themselves, so that the assignee condition is not stripped
either. They are the same verbs, read two ways.

They were written out twice, and the two lists drifted. Asked "كام مهمه انا انجزت",
the model produced exactly the right query and both guards took a condition out of it,
because انجزت was in neither list: 2,665 where the answer is 1,731. Extending one list
moved the answer to 1,989, which is a different wrong number and the reason this file
exists.

Only verbs that can mean nothing but finishing are here, and the first draft was wrong
about that. عملت and عملتها mean made or did, and "كام تاسك انا اللي عملتها" is a
question about tasks the person created: reading it as completion took 20,147 down to
13. A verb that also means something else belongs in neither guard, because both of
them act on it by removing a condition, and a wrong removal is silent.
"""

from __future__ import annotations

# Finishing, in the forms people write. Stems and inflections rather than a grammar:
# the list is matched against normalised question text, not parsed.
ARABIC_COMPLETION_VERBS = (
    "خلص",
    "خلصت",
    "خلصتها",
    "خلصانه",
    "انهيت",
    "أنهيت",
    "انجز",
    "انجزت",
    "انجزتها",
    "أنجز",
    "أنجزت",
    "نفذت",
    "اتممت",
    "أتممت",
    "قفلت",
    "اقفلت",
    "سلمت",
)


def arabic_completion_alternatives() -> str:
    """The verbs as one regular expression alternation."""
    return "|".join(ARABIC_COMPLETION_VERBS)
