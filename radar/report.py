"""Outputs: the GitHub issue (markdown), the dashboard data, the run summary."""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone

from .config import DOCS_DIR

ELIG_ORDER = {"yes": 0, "likely": 1, "unclear": 2, "": 3, "no": 4}


def dashboard_url() -> str:
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return f"https://{owner.lower()}.github.io/{name}/"
    return ""


def _sort_key(r: dict, today: date):
    d = r.get("deadline") or "9999-12-31"
    try:
        score = -int(r.get("ai_score") or 0)
    except ValueError:
        score = 0
    try:
        prio = int(r.get("priority") or 9)
    except ValueError:
        prio = 9
    return (ELIG_ORDER.get(r.get("eligible", ""), 3), d, score, prio, r.get("source", ""))


def _line(r: dict) -> str:
    bits = [f"**[{r['title'].strip()}]({r['url']})**", r["source"]]
    if r.get("deadline"):
        d = datetime.fromisoformat(r["deadline"]).strftime("%d %b %Y")
        bits.append(f"deadline {d}" + (" (yearly)" if r.get("deadline_note") == "recurring" else ""))
    if r.get("amount"):
        bits.append(r["amount"])
    if r.get("type") and r["type"] != "other":
        bits.append(r["type"])
    line = "- [ ] " + " · ".join(bits)
    if r.get("flags"):
        line += f" · ⚠️ **{r['flags']}**"
    detail = []
    if r.get("summary"):
        detail.append(r["summary"])
    if r.get("eligibility") and r["eligibility"] not in r.get("summary", ""):
        detail.append(f"Who: {r['eligibility']}")
    if r.get("eligible") in ("yes", "likely", "unclear"):
        detail.append(f"eligible: {r['eligible']}")
    if r.get("topic_keywords"):
        detail.append(f"topics: {r['topic_keywords']}")
    if detail:
        line += "\n  <sub>" + " · ".join(detail).replace("\n", " ") + "</sub>"
    return line


def issue_markdown(new_rows: list[dict], suggestions: list[dict], failures: list[dict],
                   today: date, ai_note: str, refreshed: list[dict] | None = None) -> tuple[str, str]:
    refreshed = sorted(refreshed or [], key=lambda r: r["deadline"])
    rows = sorted(new_rows, key=lambda r: _sort_key(r, today))
    soon = [r for r in rows if r.get("deadline") and
            (date.fromisoformat(r["deadline"]) - today).days <= 45]
    rest = [r for r in rows if r not in soon]
    title = f"Funding Radar · {today:%B %Y} · {len(rows)} new" + (
        f", {len(refreshed)} new dates" if refreshed else "")
    out = [f"**{len(rows)} new** opportunities"
           + (f" · **{len(soon)}** closing within 45 days" if soon else "")
           + (f" · {len(failures)} sources failed" if failures else "")]
    if dashboard_url():
        out.append(f"\nFull list and filters: {dashboard_url()}")
    if soon:
        out += ["", "### Closing soon", *[_line(r) for r in soon]]
    if rest:
        out += ["", "### New" if soon else "### New this run", *[_line(r) for r in rest]]
    if refreshed:
        out += ["", "### New dates on things you've already seen",
                "Shortlisted or earlier finds whose page now shows an upcoming deadline.",
                *[_line(r) for r in refreshed]]
    if suggestions:
        out += ["", "### Suggested new sources",
                "Found by the AI search. To monitor one every month, copy its block into `config/sources.yml`.",
                "", "```yaml"]
        for s in suggestions:
            out += [f"- name: {s['name']}", f"  category: {s.get('category') or 'Suggested'}",
                    "  priority: 2", "  urls:", f"    - {s['url']}", f"  note: \"{s.get('why', '')}\""]
        out += ["```"]
    if failures:
        out += ["", "<details><summary>Sources that couldn't be read</summary>", ""]
        out += [f"- {f['source']}: {f['error'][:160]}" for f in failures]
        out += ["", "</details>"]
    out += ["", f"<sub>{ai_note} Tick boxes as you go; close the issue when done. "
                f"Mark items in `data/opportunities.csv` (status: shortlisted / applied / dismissed).</sub>"]
    return title, "\n".join(out)


def write_dashboard(rows: list[dict], health: list[dict], run_info: dict) -> None:
    keep = ("id", "first_seen", "status", "source", "category", "priority", "title", "url", "type",
            "deadline", "deadline_note", "amount", "eligibility", "flags", "eligible", "ai_score", "summary",
            "topic_keywords", "origin")
    data = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "run": run_info,
        "items": [{k: r.get(k, "") for k in keep} for r in rows if r.get("status") != "dismissed"],
        "sources": health,
    }
    DOCS_DIR.mkdir(exist_ok=True)
    (DOCS_DIR / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def step_summary(text: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")
