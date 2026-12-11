"""A private seller on Second Home: a single listing that is only re-checked."""
from .base import Agency

AGENCY = Agency(code="PV", name="Private seller (on Second Home)", site="", check_only=True)
