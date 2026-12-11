"""Keep index.html in step with listings.json: the built-in snapshot (used when the page can't fetch data)
and a plain list for visitors and tools that don't run JavaScript."""
from __future__ import annotations
import html, json, re

SNAP_OPEN = '<script type="application/json" id="snap">'
NS_OPEN, NS_CLOSE = "<!--NOSCRIPT-->", "<!--/NOSCRIPT-->"


def _noscript(db):
    rows = []
    for x in sorted(db.get("listings", []), key=lambda x: x.get("price") or 10**12):
        if x.get("status") not in (None, "a"):
            continue
        p = x.get("price")
        price = "Price on request" if not p else f"{x.get('cur', '$')}{p:,}"
        rows.append(f'<li><a href="{html.escape(x["url"])}">{html.escape(x["title"])}</a> – {price}</li>')
    return (f"<noscript><section style=\"padding:16px\"><h2>{len(rows)} listings for sale</h2>"
            f"<p>This page needs JavaScript for the map, filters and photos. The plain list:</p>"
            f"<ul>{''.join(rows)}</ul><p><a href=\"listings.json\">All data (listings.json)</a></p></section></noscript>")


def refresh_site(path, db):
    with open(path, encoding="utf-8") as f:
        page = f.read()
    i = page.find(SNAP_OPEN)
    j = page.find("</script>", i)
    if i < 0 or j < 0:
        return False
    snap = json.dumps(db, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = page[:i + len(SNAP_OPEN)] + snap + page[j:]
    if NS_OPEN in page and NS_CLOSE in page:
        a, b = page.index(NS_OPEN) + len(NS_OPEN), page.index(NS_CLOSE)
        page = page[:a] + _noscript(db) + page[b:]
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    return True
