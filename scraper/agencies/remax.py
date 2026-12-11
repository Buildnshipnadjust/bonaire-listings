"""RE/MAX Paradise Homes Bonaire (bonairehomes.com). The site builds its listings with JavaScript, so it is
read with the headless browser."""
from .base import Agency

AGENCY = Agency(
    code="RX", name="RE/MAX Paradise Homes", site="https://www.bonairehomes.com/",
    pages=lambda n: "https://www.bonairehomes.com/listings" + (f"?page={n}" if n > 1 else ""),
    link=r"^https?://(?:www\.)?bonairehomes\.com/(?:[a-z]{2}/)?(?:listings?|propert(?:y|ies)|homes?)/([^/?#]*\d[^/?#]*)/?$",
    url=lambda m: m.group(0).rstrip("/"),
    render="browser", max_pages=12,
)
