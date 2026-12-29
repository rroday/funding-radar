"""End-to-end run against fake websites (no network) with a fake AI client."""
import json
from datetime import date
from types import SimpleNamespace

import pytest

from radar import config, pipeline, report, store
from radar.config import compile_keywords, load_keywords
from radar.extract import SourceScanner, is_stale

TODAY = date(2026, 12, 29)

SITES = {
    "https://birds.example/grants": """
      <html><body><nav><a href="/about">About the society</a><a href="/grants">Grants</a>
        <li><a href="/fellowship-info">Fellowship</a> menu item</li></nav>
      <main><h1>Grants</h1>
        <ul>
          <li><a href="/grants/travel-awards">Student travel awards 2027</a></li>
          <li><a href="/grants/2019-winners">2019 travel award winners</a></li>
          <li><a href="/grants/small-research-grants">Small research grants</a></li>
          <li><a href="/news/old">Workshop on seabirds 2023</a></li>
          <li><a href="/jobs/phd">PhD position in seabird ecology</a></li>
          <li><a href="/files/form.pdf">Application form for grants (PDF)</a></li>
          <li><a href="/support">Student support and bursaries</a></li>
        </ul></main></body></html>""",
    "https://birds.example/grants/travel-awards": """<head><meta name="description" content="Travel awards help student members present their work at our annual meeting."></head>
       <main><h1>Student travel awards</h1><p>Deadline: 15 February 2027. Awards of up to $1,000 each.
       Applicants must be current members of the society and enrolled students.</p></main>""",
    "https://birds.example/shortlisted-call": "<main><h1>Yearly fieldwork grant</h1><p>Applications open. Deadline: 20 March 2027. Grants up to £1,500.</p></main>",
    "https://birds.example/grants/small-research-grants": "<main><h1>Small research grants</h1><p>Closing date: 30 October 2026.</p></main>",
    "https://birds.example/support": """<main><h1>Student support</h1><p>We offer a travel grant, a bursary
       and a summer school scholarship each year. Apply by 1 March 2027.</p>
       <a href="/support/summer-school">Arctic summer school 2027</a></main>""",
    "https://birds.example/support/summer-school": "<main><h1>Arctic summer school</h1><p>Seabirds on Svalbard.</p></main>",
    "https://birds.example/fellowship-info": """<main><h1>Fellowships and bursaries</h1><p>Our early career
       researcher fellowship, travel grant and bursary programme. Deadline: 31 January 2027.</p></main>""",
    "https://broken.example": None,  # raises
    "https://ai-found.example/call": "<main><h1>Polar mobility grant</h1><p>Deadline: 2027-04-01</p></main>",
}


class FakeFetcher:
    def __init__(self):
        self.count = 0

    def get(self, url):
        self.count += 1
        key = url.rstrip("/") if url.rstrip("/") in SITES else url
        if key not in SITES or SITES[key] is None:
            raise RuntimeError(f"404 for {url}")
        return SITES[key]


class FakeAI:
    """Mimics anthropic.Anthropic().messages.create for both tools."""
    def __init__(self):
        self.messages = self
        self.calls = []

    def create(self, **kw):
        self.calls.append(kw)
        tool_names = [t.get("name") for t in kw["tools"]]
        if "report_findings" in tool_names:
            data = {"opportunities": [
                        {"title": "Polar mobility grant", "url": "https://ai-found.example/call",
                         "funder": "Polar Fund", "type": "travel grant", "eligible": "likely",
                         "deadline": "2027-04-01", "why": "Arctic PhD mobility"},
                        {"title": "Made-up call", "url": "https://does-not-exist.example/x",
                         "funder": "Nobody", "type": "other", "why": "?"}],
                    "new_sources": [{"name": "Polar Fund", "url": "https://ai-found.example", "why": "runs yearly calls"}]}
            return SimpleNamespace(stop_reason="tool_use", content=[
                SimpleNamespace(type="tool_use", name="report_findings", input=data)])
        prompt = kw["messages"][0]["content"]
        is_opp = "summer school" in prompt.lower() or "travel" in prompt.lower() or "support" in prompt.lower()
        return SimpleNamespace(stop_reason="tool_use", content=[SimpleNamespace(
            type="tool_use", name="record_assessment",
            input={"is_opportunity": is_opp, "type": "travel grant", "eligible": "likely",
                   "summary": "Funds travel for students.", "relevance": 4, "amount": "up to $1,000"})])


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "sources.yml").write_text(
        "- name: Bird Society\n  category: Birds\n  priority: 1\n  urls: [https://birds.example/grants]\n"
        "- name: Broken Site\n  urls: [https://broken.example]\n"
        "- name: Paused\n  urls: [https://paused.example]\n  active: false\n")
    real_kw = config.CONFIG_DIR / "keywords.yml"
    (cfg / "keywords.yml").write_text(real_kw.read_text(encoding="utf-8"), encoding="utf-8")
    (cfg / "profile.md").write_text("PhD student in Tromsø.")
    data, docs = tmp_path / "data", tmp_path / "docs"
    data.mkdir(); docs.mkdir()
    monkeypatch.setattr(config, "CONFIG_DIR", cfg)
    monkeypatch.setattr(pipeline, "load_sources", lambda: config.load_sources(cfg / "sources.yml"))
    monkeypatch.setattr(pipeline, "load_keywords", lambda: config.load_keywords(cfg / "keywords.yml"))
    monkeypatch.setattr(pipeline, "load_profile", lambda: config.load_profile(cfg / "profile.md"))
    monkeypatch.setattr(store, "OPPORTUNITIES", data / "opportunities.csv")
    monkeypatch.setattr(store, "HEALTH", data / "source_health.csv")
    monkeypatch.setattr(pipeline, "Store", lambda: store.Store(data / "opportunities.csv"))
    monkeypatch.setattr(pipeline, "save_health", lambda e: store.save_health(e, data / "source_health.csv"))
    monkeypatch.setattr(report, "DOCS_DIR", docs)
    monkeypatch.setenv("GITHUB_REPOSITORY", "rroday/funding-radar")
    return tmp_path


