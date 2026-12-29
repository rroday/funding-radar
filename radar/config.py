"""Load sources, keywords and the profile from the config/ folder."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
DOCS_DIR = ROOT / "docs"


@dataclass
class Source:
    name: str
    urls: list[str]
    category: str = ""
    priority: int = 2
    rss: str | None = None
    active: bool = True
    note: str = ""


@dataclass
class Keywords:
    opportunity: list[str]
    topics: list[str] = field(default_factory=list)
    exclude: list[str] = field(default_factory=list)
    follow: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.opp_rx = compile_keywords(self.opportunity)
        self.topic_rx = compile_keywords(self.topics)
        self.exclude_rx = compile_keywords(self.exclude)
        self.follow_rx = re.compile(
            r"\b(" + "|".join(re.escape(w).replace(r"\ ", r"[\s\-]+") for w in self.follow) + r")\b",
            re.IGNORECASE,
        ) if self.follow else None


def compile_keywords(words: list[str]) -> list[tuple[str, re.Pattern]]:
    """Whole-word, case-insensitive matching that tolerates plurals:
    'grant' matches 'grants', 'Seabirds' also matches 'seabird'."""
    out, seen = [], set()
    for w in words:
        w = str(w).strip()
        if not w or w.lower() in seen:
            continue
        seen.add(w.lower())
        core = re.escape(w).replace(r"\ ", r"[\s\-]+")
        if w.lower().endswith("s") and len(w) > 4 and not w.isupper():
            core = core[:-1] + "s?"
        out.append((w, re.compile(rf"(?<![\w-]){core}(s|es)?(?![\w-])", re.IGNORECASE)))
    return out


def matches(patterns, text: str) -> list[str]:
    return [w for w, rx in patterns if rx.search(text or "")]


def load_sources(path: Path = CONFIG_DIR / "sources.yml") -> list[Source]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    sources = []
    for i, s in enumerate(raw):
        if not s.get("name") or not s.get("urls"):
            raise ValueError(f"sources.yml entry {i + 1} needs a name and at least one url")
        urls = s["urls"] if isinstance(s["urls"], list) else [s["urls"]]
        sources.append(Source(
            name=s["name"], urls=[u.strip() for u in urls],
            category=s.get("category", ""), priority=int(s.get("priority", 2)),
            rss=s.get("rss"), active=bool(s.get("active", True)), note=s.get("note", ""),
        ))
    return sources


def load_keywords(path: Path = CONFIG_DIR / "keywords.yml") -> Keywords:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not raw.get("opportunity"):
        raise ValueError("keywords.yml needs an 'opportunity' list")
    return Keywords(
        opportunity=raw.get("opportunity", []), topics=raw.get("topics", []),
        exclude=raw.get("exclude", []), follow=raw.get("follow", []),
    )


def load_profile(path: Path = CONFIG_DIR / "profile.md") -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""
