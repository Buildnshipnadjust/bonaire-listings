"""Harbourtown Real Estate (WPL plugin). Listing URLs carry a numeric id: /nl/properties/<id>-<street>/."""
from .base import Agency

AGENCY = Agency(
    code="HT", name="Harbourtown Real Estate", site="https://harbourtownbonaire.com/te-koop",
    pages=lambda n: "https://harbourtownbonaire.com/te-koop" + (f"?wplpage={n}" if n > 1 else ""),
    link=r"^https?://(?:www\.)?harbourtownbonaire\.com/(?:[a-z]{2}/)?properties/(\d+)-([a-z0-9-]+)/?$",
    url=lambda m: f"https://harbourtownbonaire.com/nl/properties/{m.group(1)}-{m.group(2)}/",
    key=lambda m: m.group(1), hid=lambda m: int(m.group(1)),
    max_pages=8,
)
