"""Find application deadlines in page text (English and Norwegian).

Only dates that appear shortly after a deadline cue ("deadline", "apply by",
"søknadsfrist"...) count, so random dates on a page (news, events) are ignored.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

MONTHS = {
    # English
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
    # Norwegian
    "januar": 1, "februar": 2, "mars": 3, "mai": 5, "juni": 6, "juli": 7,
    "oktober": 10, "okt": 10, "desember": 12, "des": 12,
}
_MONTH = r"(?P<mon>" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"

CUES = re.compile(
    r"(deadline|closing date|closes|close[sd]? on|apply by|apply before|applications? (?:are |is )?due|"
    r"due date|due by|submission date|submit by|applications? must be (?:received|submitted)|"
    r"application period ends|søknadsfrist|siste frist|frist)",
    re.IGNORECASE,
)

# 15 October 2026 | 15. oktober 2026 | 15th Oct, 2026 | 15 Oct
_D_M_Y = re.compile(rf"\b(?P<day>[0-3]?\d)(?:st|nd|rd|th)?\.?\s+(?:of\s+)?{_MONTH}(?:,?\s+(?P<year>20\d\d))?\b", re.I)
# October 15, 2026 | Oct 15 2026 | October 15
_M_D_Y = re.compile(rf"\b{_MONTH}\s+(?P<day>[0-3]?\d)(?:st|nd|rd|th)?(?:,?\s+(?P<year>20\d\d))?\b", re.I)
# 2026-10-15
_ISO = re.compile(r"\b(?P<year>20\d\d)-(?P<mon>[01]\d)-(?P<day>[0-3]\d)\b")
# 15.10.2026 (European numeric)
_DOTS = re.compile(r"\b(?P<day>[0-3]?\d)\.(?P<mon>[01]?\d)\.(?P<year>20\d\d)\b")

WINDOW = 140  # characters after a cue to look for a date


@dataclass
class Deadline:
    date: date
    status: str          # "open" | "passed"
    recurring: bool      # True when the page gave no year (e.g. "Deadline: 1 February")


def _mk(year, mon, day) -> date | None:
    try:
        return date(int(year), int(mon), int(day))
    except (ValueError, TypeError):
        return None


def _dates_in(text: str, today: date) -> list[tuple[int, date, bool]]:
    """All dates in text as (position, date, recurring)."""
    found = []
    for rx in (_D_M_Y, _M_D_Y):
        for m in rx.finditer(text):
            mon = MONTHS.get(m.group("mon").lower().rstrip("."))
            if not mon:
                continue
            if m.group("year"):
                d = _mk(m.group("year"), mon, m.group("day"))
                if d:
                    found.append((m.start(), d, False))
            else:  # no year: assume the next occurrence (annual deadlines)
                d = _mk(today.year, mon, m.group("day"))
                if d and d < today:
                    d = _mk(today.year + 1, mon, m.group("day"))
                if d:
                    found.append((m.start(), d, True))
    for rx in (_ISO, _DOTS):
        for m in rx.finditer(text):
            d = _mk(m.group("year"), m.group("mon"), m.group("day"))
            if d:
                found.append((m.start(), d, False))
    return found


def find_deadline(text: str, today: date | None = None) -> Deadline | None:
    """Return the most plausible deadline in the text, or None if there is no
    date near a deadline cue."""
    if not text:
        return None
    today = today or date.today()
    candidates: list[tuple[date, bool]] = []
    for cue in CUES.finditer(text):
        window = text[cue.end(): cue.end() + WINDOW]
        dates = sorted(_dates_in(window, today))
        if dates:  # only the first date after each cue
            candidates.append((dates[0][1], dates[0][2]))
    if not candidates:
        return None
    upcoming = sorted(c for c in candidates if c[0] >= today)
    if upcoming:
        d, rec = upcoming[0]
        return Deadline(d, "open", rec)
    d, rec = max(candidates)
    return Deadline(d, "passed", rec)
