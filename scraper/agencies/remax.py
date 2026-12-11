"""RE/MAX Paradise Homes Bonaire (bonairehomes.com). The site builds its listings with JavaScript and pages
through them with buttons, so it is read with the headless browser, clicking "next page" like a visitor.
7th Heaven Properties shows the same RE/MAX listings (same listing numbers); those are left out here so a
home is not shown twice."""
import re
from .base import Agency

ID = re.compile(r"(9\d{8}-\d+)/?$")
TYPE = re.compile(r"^(?:vacant land|land|villa|condo/apartment|condo|apartment|townhouse|house|building|commercial|"
                  r"residential|lot|plot)\s+", re.I)


def tidy(t):
    """"Vacant Land Crown Shores lot 37 Sabadeco, Bonaire, Bonaire" -> "Crown Shores lot 37 Sabadeco"."""
    t = TYPE.sub("", t.strip())
    t = re.sub(r"(?:,\s*Bonaire)+\s*$", "", t, flags=re.I)
    return t.strip(" ,")

AGENCY = Agency(
    code="RX", name="RE/MAX Paradise Homes", site="https://www.bonairehomes.com/listings?ListingClass=-1&TransactionTypeUID=261",
    pages=lambda n: "https://www.bonairehomes.com/listings?ListingClass=-1&TransactionTypeUID=261",
    link=r"^https?://(?:www\.)?bonairehomes\.com/[a-z]{2}-[a-z]{2}/listings/(?:[a-z-]+/)*for-sale/[a-z0-9-]+/([a-z0-9-]+)/(9\d{8}-\d+)/?$",
    url=lambda m: m.group(0).rstrip("/"),
    key=lambda m: m.group(2), hid=lambda m: int(m.group(2).split("-")[1]),
    render="browser", wait_for="a[href*='/listings/'][href*='/for-sale/']",
    next_page=lambda n: "button[aria-label='Go to next page']",
    title_fix=tidy, same_as="RM", img_hosts=("gryphtech.com",), ident=lambda url: (ID.search(url.split("?")[0].rstrip("/")) or [None, None])[1],
    max_pages=8,
)