def run(tmp, mode="normal", ai=None):
    opts = pipeline.RunOptions(mode=mode, use_ai=ai is not None, out_dir=tmp / "out", today=TODAY)
    return pipeline.run(opts, fetcher=FakeFetcher(), ai_client=ai)


def test_full_run_without_ai(sandbox):
    res = run(sandbox)
    titles = {r["title"]: r for r in res["rows"]}
    # real calls found, junk filtered
    assert "Student travel awards 2027" in titles
    assert "Small research grants" in titles
    assert not any("winners" in t or "2023" in t or "PhD position" in t or "PDF" in t for t in titles)
    assert "Fellowship" not in titles and "Grants" not in titles   # menu links are never hits
    # deadlines read from the pages
    assert titles["Student travel awards 2027"]["deadline"] == "2027-02-15"
    assert titles["Small research grants"]["status"] == "closed"      # deadline passed
    # page-level hit from a followed page with several keywords
    page = [r for r in res["rows"] if r["origin"] == "page"]
    assert [r["title"] for r in page] == ["Fellowships and bursaries"]
    assert page[0]["deadline"] == "2027-01-31"
    # broken source reported, paused source skipped
    assert [f["source"] for f in res["failures"]] == ["Broken Site"]
    # issue written, closed item left out
    body = (sandbox / "out" / "issue.md").read_text()
    assert "Student travel awards 2027" in body and "Small research grants" not in body
    assert "rroday.github.io/funding-radar" in body
    # dashboard data
    data = json.loads((sandbox / "docs" / "data.json").read_text())
    assert data["run"]["new"] >= 2 and len(data["items"]) == len(res["rows"])


def test_page_details_are_filled_in(sandbox):
    res = run(sandbox)
    r = next(r for r in res["rows"] if r["title"] == "Student travel awards 2027")
    assert r["amount"] == "up to $1,000"
    assert r["summary"].startswith("Travel awards help student members")
    assert r["eligibility"].startswith("Applicants must be current members")
    assert "members only" in r["flags"]
    body = (sandbox / "out" / "issue.md").read_text()
    assert "up to $1,000" in body and "members only" in body


def test_shortlisted_items_get_new_dates(sandbox):
    st = store.Store(sandbox / "data" / "opportunities.csv")
    st.add({"url": "https://birds.example/shortlisted-call", "title": "Yearly fieldwork grant",
            "source": "Old Excel", "status": "shortlisted", "first_seen": "2026-11-01"})
    st.save()
    res = run(sandbox)
    assert [r["title"] for r in res["refreshed"]] == ["Yearly fieldwork grant"]
    row = store.Store(sandbox / "data" / "opportunities.csv").rows[res["refreshed"][0]["id"]]
    assert row["deadline"] == "2027-03-20" and row["amount"] == "up to £1,500"
    assert row["status"] == "shortlisted"            # your status is never changed
    body = (sandbox / "out" / "issue.md").read_text()
    assert "New dates on things you've already seen" in body


def test_second_run_reports_nothing_new(sandbox):
    run(sandbox)
    (sandbox / "out" / "issue.md").unlink()
    res = run(sandbox)
    assert all(r["status"] != "new" for r in res["rows"]) and not res["rows"]
    assert not (sandbox / "out" / "issue.md").exists()


def test_seed_mode_records_without_issue(sandbox):
    res = run(sandbox, mode="seed")
    assert res["rows"] and all(r["status"] == "imported" for r in res["rows"])
    assert not (sandbox / "out" / "issue.md").exists()


def test_dry_run_writes_nothing(sandbox):
    run(sandbox, mode="dry-run")
    assert not (sandbox / "data" / "opportunities.csv").exists()


def test_ai_triage_and_search(sandbox):
    fake = FakeAI()
    res = run(sandbox, ai=fake)
    rows = {r["url"]: r for r in res["rows"]}
    found = rows["https://ai-found.example/call"]
    assert found["origin"] == "ai-search" and found["deadline"] == "2027-04-01"
    assert "https://does-not-exist.example/x" not in rows       # unreachable AI link dropped
    assert rows["https://birds.example/grants/travel-awards"]["eligible"] == "likely"
    assert res["suggestions"][0]["name"] == "Polar Fund"
    body = (sandbox / "out" / "issue.md").read_text()
    assert "Suggested new sources" in body and "Polar mobility grant" in body


def test_stale_and_keywords():
    assert is_stale("TERRA School 2023", "https://x.org/a", TODAY)
    assert not is_stale("Call 2027", "https://x.org/news/2024/a", TODAY)  # newest year wins
    kw = compile_keywords(["grant", "Seabirds", "ECR"])
    assert config.matches(kw, "Research Grants") == ["grant"]
    assert config.matches(kw, "seabird tracking") == ["Seabirds"]
    assert config.matches(kw, "ECR bursary") == ["ECR"]
    assert config.matches(kw, "Migrant workers") == []
