"""Command line.

  python -m radar run                    normal run (what GitHub runs monthly)
  python -m radar run --mode dry-run     scan and print, change nothing
  python -m radar run --mode seed        record everything currently online as seen, no issue
  python -m radar run --no-ai            skip the AI check and AI search
  python -m radar run --only "BOU"       scan one source (by name), handy for testing
  python -m radar import-xlsx FILE.xlsx  bring links from the old Excel workbook into the memory
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import date
from pathlib import Path


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    p = argparse.ArgumentParser(prog="radar")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--mode", choices=["normal", "seed", "dry-run"], default="normal")
    r.add_argument("--no-ai", action="store_true")
    r.add_argument("--no-discover", action="store_true")
    r.add_argument("--out", default=".", help="folder for issue.md / issue_title.txt")
    r.add_argument("--only", help="scan a single source by name")
    i = sub.add_parser("import-xlsx")
    i.add_argument("file")
    args = p.parse_args(argv)

    if args.cmd == "run":
        from .pipeline import RunOptions, run
        run(RunOptions(mode=args.mode, use_ai=not args.no_ai, discover=not args.no_discover,
                       out_dir=Path(args.out), only=args.only))
    elif args.cmd == "import-xlsx":
        n = import_xlsx(Path(args.file))
        print(f"Imported {n} links into data/opportunities.csv")


def import_xlsx(path: Path) -> int:
    """Copy every URL from the old workbook's 'Radar Hits' and Apply! sheets into
    the store so the new radar never reports them again."""
    import openpyxl
    from .extract import url_key
    from .store import Store

    wb = openpyxl.load_workbook(path)
    store = Store()
    before = len(store.rows)
    today = date.today().isoformat()

    def sheet_rows(name):
        if name not in wb.sheetnames:
            return []
        ws = wb[name]
        head = {str(c.value).strip().lower(): c.column for c in ws[1] if c.value}
        out = []
        for row in range(2, ws.max_row + 1):
            def get(col):
                return ws.cell(row, head[col]) if col in head else None
            cell = get("url")
            if cell is None:
                continue
            url = cell.hyperlink.target if cell.hyperlink and cell.hyperlink.target else cell.value
            if not url or not str(url).startswith("http"):
                continue
            out.append((url, {k: (get(k).value if get(k) else None) for k in head}))
        return out

    for url, v in sheet_rows("Radar Hits"):
        store.add({"url": url, "id": url_key(url), "first_seen": str(v.get("date found") or today)[:10],
                   "status": "imported", "source": v.get("source") or "", "category": v.get("category") or "",
                   "priority": v.get("priority") or "", "title": v.get("title") or url,
                   "opp_keywords": v.get("opportunity keywords") or "",
                   "topic_keywords": v.get("topic keywords") or "", "origin": "excel"})
    for url, v in sheet_rows("Actual Opportunites - Apply!"):
        k = url_key(url)
        if k in store:
            store.update(k, status="shortlisted")
        else:
            store.add({"url": url, "id": k, "first_seen": today, "status": "shortlisted",
                       "source": v.get("organization") or "", "title": v.get("proposal") or url,
                       "type": v.get("type") or "", "amount": v.get("money amount") or "",
                       "origin": "excel", "notes": v.get("notes") or ""})
    store.save()
    return len(store.rows) - before


if __name__ == "__main__":
    sys.exit(main())
