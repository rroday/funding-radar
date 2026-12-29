"""Turn fetched pages into candidate opportunities.

For each source:
  1. fetch each start URL and collect links whose *link text* matches an
     opportunity keyword (menu text around a link never counts);
  2. follow up to MAX_FOLLOW same-site links that look like funding pages
     ("Grants", "Awards", "Opportunities"...) and collect hits there too;
  3. a followed page whose main text mentions >= PAGE_HIT_MIN different
     opportunity keywords is itself reported as a hit (the start pages you
     configured never are; you already know them);
  4. RSS feed items are matched on title + summary.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import urldefrag, urljoin, urlparse

from bs4 import BeautifulSoup

from .config import Keywords, Source, matches

log = logging.getLogger("radar")

MAX_FOLLOW = 8
PAGE_HIT_MIN = 3
MIN_TITLE_LEN = 6

SKIP_HREF = re.compile(
    r"^(mailto:|tel:|javascript:|#)|\.(jpg|jpeg|png|gif|svg|zip|mp4|mp3|docx?|pdf|pptx?|xlsx?|ics)(\?.*)?$|"
    r"(login|signin|sign-in|logout|/cart|basket|cookie|privacy|/feed/?$|wp-json|"
    r"facebook\.com|twitter\.com|x\.com/|linkedin\.com|instagram\.com|youtube\.com|bsky\.app|"
    r"mastodon|doi\.org|researchgate\.net|docs\.google\.com|scholar\.google)",
    re.IGNORECASE,
)


@dataclass
class Hit:
    source: str
    category: str
    priority: int
    title: str
    url: str
    origin: str                     # link | page | rss | ai-search
    opp_keywords: list[str] = field(default_factory=list)
    topic_keywords: list[str] = field(default_factory=list)
    context: str = ""
    ai: dict | None = None          # fields filled in by the AI search, if any

    @property
    def key(self) -> str:
        return url_key(self.url)


def normalize_url(u: str) -> str:
    u, _ = urldefrag(str(u).strip())
    u = re.sub(r"^http://", "https://", u, flags=re.I)
    u = re.sub(r"://www\.", "://", u, flags=re.I)
    u = re.sub(r"[?&](utm_[a-z]+|_ga|fbclid)=[^&]*", "", u)
    return u.rstrip("/").lower()


def url_key(u: str) -> str:
    return hashlib.sha1(normalize_url(u).encode()).hexdigest()[:12]


def is_stale(title: str, url: str, today: date) -> bool:
    """True if every year in the title/URL path is before this year
    ('TERRA School 2023', '/news/2024/11/...')."""
    years = [int(y) for y in re.findall(r"(?<!\d)(20[0-3]\d)(?!\d)", f"{title} {urlparse(url).path}")]
    return bool(years) and max(years) < today.year


def same_site(a: str, b: str) -> bool:
    na = urlparse(a).netloc.lower().removeprefix("www.")
    nb = urlparse(b).netloc.lower().removeprefix("www.")
    return bool(na) and (na == nb or na.endswith("." + nb) or nb.endswith("." + na))


def parse(html: str) -> BeautifulSoup:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    return soup


def page_title(soup: BeautifulSoup) -> str:
    for sel in ("h1", "title"):
        t = soup.find(sel)
        if t and t.get_text(strip=True):
            return " ".join(t.get_text(" ", strip=True).split())[:300]
    return ""


def page_text(soup: BeautifulSoup) -> str:
    """Main text of a page without menus, headers and footers."""
    body = soup.find("main") or soup.find("article") or soup.body or soup
    clone = BeautifulSoup(str(body), "html.parser")
    for tag in clone.find_all(["nav", "header", "footer", "aside"]):
        tag.decompose()
    return " ".join(clone.get_text(" ", strip=True).split())


def links(soup: BeautifulSoup, base_url: str):
    """Yield (absolute_url, link_text, context_text, in_menu) for usable links.
    in_menu is True for links inside nav/header/footer (site menus)."""
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if SKIP_HREF.search(href):
            continue
        text = " ".join(a.get_text(" ", strip=True).split()) or (a.get("title") or "").strip()
        if len(text) < MIN_TITLE_LEN:
            continue
        try:
            absolute = urljoin(base_url, href)
            if not urlparse(absolute).netloc:
                continue
        except ValueError:  # malformed URLs, e.g. broken IPv6 literals
            continue
        if SKIP_HREF.search(absolute):
            continue
        parent = a.find_parent(["li", "article", "p", "tr", "div"])
        ctx = " ".join(parent.get_text(" ", strip=True).split())[:600] if parent else text
        in_menu = a.find_parent(["nav", "header", "footer"]) is not None
        yield absolute, text, ctx, in_menu


def rss_items(xml: str):
    soup = BeautifulSoup(xml, "xml")
    for it in soup.find_all(["item", "entry"]):
        title, link = it.find("title"), it.find("link")
        url = (link.get("href") or link.get_text(strip=True)) if link else None
        desc = it.find(["description", "summary", "content"])
        if title and url:
            t = title.get_text(" ", strip=True)
            d = BeautifulSoup(desc.get_text(" ", strip=True), "html.parser").get_text(" ") if desc else ""
            yield url, t, f"{t} {d}"[:800]


class SourceScanner:
    def __init__(self, fetcher, kw: Keywords, today: date | None = None):
        self.fetcher = fetcher
        self.kw = kw
        self.today = today or date.today()

    def _excluded(self, title: str, url: str) -> bool:
        return bool(matches(self.kw.exclude_rx, title)) or is_stale(title, url, self.today)

    def scan(self, src: Source) -> list[Hit]:
        hits: dict[str, Hit] = {}

        def add(url, title, ctx, origin, opp):
            k = url_key(url)
            if k in hits or self._excluded(title, url):
                return
            hits[k] = Hit(src.name, src.category, src.priority, title[:300], url, origin,
                          opp, matches(self.kw.topic_rx, f"{title} {ctx}"), ctx[:600])

        def consider_link(url, title, ctx):
            opp = matches(self.kw.opp_rx, title)          # link text only
            if opp:
                add(url, title, ctx, "link", opp)

        def consider_page(url, soup, fallback):
            text = page_text(soup)
            opp = matches(self.kw.opp_rx, text)
            if len(opp) >= PAGE_HIT_MIN:
                add(url, page_title(soup) or fallback, text[:600], "page", opp)

        follow: dict[str, str] = {}
        first_error = None
        fetched_any = False
        for start in src.urls:
            try:
                html = self.fetcher.get(start)
            except Exception as e:  # keep going with the other URLs
                first_error = first_error or e
                continue
            fetched_any = True
            if not html:
                continue
            soup = parse(html)
            for url, title, ctx, in_menu in links(soup, start):
                if not in_menu:  # menu links are followed, never reported
                    consider_link(url, title, ctx)
                if (same_site(url, start) and normalize_url(url) != normalize_url(start)
                        and self.kw.follow_rx
                        and (self.kw.follow_rx.search(title) or self.kw.follow_rx.search(urlparse(url).path))):
                    follow.setdefault(url, title)

        if not fetched_any and first_error:
            raise first_error

        starts = {normalize_url(u) for u in src.urls}
        ranked = sorted(
            (kv for kv in follow.items() if normalize_url(kv[0]) not in starts),
            key=lambda kv: -len(self.kw.follow_rx.findall(f"{kv[1]} {urlparse(kv[0]).path}")),
        )
        for url, title in ranked[:MAX_FOLLOW]:
            try:
                html = self.fetcher.get(url)
            except Exception as e:
                log.info("    follow failed %s (%s)", url, e)
                continue
            if not html:
                continue
            soup = parse(html)
            for u, t, c, in_menu in links(soup, url):
                if not in_menu:
                    consider_link(u, t, c)
            consider_page(url, soup, title)

        if src.rss:
            try:
                for url, title, ctx in rss_items(self.fetcher.get(src.rss) or ""):
                    opp = matches(self.kw.opp_rx, ctx)
                    if opp:
                        add(url, title, ctx, "rss", opp)
            except Exception as e:
                log.info("    RSS failed (%s)", e)

        return list(hits.values())
