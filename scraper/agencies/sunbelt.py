"""Sunbelt Realty Bonaire. Its website currently refuses automatic reading (HTTP 403). The updater makes one
normal request per run; while Sunbelt refuses, its last hand-checked listings are kept and the app links to
Sunbelt's own site. If Sunbelt allows reading again, this parser takes over automatically."""
from .base import Agency

AGENCY = Agency(
    code="SB", name="Sunbelt Realty", site="https://www.sunbeltbonaire.com/en/for-sale",
    pages=lambda n: f"https://www.sunbeltbonaire.com/en/for-sale?page={n}",
    link=r"^https?://(?:www\.)?sunbeltbonaire\.com/en/for-sale/([a-z0-9]+(?:-[a-z0-9]+){2,})/?$",
    url=lambda m: f"https://www.sunbeltbonaire.com/en/for-sale/{m.group(1)}",
    max_pages=10,
)
