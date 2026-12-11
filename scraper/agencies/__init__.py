"""All agencies, in the order the updater visits them. To add one: create a module with AGENCY and list it here."""
from . import (sunbelt, seventh_heaven, harbourtown, breg, qvillas, lux_realty, remax, caribbean_homes,
               private_secondhome, sunwise)

AGENCIES = [m.AGENCY for m in (sunbelt, seventh_heaven, harbourtown, breg, qvillas, lux_realty, remax,
                               caribbean_homes, private_secondhome, sunwise)]
BY_CODE = {a.code: a for a in AGENCIES}
