# Bonaire listings

Property for sale on Bonaire from Sunbelt Realty, 7th Heaven Properties, Harbourtown,
Bonaire Real Estate Group, Qvillas, Lux Realty, RE/MAX Paradise Homes, Caribbean Homes and a few
single listings, on one map.

* `index.html` — the app, live at `https://buildnshipnadjust.github.io/bonaire-listings/`.
  It loads this repository's `listings.json` by itself; Settings is only needed for a fork.
* `listings.json` — the current listings. Rewritten by the updater every 6 hours.
* `scraper/` — the updater, one module per agency (see `scraper/README.md`).
  Run it with `python -m scraper --verbose`.
* `.github/workflows/update-listings.yml` — runs the updater every 6 hours on GitHub's free servers.

## Is it working?

Open the **Actions** tab. Every run of "Update listings" should have a green tick. Click a run,
then "Read the agency websites", to see one line per agency, for example

    SB Sunbelt Realty: 57 listings on 5 page(s); +1 new, -0 removed, 2 updated

An agency whose website can't be read is reported as `FAILED` and keeps its previous listings,
so a broken or blocked website never empties the app. The app shows the same status per agency
at the bottom of the page.

## Safety rules in the updater

* An agency that suddenly shows far fewer listings than before keeps its previous listings.
* A listing is removed only after it is missing (or marked sold) in two runs in a row.
* Hand-checked titles, neighbourhoods and listing dates are never overwritten; price, status
  and photo are kept current. A lower price is shown as a price cut for 90 days.

## Run it by hand

    python -m scraper --verbose          # update listings.json
    python -m scraper --only SB,QV --dry # test two agencies without saving
