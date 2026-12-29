"""data/opportunities.csv: every link the radar has ever seen.

This file is the radar's memory (nothing in it is reported twice) and your
record. You can edit the `status` and `notes` columns on GitHub; the radar
never overwrites them.

status values:
  new         found this run, not yet reported
  notified    reported in a GitHub issue
  shortlisted you marked it as worth applying to
  applied     you applied
  dismissed   not relevant (set by you, or by the AI check)
  closed      deadline passed when found
  imported    carried over from the old Excel workbook
"""

from __future__ import annotations

import csv
from pathlib import Path

from .config import DATA_DIR
from .extract import url_key

FIELDS = [
    "id", "first_seen", "status", "source", "category", "priority", "title", "url",
    "type", "deadline", "deadline_note", "amount", "eligibility", "flags", "eligible", "ai_score", "summary",
    "opp_keywords", "topic_keywords", "origin", "notified", "notes",
]

OPPORTUNITIES = DATA_DIR / "opportunities.csv"
HEALTH = DATA_DIR / "source_health.csv"
HEALTH_FIELDS = ["source", "last_checked", "status", "hits_total", "new_last_run", "error"]


class Store:
    def __init__(self, path: Path = OPPORTUNITIES):
        self.path = path
        self.rows: dict[str, dict] = {}
        if path.exists():
            with path.open(newline="", encoding="utf-8") as f:
                for row in csv.DictReader(f):
                    if row.get("url"):
                        row = {k: row.get(k, "") or "" for k in FIELDS}
                        row["id"] = row["id"] or url_key(row["url"])
                        self.rows[row["id"]] = row

    def __contains__(self, key: str) -> bool:
        return key in self.rows

    def add(self, row: dict) -> None:
        full = {k: "" for k in FIELDS}
        full.update({k: ("" if v is None else v) for k, v in row.items() if k in FIELDS})
        full["id"] = full["id"] or url_key(full["url"])
        if full["id"] not in self.rows:
            self.rows[full["id"]] = full

    def update(self, key: str, **fields) -> None:
        """Set fields on an existing row. Never touches your `notes`."""
        if key in self.rows:
            for k, v in fields.items():
                if k in FIELDS and k != "notes":
                    self.rows[key][k] = "" if v is None else v

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        rows = sorted(self.rows.values(), key=lambda r: (r["first_seen"], r["source"], r["title"]))
        with self.path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(rows)


def save_health(entries: list[dict], path: Path = HEALTH) -> None:
    old = {}
    if path.exists():
        with path.open(newline="", encoding="utf-8") as f:
            old = {r["source"]: r for r in csv.DictReader(f)}
    for e in entries:
        prev = old.get(e["source"], {})
        total = int(prev.get("hits_total") or 0) + int(e.get("new_last_run") or 0)
        old[e["source"]] = {**{k: "" for k in HEALTH_FIELDS}, **e, "hits_total": total}
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HEALTH_FIELDS)
        w.writeheader()
        w.writerows(sorted(old.values(), key=lambda r: r["source"].lower()))
