"""Qvillas (Django site)."""
from .base import Agency

AGENCY = Agency(
    code="QV", name="Qvillas", site="https://www.qvillas.com/en/for-sale",
    pages=lambda n: "https://www.qvillas.com/en/for-sale" + (f"?page={n}" if n > 1 else ""),
    link=r"^https?://(?:www\.)?qvillas\.com/en/for-sale/([a-z0-9]+(?:-[a-z0-9]+)*)/?$",
    url=lambda m: f"https://www.qvillas.com/en/for-sale/{m.group(1)}",
    max_pages=8,
)
