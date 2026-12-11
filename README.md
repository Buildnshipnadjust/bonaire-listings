# Bonaire listings

Property for sale on Bonaire from Sunbelt Realty, 7th Heaven Properties, Harbourtown,
Bonaire Real Estate Group, Qvillas, Lux Realty and a few single listings, on one map.

* `index.html` — the app (same file as `bonaire-property.html`). With GitHub Pages switched on it
  lives at `https://<your-username>.github.io/bonaire-listings/`.
* `listings.json` — the current listings. Rewritten by the updater every 6 hours.
* `update.py` — the updater. Reads each agency's "for sale" pages and merges new listings,
  price changes and "under offer" labels into `listings.json`. Standard Python, nothing to install.
* `.github/workflows/update.yml` — runs `update.py` every 6 hours on GitHub's free servers.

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

    python3 update.py --verbose          # update listings.json
    python3 update.py --only SB,QV --dry # test two agencies without saving
