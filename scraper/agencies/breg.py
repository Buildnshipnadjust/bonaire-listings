"""Bonaire Real Estate Group (Houzez theme)."""
from .base import Agency

AGENCY = Agency(
    code="BR", name="Bonaire Real Estate Group", site="https://bonairerealestategroup.com/listings-for-sale/",
    pages=lambda n: "https://bonairerealestategroup.com/listings-for-sale/" + (f"page/{n}/" if n > 1 else ""),
    link=r"^https?://(?:www\.)?bonairerealestategroup\.com/property/([a-z0-9-]+)/?$",
    url=lambda m: f"https://bonairerealestategroup.com/property/{m.group(1)}/",
    max_pages=8,
)
