"""Lux Realty Bonaire, read from its agency page on the Second Home portal."""
from .base import Agency

AGENCY = Agency(
    code="LX", name="Lux Realty Bonaire (on Second Home)", site="https://www.secondhome.nl/en/makelaar/lux-realty-bonaire",
    pages=lambda n: "https://www.secondhome.nl/en/makelaar/lux-realty-bonaire" + (f"?page={n}" if n > 1 else ""),
    link=r"^https?://(?:www\.)?secondhome\.nl/en/property/bonaire/([a-z0-9-]+)/([a-z-]+)-(\d+)/?$",
    url=lambda m: f"https://www.secondhome.nl/en/property/bonaire/{m.group(1)}/{m.group(2)}-{m.group(3)}/",
    key=lambda m: m.group(3), max_pages=4,
)
