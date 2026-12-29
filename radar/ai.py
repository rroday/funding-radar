"""Optional AI layer (Claude API). Only runs when ANTHROPIC_API_KEY is set.

triage():   reads each *new* hit's page and judges whether it's a real call,
            whether you're eligible, the deadline, the amount, and relevance.
discover(): searches the web for calls and funders that aren't in sources.yml.

Both are pay-per-use API calls (no subscription). Models are set below or by the
RADAR_TRIAGE_MODEL / RADAR_DISCOVER_MODEL environment variables.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import date

log = logging.getLogger("radar")

TRIAGE_MODEL = os.environ.get("RADAR_TRIAGE_MODEL", "claude-haiku-5-5")
DISCOVER_MODEL = os.environ.get("RADAR_DISCOVER_MODEL", "claude-sonnet-5-6")
MAX_TRIAGE = int(os.environ.get("RADAR_MAX_TRIAGE", "120"))
MAX_SEARCHES = int(os.environ.get("RADAR_MAX_SEARCHES", "15"))

TYPES = ["travel grant", "research grant", "fellowship", "scholarship or stipend",
         "course or summer school", "workshop", "field or infrastructure access",
         "prize", "other", "not an opportunity"]

ASSESS_TOOL = {
    "name": "record_assessment",
    "description": "Record your assessment of one candidate funding opportunity.",
    "input_schema": {
        "type": "object",
        "properties": {
            "is_opportunity": {"type": "boolean", "description":
                "True only if the page is a call someone can apply to now or in a recurring round "
                "(grant, travel award, fellowship, stipend, funded course, field/access call). False "
                "for news, reports, lists of past winners, general info pages and job vacancies."},
            "type": {"type": "string", "enum": TYPES},
            "eligible": {"type": "string", "enum": ["yes", "likely", "unclear", "no"],
                         "description": "Can the person in the profile apply?"},
            "eligibility_note": {"type": "string", "description": "Short reason, e.g. 'members only', 'UK-based only'."},
            "deadline": {"type": "string", "description": "Next application deadline as YYYY-MM-DD, or empty if not stated."},
            "amount": {"type": "string", "description": "Award size as stated, e.g. 'up to £2,000', or empty."},
            "summary": {"type": "string", "description": "One sentence: what it funds and for whom."},
            "relevance": {"type": "integer", "minimum": 0, "maximum": 5,
                          "description": "0 = useless for this person, 5 = apply now."},
        },
        "required": ["is_opportunity", "type", "eligible", "summary", "relevance"],
    },
}

REPORT_TOOL = {
    "name": "report_findings",
    "description": "Report the opportunities and new sources you found. Call this once, at the end.",
    "input_schema": {
        "type": "object",
        "properties": {
            "opportunities": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "url": {"type": "string", "description": "Official call page (the funder's site), not an aggregator."},
                    "funder": {"type": "string"},
                    "type": {"type": "string", "enum": TYPES},
                    "deadline": {"type": "string", "description": "YYYY-MM-DD, or empty if unknown"},
                    "amount": {"type": "string", "description": "Award size, or empty"},
                    "eligible": {"type": "string", "enum": ["yes", "likely", "unclear"]},
                    "eligibility_note": {"type": "string"},
                    "why": {"type": "string", "description": "One sentence on why it fits this person."},
                },
                "required": ["title", "url", "funder", "type", "why"],
            }},
            "new_sources": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "url": {"type": "string", "description": "Page that lists their calls/grants."},
                    "category": {"type": "string"},
                    "why": {"type": "string"},
                },
                "required": ["name", "url", "why"],
            }},
        },
        "required": ["opportunities", "new_sources"],
    },
}


def available() -> bool:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        log.warning("anthropic package not installed; AI step skipped")
        return False
    return True


def _client():
    import anthropic
    return anthropic.Anthropic(max_retries=3)


def triage(items: list[dict], profile: str, today: date, client=None) -> dict[str, dict]:
    """items: dicts with id, title, url, source, text. Returns {id: assessment}."""
    client = client or _client()
    out = {}
    system = ("You screen funding opportunities for one researcher. Be strict: lists of past "
              "winners, news items, reports and job ads are not opportunities. Judge eligibility "
              "from the profile; if the page doesn't say, answer 'unclear'.")
    for it in items[:MAX_TRIAGE]:
        prompt = (f"Today is {today.isoformat()}.\n\n<profile>\n{profile}\n</profile>\n\n"
                  f"<candidate>\nTitle: {it['title']}\nURL: {it['url']}\nFound on: {it['source']}\n"
                  f"Page text (may be cut off):\n{(it.get('text') or '')[:6000]}\n</candidate>")
        try:
            resp = client.messages.create(
                model=TRIAGE_MODEL, max_tokens=700, system=system,
                tools=[ASSESS_TOOL], tool_choice={"type": "tool", "name": "record_assessment"},
                messages=[{"role": "user", "content": prompt}],
            )
            block = next(b for b in resp.content if getattr(b, "type", "") == "tool_use")
            out[it["id"]] = dict(block.input)
        except Exception as e:
            log.warning("    triage failed for %s: %s", it["url"], e)
    if len(items) > MAX_TRIAGE:
        log.info("Triage capped at %d of %d new hits", MAX_TRIAGE, len(items))
    return out


def discover(profile: str, known_sources: list[str], keywords: list[str], today: date,
             client=None) -> dict:
    """Web search for calls and funders not already covered. Returns
    {"opportunities": [...], "new_sources": [...]}."""
    client = client or _client()
    system = ("You are a funding scout for one early-career researcher. Use web search to find "
              "specific, currently open or soon-opening calls they can apply to, and funders or "
              "societies that run such calls regularly. Prefer official funder pages. Never invent "
              "URLs: only report pages you actually saw in search results. When done, call "
              "report_findings exactly once.")
    prompt = (
        f"Today is {today.isoformat()}.\n\n<profile>\n{profile}\n</profile>\n\n"
        f"Find funding this person could apply for with a deadline between now and about six months "
        f"from now: conference travel grants, small research or field grants, mini stipends, "
        f"fellowships for short research stays, funded courses or summer schools, field and "
        f"research-station access calls. Search in English and Norwegian.\n\n"
        f"They already monitor these sources, so focus on others (calls from these are fine only "
        f"if very relevant and new):\n" + "\n".join(f"- {s}" for s in known_sources) +
        f"\n\nOpportunity words they care about: {', '.join(keywords[:40])}.\n\n"
        f"Skip: PhD/postdoc job vacancies, calls only for low/middle-income-country applicants, "
        f"calls only for staff of one university other than theirs, and anything already closed. "
        f"Report up to 15 opportunities and up to 5 new sources worth monitoring every month."
    )
    tools = [{"type": "web_search_20250305", "name": "web_search", "max_uses": MAX_SEARCHES}, REPORT_TOOL]
    messages = [{"role": "user", "content": prompt}]
    for _ in range(8):
        resp = client.messages.create(model=DISCOVER_MODEL, max_tokens=8000, system=system,
                                      tools=tools, messages=messages)
        for b in resp.content:
            if getattr(b, "type", "") == "tool_use" and b.name == "report_findings":
                data = dict(b.input)
                data.setdefault("opportunities", [])
                data.setdefault("new_sources", [])
                return data
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason != "pause_turn":  # finished without reporting: ask for the report
            messages.append({"role": "user", "content": "Please call report_findings now with what you found."})
    log.warning("Discovery ended without a report")
    return {"opportunities": [], "new_sources": []}


def parse_iso(d) -> date | None:
    try:
        return date.fromisoformat(str(d)[:10]) if d else None
    except ValueError:
        return None


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2)
