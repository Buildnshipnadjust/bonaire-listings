"""What one agency module describes. Adding an agency = one new file in scraper/agencies/ with an AGENCY."""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from typing import Callable, Optional


@dataclass
class Agency:
    code: str                      # two letters, used as "src" in listings.json
    name: str                      # shown in the app
    site: str                      # the agency's own "for sale" page, linked from the app
    pages: Optional[Callable[[int], str]] = None   # list page n -> URL (n starts at 1)
    link: str = ""                 # regex for a listing's detail URL; group(1) is the key unless `key` is set
    url: Optional[Callable] = None # match -> canonical listing URL (default: the matched URL)
    key: Optional[Callable] = None # match -> stable listing key
    hid: Optional[Callable] = None # match -> numeric id used for "newest" ties
    max_pages: int = 10
    render: str = "http"           # "http" or "browser" (headless Chromium for JavaScript-built pages)
    wait_for: Optional[str] = None # browser only: CSS selector that appears once listings are rendered
    card: Optional[str] = None     # CSS selector of one listing card (optional; otherwise found automatically)
    next_page: Optional[Callable[[int], str]] = None  # browser only: selector of the button for page n (no page URLs)
    same_as: str = ""              # code of an agency that shows the same homes; those are left out here
    ident: Optional[Callable[[str], Optional[str]]] = None  # listing URL -> id shared with `same_as`
    detail: str = ""               # how to read listing pages: "http" or "browser" (default: same as `render`)
    img_hosts: tuple = ()          # other websites the agency keeps its photos on (photo service, CDN)
    title_fix: Optional[Callable[[str], str]] = None  # tidy the agency's own title format
    check_only: bool = False       # single listings: only re-check that the page still exists
    notes: str = ""

    def match(self, href: str):
        return re.match(self.link, href.split("#")[0].split("?")[0], re.I) if self.link else None

    def key_of(self, m) -> str:
        return (self.key(m) if self.key else m.group(1)).lower()

    def url_of(self, m) -> str:
        return self.url(m) if self.url else m.group(0)
