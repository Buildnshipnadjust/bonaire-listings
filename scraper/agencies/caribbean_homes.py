"""Caribbean Homes Bonaire. Listing URLs: /nl/property/<id>/<slug>. Page numbers are buttons without their
own address, so pages 2, 3, … are opened by clicking them in the headless browser."""
from .base import Agency

AGENCY = Agency(
    code="CH", name="Caribbean Homes Bonaire", site="https://caribbeanhomesbonaire.com/nl/te-koop/",
    pages=lambda n: "https://caribbeanhomesbonaire.com/nl/te-koop/",
    link=r"^https?://(?:www\.)?caribbeanhomesbonaire\.com/(?:[a-z]{2}/)?property/(\d+)/([a-z0-9-]+)/?$",
    url=lambda m: f"https://caribbeanhomesbonaire.com/nl/property/{m.group(1)}/{m.group(2)}",
    key=lambda m: m.group(1), hid=lambda m: int(m.group(1)), img_hosts=("caagsoftware.com",),
    render="browser", detail="http", next_page=lambda n: f"button.pagination-button[data-page='{n}']",
    max_pages=10,
)
