"""Pull the useful facts out of an opportunity page, no AI needed:
deadline, amount, a one-line description, who can apply, and warning flags."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

from bs4 import BeautifulSoup

from .deadlines import find_deadline

# --- amounts -------------------------------------------------------------------
_NUM = r"\d{1,3}(?:[ ,.\u00a0]\d{3})+(?:[.,]\d{2})?|\d+(?:[.,]\d+)?\s?[kK]\b|\d{2,7}"
_CUR = r"£|\$|€|US\$|USD|EUR|GBP|NOK|SEK|DKK|CHF|CAD|AUD|kr\.?"
AMOUNT = re.compile(
    rf"(?:(?P<pre>up to|maximum of|max\.?|a maximum of|of up to|grants? of|awards? of|"
    rf"stipends? of|inntil|opptil|maks(?:imalt)?)\s+)?"
    rf"(?:(?P<cur1>{_CUR})\s?(?P<n1>{_NUM})|(?P<n2>{_NUM})\s?(?P<cur2>{_CUR}|euros?|kroner|dollars|pounds))",
    re.IGNORECASE,
)
AMOUNT_CUE = re.compile(r"up to|maximum|award|grant|stipend|bursary|funding|support|fellowship|"
                        r"inntil|opptil|tildel|støtte|stipend", re.IGNORECASE)

# --- who can apply ---------------------------------------------------------------
ELIG_CUE = re.compile(
    r"\b(eligib\w*|open to|who can apply|applicants must|applicant must|must be (?:a|an|enrolled|registered|based|member|affiliated|employed)|"
    r"must hold|must have|"
    r"restricted to|limited to|available to|aimed at|intended for|kan søke|søkere må|målgruppe)\b",
    re.IGNORECASE,
)

# --- warning flags (phrase -> short label) ----------------------------------------------
FLAGS = [
    (r"members? only|must be (?:[\w-]+ ){0,3}members?\b|membership (?:is )?required|"
     r"(?:join|become a member)[^.]{0,40}to apply|open (?:only )?to (?:[\w-]+ ){0,3}members", "members only"),
    (r"(?:UK|United Kingdom)[- ]based|based (?:at|in) (?:a )?UK|UK (?:universit|institution|higher education)",
     "UK-based only"),
    (r"(?:US|U\.S\.|American) (?:academic )?institutions?|enrolled (?:at|in) (?:a |an )?(?:US|U\.S\.)|"
     r"(?:US|U\.S\.) citizens? or permanent residents?", "US-based / US citizens"),
    (r"Canad(?:a|ian)[- ](?:based|institutions?|universit)|Canadian citizens?", "Canada only"),
    (r"(?:low|lower)[- ](?:and|or|to)[- ]middle[- ]income|LMICs?\b|developing countr(?:y|ies)|"
     r"Inclusiveness Target Countr", "LMIC / ITC applicants"),
    (r"undergraduates? only|undergraduate students", "undergraduates"),
    (r"(?:postdoc(?:toral)?|post-doctoral)s? only|must (?:hold|have) (?:a|completed (?:a|their)) (?:PhD|doctorate)|"
     r"already been awarded their doctorate", "needs a PhD already"),
    (r"(?:master'?s|masters) students? only", "master's only"),
    (r"nominat(?:ed|ion) (?:by|from)|by nomination only", "by nomination"),
]
_FLAG_RX = [(re.compile(p, re.IGNORECASE), label) for p, label in FLAGS]

_SENT = re.compile(r"(?<=[.!?])\s+(?=[A-ZÆØÅ0-9])")


@dataclass
class Details:
    deadline: str = ""
    deadline_note: str = ""
    deadline_status: str = ""        # open | passed | ""
    amount: str = ""
    summary: str = ""
    eligibility: str = ""
    flags: list[str] = field(default_factory=list)


def _clip(s: str, n: int) -> str:
    s = " ".join(s.split())
    return s if len(s) <= n else s[: n - 1].rsplit(" ", 1)[0] + "…"


_RANGE_BEFORE = re.compile(r"(?:between|from)\s+(\d[\d ,.]*)\s+(?:and|to|-|–)\s+$", re.IGNORECASE)


def _display(m: re.Match, text: str) -> str:
    """'of up to £2,000' -> 'up to £2,000'; 'grant of NOK 35 000' -> 'NOK 35 000';
    'between 4500 and 6500 NOK' -> '4500–6500 NOK'."""
    body = m.group(0)[len(m.group("pre")):].strip() if m.group("pre") else m.group(0).strip()
    pre = (m.group("pre") or "").lower()
    rng = _RANGE_BEFORE.search(text[max(0, m.start() - 40): m.start()])
    if rng:
        return f"{rng.group(1).strip()}–{body}".strip(" .,")
    if "up to" in pre or pre.startswith(("max", "a max", "inntil", "opptil", "maks")):
        return f"up to {body}".strip(" .,")
    return body.strip(" .,")


def find_amount(text: str) -> str:
    best = None
    for m in AMOUNT.finditer(text):
        num = (m.group("n1") or m.group("n2") or "").strip()
        digits = re.sub(r"\D", "", num)
        if not digits:
            continue
        value = int(digits) * (1000 if num.lower().endswith("k") else 1)
        if value < 100 or (1990 <= value <= 2035 and not m.group("cur1")):   # skip tiny numbers and years
            continue
        window = text[max(0, m.start() - 60): m.end() + 20]
        score = (2 if m.group("pre") else 0) + (1 if AMOUNT_CUE.search(window) else 0)
        if best is None or score > best[0]:
            best = (score, _display(m, text))
        if score >= 3:
            break
    return _clip(best[1], 40) if best else ""


def find_eligibility(text: str) -> str:
    for sent in _SENT.split(text):
        if 25 <= len(sent) <= 600 and ELIG_CUE.search(sent):
            return _clip(sent, 220)
    return ""


def find_flags(text: str) -> list[str]:
    return [label for rx, label in _FLAG_RX if rx.search(text)]


def find_summary(soup: BeautifulSoup | None, text: str) -> str:
    if soup is not None:
        for attrs in ({"property": "og:description"}, {"name": "description"}, {"name": "twitter:description"}):
            tag = soup.find("meta", attrs=attrs)
            content = (tag.get("content") or "").strip() if tag else ""
            if 40 <= len(content) <= 600 and "cookie" not in content.lower():
                return _clip(content, 240)
    for sent in _SENT.split(text):
        s = sent.strip()
        if 60 <= len(s) <= 500 and not s.lower().startswith(("skip to", "cookie", "menu", "home")):
            return _clip(s, 240)
    return ""


def extract(text: str, soup: BeautifulSoup | None = None, today: date | None = None) -> Details:
    d = Details()
    if not text:
        return d
    dl = find_deadline(text, today)
    if dl:
        d.deadline = dl.date.isoformat()
        d.deadline_note = "recurring" if dl.recurring else ""
        d.deadline_status = dl.status
    d.amount = find_amount(text)
    d.summary = find_summary(soup, text)
    d.eligibility = find_eligibility(text)
    d.flags = find_flags(text)
    return d
