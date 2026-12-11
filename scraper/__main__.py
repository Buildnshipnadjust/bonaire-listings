"""python -m scraper [--only SB,RM] [--dry] [--verbose] [--diagnose CODE] [--fixtures DIR]"""
import argparse, json, os
from .run import run, HERE
from .agencies import BY_CODE
from .core.fetch import Fetcher
from .core.listpage import scrape_agency


def diagnose(code):
    """Show how an agency's list pages are read: which elements count as cards and the first listings."""
    ag = BY_CODE[code]
    f = Fetcher(verbose=True)
    try:
        found, labels, pages, diag = scrape_agency(ag, f, verbose=True)
        print(f"== {code} {ag.name}: {len(found)} listings on {pages} page(s); status labels seen: {labels}")
        print("   card elements:", diag["cards"])
        for url, links, new in diag["pages"]:
            print(f"   {url}: {links} links, {new} new")
        for k, v in list(found.items())[:6]:
            print("  ", k, "|", v.get("title"), "|", v.get("price"), v.get("cur"), "|", v.get("status"),
                  "| bd", v.get("beds"), "ba", v.get("baths"), "|", v.get("live"), v.get("plot"), "|", (v.get("photo") or "")[:90])
    except Exception as e:
        print(f"== {code}: {type(e).__name__}: {e}")
    finally:
        f.close()


def main():
    ap = argparse.ArgumentParser(prog="python -m scraper")
    ap.add_argument("--only", help="comma-separated agency codes, e.g. SB,RM")
    ap.add_argument("--dry", action="store_true", help="don't write listings.json")
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--out", default=os.path.join(HERE, "listings.json"))
    ap.add_argument("--site", default=os.path.join(HERE, "index.html"), help="index.html to refresh ('' to skip)")
    ap.add_argument("--fixtures", help="folder with index.json mapping URLs to saved pages (tests)")
    ap.add_argument("--diagnose", help="comma-separated agency codes: print what the list pages look like, change nothing")
    a = ap.parse_args()
    if a.diagnose:
        for code in a.diagnose.split(","):
            diagnose(code.strip())
        return
    fixtures = None
    if a.fixtures:
        with open(os.path.join(a.fixtures, "index.json")) as f:
            fixtures = {u: os.path.join(a.fixtures, p) for u, p in json.load(f).items()}
    run(a.out, set(a.only.split(",")) if a.only else None, a.dry, a.verbose, fixtures, a.site or None)


if __name__ == "__main__":
    main()
