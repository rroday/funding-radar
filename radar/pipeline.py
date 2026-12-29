"""One radar run: scan sources -> keep new links -> read their pages for deadlines ->
(optional) AI check and AI search -> save -> issue + dashboard."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from . import ai
from .config import load_keywords, load_profile, load_sources
from .deadlines import find_deadline
from .extract import Hit, SourceScanner, normalize_url, page_text, parse, url_key
from .fetch import Fetcher
from .report import issue_markdown, step_summary, write_dashboard
from .store import Store, save_health

log = logging.getLogger("radar")

MAX_PAGE_READS = 250  # new-hit pages opened per run to look for deadlines


@dataclass
class RunOptions:
    mode: str = "normal"          # normal | seed | dry-run
    use_ai: bool = True
    discover: bool = True
    out_dir: Path = Path(".")
    only: str | None = None       # run a single source (by name), for testing
    today: date | None = None


def run(opts: RunOptions, fetcher: Fetcher | None = None, ai_client=None) -> dict:
    today = opts.today or date.today()
    fetcher = fetcher or Fetcher()
    sources = [s for s in load_sources() if s.active]
    if opts.only:
        sources = [s for s in sources if s.name.lower() == opts.only.lower()]
    kw = load_keywords()
    profile = load_profile()
    store = Store()
    scanner = SourceScanner(fetcher, kw, today)
    ai_on = opts.use_ai and (ai_client is not None or ai.available())

    log.info("Funding Radar %s | %d sources | %d known links | AI %s",
             opts.mode, len(sources), len(store.rows), "on" if ai_on else "off")

    # 1. scan
    new_hits: dict[str, Hit] = {}
    health, failures = [], []
    for i, src in enumerate(sources, 1):
        log.info("[%d/%d] %s", i, len(sources), src.name)
        try:
            hits = scanner.scan(src)
            fresh = [h for h in hits if h.key not in store and h.key not in new_hits]
            for h in fresh:
                new_hits[h.key] = h
            log.info("    %d hits, %d new", len(hits), len(fresh))
            health.append({"source": src.name, "last_checked": today.isoformat(), "status": "ok",
                           "new_last_run": len(fresh), "error": ""})
        except Exception as e:
            msg = str(e)[:300]
            log.warning("    FAILED: %s", msg)
            failures.append({"source": src.name, "error": msg})
            health.append({"source": src.name, "last_checked": today.isoformat(), "status": "error",
                           "new_last_run": 0, "error": msg})

    # 2. AI search for things outside the source list
    suggestions = []
    if ai_on and opts.discover and opts.mode != "seed":
        log.info("AI search for calls outside the source list...")
        try:
            found = ai.discover(profile, [s.name for s in sources], kw.opportunity, today, client=ai_client)
            known_sites = {normalize_url(u) for s in sources for u in s.urls}
            for o in found.get("opportunities", []):
                url = (o.get("url") or "").strip()
                if not url.startswith("http"):
                    continue
                k = url_key(url)
                if k in store or k in new_hits:
                    continue
                h = Hit(o.get("funder") or "AI search", "AI search", 2, o.get("title", "")[:300], url,
                        "ai-search", [o.get("type", "")], [], o.get("why", ""))
                h.ai = o  # the AI search already filled in type, deadline, amount...
                new_hits[k] = h
            for s in found.get("new_sources", []):
                if s.get("url", "").startswith("http") and normalize_url(s["url"]) not in known_sites:
                    suggestions.append(s)
            log.info("    AI search: %d opportunities, %d source suggestions",
                     len(found.get("opportunities", [])), len(suggestions))
        except Exception as e:
            log.warning("    AI search failed: %s", e)

    # 3. read each new hit's page: deadline + text for the AI check
    texts: dict[str, str] = {}
    hits = list(new_hits.values())
    for n, h in enumerate(hits):
        if opts.mode == "seed" or n >= MAX_PAGE_READS:
            break
        try:
            html = fetcher.get(h.url)
            texts[h.key] = page_text(parse(html)) if html else ""
        except Exception as e:
            if h.origin == "ai-search":   # AI-found link that doesn't load: drop it
                log.info("    dropping unreachable AI result %s (%s)", h.url, e)
                new_hits.pop(h.key, None)
            texts[h.key] = ""

    # 4. AI check of each new hit
    assessments = {}
    if ai_on and opts.mode != "seed":
        todo = [{"id": h.key, "title": h.title, "url": h.url, "source": h.source, "text": texts.get(h.key, "")}
                for h in new_hits.values() if h.origin != "ai-search"]
        log.info("AI check of %d new hits...", len(todo))
        assessments = ai.triage(todo, profile, today, client=ai_client)

    # 5. build rows
    rows = []
    for h in new_hits.values():
        row = {
            "id": h.key, "first_seen": today.isoformat(), "source": h.source, "category": h.category,
            "priority": h.priority, "title": h.title, "url": h.url, "origin": h.origin,
            "opp_keywords": ", ".join(h.opp_keywords), "topic_keywords": ", ".join(h.topic_keywords),
            "status": "imported" if opts.mode == "seed" else "new",
        }
        dl = find_deadline(texts.get(h.key, ""), today)
        a = assessments.get(h.key) or h.ai or {}
        if dl:
            row["deadline"] = dl.date.isoformat()
            row["deadline_note"] = "recurring" if dl.recurring else ""
        elif ai.parse_iso(a.get("deadline")):
            row["deadline"] = ai.parse_iso(a["deadline"]).isoformat()
            row["deadline_note"] = "from AI"
        if a:
            row["type"] = a.get("type", "")
            row["amount"] = a.get("amount") or ""
            row["eligible"] = a.get("eligible", "")
            row["ai_score"] = a.get("relevance", "")
            row["summary"] = (a.get("summary") or a.get("why") or "").strip()
            if a.get("eligibility_note"):
                row["summary"] = (row["summary"] + f" ({a['eligibility_note']})").strip()
            if a.get("is_opportunity") is False or a.get("eligible") == "no":
                row["status"] = "dismissed"
        if row["status"] == "new" and row.get("deadline") and row["deadline"] < today.isoformat():
            row["status"] = "closed"
        rows.append(row)

    reportable = [r for r in rows if r["status"] == "new"]
    counts = {s: sum(r["status"] == s for r in rows) for s in ("new", "closed", "dismissed", "imported")}
    log.info("New: %(new)d to report, %(closed)d already closed, %(dismissed)d dismissed by AI, "
             "%(imported)d recorded (seed)", counts)

    if opts.mode == "dry-run":
        for r in sorted(reportable, key=lambda r: (r.get("deadline") or "9999", r["source"])):
            print(f"[{r.get('deadline') or 'no deadline':>11}] {r['source']} | {r['title']}\n    {r['url']}")
        return {"rows": rows, "failures": failures, "suggestions": suggestions}

    # 6. save + outputs
    for r in rows:
        store.add(r)
    ai_note = ("AI check and search: on." if ai_on else
               "AI check and search: off (add an ANTHROPIC_API_KEY secret to turn on).")
    issue_written = False
    if opts.mode == "normal" and (reportable or suggestions):
        title, body = issue_markdown(reportable, suggestions, failures, today, ai_note)
        opts.out_dir.mkdir(parents=True, exist_ok=True)
        (opts.out_dir / "issue_title.txt").write_text(title, encoding="utf-8")
        (opts.out_dir / "issue.md").write_text(body, encoding="utf-8")
        issue_written = True
        for r in reportable:
            store.update(r["id"], status="notified", notified=today.isoformat())
    store.save()
    save_health(health)
    write_dashboard(list(store.rows.values()), health,
                    {"date": today.isoformat(), "mode": opts.mode, "new": len(reportable), "sources": len(sources),
                     "failed_sources": len(failures), "ai": ai_on})

    summary = [f"## Funding Radar ({opts.mode})", f"- {len(sources)} sources scanned, {len(failures)} failed",
               f"- {len(reportable)} new to report, {counts['closed']} already closed, "
               f"{counts['dismissed']} dismissed by AI, {counts['imported']} recorded"]
    if failures:
        summary += ["", "**Failed sources**", *[f"- {f['source']}: {f['error'][:150]}" for f in failures]]
    step_summary("\n".join(summary))
    log.info("Done. Issue: %s", "written" if issue_written else "none")
    return {"rows": rows, "failures": failures, "suggestions": suggestions, "issue": issue_written}
