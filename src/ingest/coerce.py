"""Turning what a real export contains into what the internal format expects.

Every function here exists because a plausible export breaks validation without it,
or worse, passes validation with the wrong value. Each was confirmed against the
actual behaviour rather than guessed at.

The dangerous ones are the silent cases. A rejected record stops the run and gets
looked at. A date that parses to 1970 does not stop anything: it just makes every
date question wrong, quietly, and nothing looks broken.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

# Strings an export writes to mean "no value". A CSV has no way to say null, so it
# says something, and which something depends on the tool that wrote it.
EMPTY_MARKERS = {
    "",
    "-",
    "--",
    "null",
    "none",
    "nil",
    "n/a",
    "na",
    "nan",
    "nat",
    "\\n",
    "(null)",
    "undefined",
}

# Excel counts days from 1899-12-30, which absorbs its 1900 leap year bug.
_EXCEL_EPOCH = datetime(1899, 12, 30, tzinfo=UTC)

# An Excel date serial for any plausible business date. 20000 is 1954, 60000 is 2064.
# Unix seconds for the 2020s are around 1.7e9 and milliseconds around 1.7e12, so the
# three ranges are far apart and cannot be confused.
_EXCEL_SERIAL_RANGE = (20_000, 60_000)

# Arabic-Indic and Eastern Arabic-Indic digits, which appear in Arabic text and in
# dates written by hand. Left as-is they are not digits to any parser.
_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def is_empty(value: object) -> bool:
    """True when a value means "nothing", however the export chose to write it."""
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip().lower() in EMPTY_MARKERS
    # NaN, which is what pandas produces for an empty spreadsheet cell.
    return isinstance(value, float) and value != value


def coerce_id(value: object) -> str | None:
    """An identifier as a string, however the export typed it.

    A SQL or JSON export writes `"task_id": 1234` as a number, and a spreadsheet
    turns integer columns into floats, so the same id arrives as 1234, "1234", or
    1234.0. Without this, a numeric id column stops ingestion at the first record.
    """
    if is_empty(value):
        return None
    if isinstance(value, bool):  # bool is an int subclass; an id is never a bool
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        # 1234.0 is the integer 1234 written by a spreadsheet, not a decimal id.
        return str(int(value)) if value.is_integer() else str(value)
    return str(value).strip()


def normalise_digits(text: str) -> str:
    """Convert Arabic-Indic digits to ASCII so they can be parsed and matched."""
    return text.translate(_ARABIC_DIGITS)


def coerce_datetime(value: object, dayfirst: bool = True) -> datetime | None:
    """A timestamp from any of the shapes a real export uses.

    Returns None for anything meaning "no value", so optional fields like closed_at
    survive a CSV that writes them as an empty cell or the word NULL.

    dayfirst applies only to ambiguous numeric dates like 02/03/2026. It defaults to
    day first because that is the convention in Egypt, and because guessing wrong
    here silently shifts dates rather than failing. Confirm which it is in Phase 0
    and set it deliberately.
    """
    if is_empty(value):
        return None

    if isinstance(value, datetime):
        return value

    # Firebase writes a timestamp as an object, in one of two shapes depending on
    # which client exported it.
    if isinstance(value, dict):
        for seconds_key, nanos_key in (("_seconds", "_nanoseconds"), ("seconds", "nanos")):
            if seconds_key in value:
                seconds = float(value[seconds_key]) + float(value.get(nanos_key) or 0) / 1e9
                return datetime.fromtimestamp(seconds, tz=UTC)
        return None

    if isinstance(value, bool):
        return None

    if isinstance(value, int | float):
        return _from_number(float(value))

    text = normalise_digits(str(value).strip())
    if not text or text.lower() in EMPTY_MARKERS:
        return None

    # A number that arrived as a string, which is what CSV gives for every column.
    try:
        return _from_number(float(text))
    except ValueError:
        pass

    return _from_text(text, dayfirst=dayfirst)


def _from_number(number: float) -> datetime | None:
    """A numeric timestamp, deciding which kind it is by magnitude.

    The three conventions are orders of magnitude apart, so this is a reliable
    distinction rather than a guess. Getting it wrong is the silent failure worth
    preventing: an Excel serial read as Unix seconds lands in 1970, and every date
    question then returns nothing without any error.
    """
    if _EXCEL_SERIAL_RANGE[0] <= number <= _EXCEL_SERIAL_RANGE[1]:
        return _EXCEL_EPOCH + timedelta(days=number)

    if number > 1e17:  # nanoseconds
        return datetime.fromtimestamp(number / 1e9, tz=UTC)
    if number > 1e14:  # microseconds
        return datetime.fromtimestamp(number / 1e6, tz=UTC)
    if number > 1e11:  # milliseconds, which is what Firebase and JavaScript use
        return datetime.fromtimestamp(number / 1e3, tz=UTC)
    if number > 1e8:  # seconds
        return datetime.fromtimestamp(number, tz=UTC)

    # Too small to be any epoch and outside the Excel range. Refusing is right:
    # inventing a date from it would be worse than saying the field is unusable.
    return None


# SQL Server's datetime2(7) writes seven fractional digits, e.g.
# 2019-04-08T23:20:00.0000000. fromisoformat accepts at most six, so the tail is
# trimmed rather than the whole timestamp being rejected.
_LONG_FRACTION = re.compile(r"(\.\d{6})\d+")


def _from_text(text: str, dayfirst: bool) -> datetime | None:
    # Try the text as it stands first. Anything already ISO 8601 parses here, and
    # that covers most real exports. Rewriting separators before trying this is how
    # a valid timestamp gets mangled: replacing "." to help with dates like
    # 02.03.2026 turns 23:20:00.0000000 into 23:20:00-0000000, which parses as
    # nothing at all.
    candidate = _LONG_FRACTION.sub(r"\1", text.replace("Z", "+00:00"))
    for attempt in (candidate, candidate.replace(" ", "T", 1)):
        try:
            return datetime.fromisoformat(attempt)
        except ValueError:
            continue

    # Only now rewrite separators, for the formats that are not ISO at all.
    normalised = candidate.replace("/", "-").replace(".", "-")
    if " " in normalised and "T" not in normalised:
        normalised = normalised.replace(" ", "T", 1)

    try:
        return datetime.fromisoformat(normalised)
    except ValueError:
        pass

    for pattern in _patterns(dayfirst):
        try:
            return datetime.strptime(normalised, pattern)
        except ValueError:
            continue
    return None


def _patterns(dayfirst: bool) -> list[str]:
    ambiguous = (
        ["%d-%m-%Y", "%d-%m-%YT%H:%M:%S", "%d-%m-%YT%H:%M", "%d-%m-%y"]
        if dayfirst
        else ["%m-%d-%Y", "%m-%d-%YT%H:%M:%S", "%m-%d-%YT%H:%M", "%m-%d-%y"]
    )
    return [
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
        *ambiguous,
        "%d-%b-%Y",
        "%d-%B-%Y",
        "%b-%d-%Y",
    ]
