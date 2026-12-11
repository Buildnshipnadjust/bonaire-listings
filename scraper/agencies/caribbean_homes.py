"""Caribbean Homes Bonaire. Listing URLs: /nl/property/<id>/<slug>."""
from .base import Agency

AGENCY = Agency(
    code="CH", name="Caribbean Homes Bonaire", site="https://caribbeanhomesbonaire.com/nl/te-koop/",
    pages=lambda n: "https://caribbeanhomesbonaire.com/nl/te-koop/" + (f"?page={n}" if n > 1 else ""),
    link=r"^https?://(?:www\.)?caribbeanhomesbonaire\.com/(?:[a-z]{2}/)?property/(\d+)/([a-z0-9-]+)/?$",
    url=lambda m: f"https://caribbeanhomesbonaire.com/nl/property/{m.group(1)}/{m.group(2)}",
    key=lambda m: m.group(1), hid=lambda m: int(m.group(1)),
    max_pages=8,
)
