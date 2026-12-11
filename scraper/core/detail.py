"""Read one listing page: title, photo, price, rooms, sizes, gallery."""
from __future__ import annotations
import html, json, re
from urllib.parse import urljoin
from .dom import parse_html, elems, text
from .fields import _cur, find_price, ON_REQUEST, find_count, RE_BEDS, RE_BATHS, find_sizes
from .gallery import page_images, pick_gallery, NOISE_RE

def detail_info(url, fetcher, render="http", hosts=()):
    page = fetcher.render(url, scroll=False) if render == "browser" else fetcher.get(url)
    root = parse_html(page)
    meta = {}
    for e in elems(root):
        if e.tag == "meta":
            k = (e.a("property") or e.a("name") or e.a("itemprop")).lower()
            if k and e.a("content") and k not in meta:
                meta[k] = html.unescape(e.a("content"))
    ld = []
    for e in elems(root):
        if e.tag == "script" and "ld+json" in e.a("type"):
            try:
                ld.append(json.loads("".join(x for x in e.kids if isinstance(x, str))))
            except Exception:
                pass
    out = {"title": meta.get("og:title") or next((text(h) for h in elems(root) if h.tag == "h1"), None),
           "photo": meta.get("og:image") or meta.get("twitter:image"),
           "desc": meta.get("og:description") or meta.get("description") or ""}
    def walk(o):
        if isinstance(o, dict):
            yield o
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)
    for d in (x for blob in ld for x in walk(blob)):
        offers = d.get("offers")
        if isinstance(offers, list) and offers:
            offers = offers[0]
        if isinstance(offers, dict) and offers.get("price") and "price" not in out:
            try:
                out["price"] = int(float(str(offers["price"]).replace(",", "")))
                out["cur"] = _cur(str(offers.get("priceCurrency", "USD")))
            except ValueError:
                pass
        for k in ("numberOfBedrooms", "numberOfRooms"):
            if d.get(k) and "beds" not in out:
                try:
                    out["beds"] = int(float(str(d[k])))
                except ValueError:
                    pass
        if isinstance(d.get("floorSize"), dict) and "live" not in out:
            try:
                out["live"] = int(float(str(d["floorSize"].get("value"))))
            except (TypeError, ValueError):
                pass
    if "price" not in out and meta.get("product:price:amount"):
        try:
            out["price"] = int(float(meta["product:price:amount"].replace(",", "")))
            out["cur"] = _cur(meta.get("product:price:currency", "USD"))
        except ValueError:
            pass
    site_part = lambda n: n.tag in ("nav", "aside", "form") or (n.tag in ("header", "footer") and n.parent is not None and n.parent.tag in ("body", "html", "#root"))
    noise = lambda n: n.tag not in ("html", "body") and (site_part(n) or NOISE_RE.search(n.a("class") + " " + n.a("id")))
    main = next((e for e in elems(root) if e.tag == "main"), None) or root
    body = text(main, noise)
    out["text"] = body[:6000]
    if "price" not in out:
        priced = [text(e, noise) for e in elems(main) if re.search(r"price|prijs", e.a("class"), re.I)]
        pr = next((p for p in map(find_price, priced) if p), None) or find_price(body[:2500])
        if pr:
            out["price"], out["cur"] = pr
    out["on_request"] = bool(ON_REQUEST.search(body[:2500]))
    out.setdefault("beds", find_count(body, RE_BEDS))
    out["baths"] = find_count(body, RE_BATHS)
    lv, pl = find_sizes(body[:4000])
    out.setdefault("live", lv)
    out["plot"] = pl
    out["status"] = "x" if re.search(r"\b(sold|verkocht|te huur|for rent)\b", out["title"] or "", re.I) else "a"
    og = urljoin(url, out["photo"]) if out.get("photo") else None
    cands = page_images(main, url, noise)
    if main is not root:      # some themes put the gallery, or its phone-sized copies, outside <main>
        light = lambda n: n.tag not in ("html", "body") and NOISE_RE.search(n.a("class") + " " + n.a("id"))
        cands += page_images(root, url, light)
    out["gallery"] = pick_gallery(cands, url, og, 24, hosts)
    return out
