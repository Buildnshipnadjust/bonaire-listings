"""Sunwise Bonaire: a single listing in its blog, only re-checked."""
from .base import Agency

AGENCY = Agency(code="SW", name="Sunwise Bonaire",
                site="https://sunwisebonaire.com/blog/homes-for-sale-bonaire-find-your-dream-property", check_only=True)
