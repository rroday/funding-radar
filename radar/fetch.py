"""Polite HTTP fetching with browser-like headers."""

from __future__ import annotations

import time

import requests

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-GB,en;q=0.9,nb;q=0.7",
}


class Fetcher:
    def __init__(self, delay: float = 1.0, timeout: int = 30):
        self.delay = delay
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.count = 0

    def get(self, url: str) -> str | None:
        """Return page text for HTML/XML responses, None for other content types.
        Raises on HTTP errors and network failures."""
        if self.delay:
            time.sleep(self.delay)
        self.count += 1
        r = self.session.get(url, timeout=self.timeout)
        r.raise_for_status()
        ctype = r.headers.get("Content-Type", "").lower()
        if ctype and "html" not in ctype and "xml" not in ctype:
            return None
        if not r.encoding or r.encoding.lower() == "iso-8859-1":
            r.encoding = r.apparent_encoding
        return r.text
