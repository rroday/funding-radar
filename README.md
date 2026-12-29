# Funding Radar

Finds conference travel grants, small research and field grants, stipends, fellowships and
funded courses for an Arctic seabird PhD in Tromsø, and tells me about each one once.

**Dashboard:** https://rroday.github.io/funding-radar/

Every month (or whenever I press *Run workflow*) GitHub:

1. scans ~60 funders, societies and networks in [`config/sources.yml`](config/sources.yml),
   following their "grants / awards / funding" links;
2. keeps links whose text matches [`config/keywords.yml`](config/keywords.yml), drops past
   winners, reports, job ads and anything dated in earlier years;
3. opens each new link and copies out the deadline (English and Norwegian dates), the amount,
   the page's own one-line description, the "who can apply" sentence, and warning flags
   (members only, UK-based only, US institutions only, needs a PhD already…). Calls that have
   already closed are dropped. Things on my shortlist or already reported that have no upcoming
   deadline are re-checked every run, so next year's dates show up when they're posted;
4. *(optional, AI)* checks each new link against [`config/profile.md`](config/profile.md):
   is it a real call, am I eligible, how much, how relevant; then searches the web for
   calls and funders that aren't on my list;
5. saves everything to [`data/opportunities.csv`](data/opportunities.csv) (the radar's memory,
   so nothing is reported twice), updates the dashboard, and opens a **GitHub issue** with the
   new finds, soonest deadline first. GitHub emails me the issue.

## Day-to-day

| I want to… | Do this |
|---|---|
| Run it now | **Actions** tab → *Funding Radar* → **Run workflow** (works from the GitHub phone app too) |
| Test without changing anything | Run workflow with mode **dry-run**, then read the log |
| Add a funder | Edit `config/sources.yml` on github.com and commit. Point `urls` at their grants page, not the homepage |
| Add a keyword | Edit `config/keywords.yml` |
| Stop seeing junk from one site | Add words to `exclude`, or set `active: false` on that source |
| Mark something | Edit its `status` in `data/opportunities.csv`: `shortlisted`, `applied` or `dismissed` |
| See which sources are failing | Dashboard → *Source health*, or `data/source_health.csv` |

## Setup (once)

1. **Create the repo**: public, named `funding-radar`, and upload these files (or let Claude push them).
2. **Actions permissions**: Settings → Actions → General → *Workflow permissions* → **Read and write**.
3. **Dashboard**: Settings → Pages → *Deploy from a branch* → `main` / `/docs` → Save.
4. **Notifications**: make sure you're *Watching* the repo (top right), so new issues reach your email.
5. **First run**: Actions → Funding Radar → Run workflow → mode `dry-run`, check the log, then
   run again with `normal`.

### Optional: AI check and AI search

Uses the Claude API, which is pay-per-use (no subscription). Each run makes one short call per
new link with the cheapest model plus one web search session (up to 15 searches), so a monthly
run should cost cents to roughly a dollar. Set a monthly spend limit in the console to be safe.

1. Create an API key at <https://console.anthropic.com> (add a little credit, set a spend limit).
2. Repo Settings → Secrets and variables → Actions → **New repository secret** →
   name `ANTHROPIC_API_KEY`, paste the key.

Without the key, everything else still works, including deadlines, amounts, who-can-apply and
flags (those come from the page text, not the AI). The issue just says the AI step is off.
Models can be changed with the `RADAR_TRIAGE_MODEL` / `RADAR_DISCOVER_MODEL` variables
(defaults: `claude-haiku-5-5` and `claude-sonnet-5-6`).

## Running it on my own computer

```
py -3.15 -m pip install -r requirements.txt
py -3.15 -m radar run --mode dry-run --no-ai
py -3.15 -m radar run --mode dry-run --only "British Ornithologists' Union (BOU)"
py -3.15 -m pytest            # tests (no internet needed)
```

`py -3.15 -m radar import-xlsx FundingRadar_Nov26.xlsx` copies every link from the old Excel
workbook (Radar Hits + Apply! sheets) into the memory so they're never reported again.

## Layout

```
config/      sources.yml, keywords.yml, profile.md   ← the only files I normally edit
data/        opportunities.csv (memory + record), source_health.csv
docs/        the dashboard (GitHub Pages); data.json is rewritten each run
radar/       the code: extract.py (scanning), deadlines.py, ai.py, pipeline.py
tests/       offline tests with fake websites
.github/workflows/radar.yml   schedule (05:17 UTC on the 1st) + Run workflow button
```

## Notes

- GitHub pauses scheduled workflows in repos with no activity for 60 days. Each run commits
  its results, which counts as activity; GitHub also emails a warning before pausing.
- Some sites block requests from cloud servers (e.g. 403 errors). They show up under
  *Source health*; check those by hand or find an RSS feed for them.
- Mailing lists (APECS newsletter, Cryolist, UiT/NINA internal funding emails) still catch
  things no scraper can.
