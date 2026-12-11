# scraper

Reads the Bonaire agency websites and keeps `listings.json` (and the built-in copy in `index.html`) up to date.
GitHub Actions runs it every 6 hours: `.github/workflows/update-listings.yml`.

```
python -m scraper --verbose          # normal run
python -m scraper --only RM,CH       # some agencies only
python -m scraper --dry              # don't write anything
python -m scraper --diagnose RM,CH   # show how list pages are read (cards, links, first listings)
```

## Layout

| Path | What it does |
|---|---|
| `agencies/` | one file per agency: list-page URLs, listing-link pattern, plain HTTP or headless browser |
| `core/fetch.py` | gets pages: plain HTTP, or Playwright (Chromium) for sites that build listings with JavaScript |
| `core/listpage.py` | finds listing cards on a list page (by `card` selector, or automatically around each listing link) |
| `core/fields.py` | price, currency, bedrooms, bathrooms, m², type, area, status, title |
| `core/detail.py`, `core/gallery.py` | detail pages: missing fields and up to 5 photos |
| `run.py` | merges everything into `listings.json` safely |
| `site.py` | refreshes the snapshot and the no-JavaScript list in `index.html` |

## Adding an agency

1. Copy `agencies/caribbean_homes.py` to a new file, give it a new two-letter `code`, `name`, `site`,
   `pages` (URL of list page n) and `link` (regex of a listing's URL).
   Use `render="browser"` if the site only shows listings after JavaScript runs.
2. Add the module to `agencies/__init__.py`.
3. Actions → Update listings → Run workflow, with "diagnose" set to the new code, and check the log.
   The app picks up the name and website automatically from `listings.json`.

## Rules

* A random pause of 1.5–4 s between requests to the same website; robots.txt is honoured.
* A website that refuses (HTTP 401/403/429 or a bot check) is not asked again that run and is never worked around.
  Its last listings are kept and the app shows a notice with a link to the agency's own site.
* An agency that fails, or suddenly shows far fewer listings, keeps its previous listings.
* A listing is removed only after being missing (or marked sold) in two successful runs; at most 30% at once.
* `seen` (first seen), `listed` dates and hand-checked titles and areas are never overwritten.

## listings.json

`{version, updated, runs, fx:{usd_per_eur,date,source}, sources:{CODE:{name, site, ok, found, added, removed, changed, msg, checked, last_ok}}, listings:[…]}`

Each listing: `src` agency code · `title` · `note` · `area` neighbourhood code (map position) · `price` · `cur` `$`/`€` ·
`status` `a` for sale / `p` under offer / `s` coming soon · `kind` `h` house / `a` apartment / `l` land / `c` commercial ·
`beds` · `baths` · `size` e.g. `117 m² · plot 901 m²` · `url` · `listed` date + `dq` how exact · `photo` · `photos[]` ·
`seen` first seen · `was`/`chg` previous price and when it changed · `miss` missed runs.
