"""7th Heaven Properties (WordPress). Cards link to /real-estate/bonaire/<slug>-<listing id>/."""
from .base import Agency

AGENCY = Agency(
    code="RM", name="7th Heaven Properties", site="https://www.7thheavenproperties.com/real-estate/bonaire/",
    pages=lambda n: "https://www.7thheavenproperties.com/real-estate/bonaire/" + (f"page/{n}/" if n > 1 else ""),
    link=r"^https?://(?:www\.)?7thheavenproperties\.com/real-estate/bonaire/([a-z0-9-]*-\d{6,}(?:-\d+)?)/?$",
    url=lambda m: f"https://www.7thheavenproperties.com/real-estate/bonaire/{m.group(1)}/",
    max_pages=15,
)
