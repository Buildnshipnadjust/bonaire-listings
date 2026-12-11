"""Photo galleries: find a listing's own pictures on its detail page, pick phone-sized copies, drop other homes' photos."""
from __future__ import annotations
import html, re
from urllib.parse import urljoin, urlsplit
from .dom import Node, SKIP_TEXT
from .fields import BAD_IMG, best_from_srcset

GALLERY_SIZE = 5

def _reg_domain(u):
    host = urlsplit(u).netloc.lower().split(":")[0]
    return ".".join(host.split(".")[-2:])

def img_key(u):
    """Same picture in different sizes -> same key."""
    u = re.sub(r"^https?://[^/]*optimole\.com/.*?/(https?://)", r"\1", u)
    u = u.split("?")[0].lower()
    u = re.sub(r"-\d{2,4}x\d{2,4}(?=\.\w+$)", "", u)
    u = re.sub(r"-scaled(?=\.\w+$)", "", u)
    u = re.sub(r"_\d{2,4}x\d{2,4}(?=\.\w+$)", "", u)
    u = re.sub(r"/(thimg_|th)(?=[^/]*$)", "/img_", u)
    u = re.sub(r"/uploads/object/\d+x\d+/", "/uploads/object/", u)
    u = re.sub(r"\.(jpe?g|png|webp|avif)$", "", u)
    u = re.sub(r"(/media/cache/images/.+)/[0-9a-f]{32}$", r"\1", u)
    u = re.sub(r"/(\d{3,4})$", "", u)
    return u

def img_width(u):
    for pat in (r"-(\d{2,4})x\d{2,4}\.\w+(\?|$)", r"_(\d{2,4})x\d{2,4}\.\w+(\?|$)", r"/w:(\d+)/", r"/uploads/object/(\d+)x\d+/",
                r"/(\d{3,4})\.(jpe?g|webp)(\?|$)"):
        m = re.search(pat, u)
        if m:
            return int(m.group(1))
    return None

def pick_gallery(cands, listing_url, first=None, limit=GALLERY_SIZE, hosts=()):
    """Up to `limit` distinct pictures, preferring a size that suits a phone screen (~700 px)."""
    dom = _reg_domain(listing_url)
    best, order, widest = {}, [], {}
    for u in ([first] if first else []) + cands:
        if not u or BAD_IMG.search(u) or not u.startswith("http"):
            continue
        d = _reg_domain(u)
        if d != dom and "optimole.com" not in d and d not in ("secondhome.nl",) + tuple(hosts):
            continue
        k = img_key(u)
        w = img_width(u)
        widest[k] = max(widest.get(k, 0), w or 10**4)
        score = abs(w - 700) if w and w >= 300 else (9000 if w else 2000)
        if k not in best:
            order.append(k)
            best[k] = (score, u)
        elif score < best[k][0]:
            best[k] = (score, u)
    return [best[k][1] for k in order if widest[k] >= 250][:limit]     # all-small pictures are icons or agent photos

def page_images(root, base, skip):
    """Picture links in the main part of a page, in page order."""
    out = []
    stack = [root]
    while stack:
        n = stack.pop()
        if not isinstance(n, Node) or n.tag in SKIP_TEXT or skip(n):
            continue
        if n.tag in ("img", "source"):
            try:
                small = 0 < int(n.a("width") or 0) < 150 or 0 < int(n.a("height") or 0) < 100
            except ValueError:
                small = False
            if not small:
                for k in ("data-srcset", "srcset", "data-lazy-srcset"):
                    if n.a(k):
                        out.append(best_from_srcset(n.a(k)))
                for k in ("data-opt-src", "data-src-img", "data-src", "data-lazy-src", "data-original", "data-full", "data-large", "data-bg", "src"):
                    if n.a(k):
                        out.append(n.a(k))
        else:
            # gallery items often keep the picture in a data attribute (data-src, data-thumb, data-src-img, ...)
            for k in ("data-src", "data-src-img", "data-full", "data-large", "data-image", "data-zoom-image", "data-thumb", "data-opt-src"):
                v = n.a(k)
                if v and re.search(r"\.(jpe?g|png|webp|avif)(\?|$)", v, re.I):
                    out.append(v)
        if n.tag == "a" and re.search(r"\.(jpe?g|png|webp)(\?|$)", n.a("href"), re.I):
            out.append(n.a("href"))
        m = re.search(r"url\(['\"]?([^'\")]+)", n.a("style"))
        if m:
            out.append(m.group(1))
        stack.extend(reversed(n.kids))
    res = []
    for u in out:
        if u:
            u = urljoin(base, html.unescape(u.strip()))
            res.append(u.replace("http://", "https://", 1))
    return res

# a class or id word that marks page furniture (whole words, so "has-menu" on <body> doesn't hide the page)
NOISE_RE = re.compile(r"(?:^|[\s_-])(related|similar|footer|navbar|menu|sidebar|cookie)(?:$|[\s_-])", re.I)   # not "widget": page builders wrap everything in widgets

def clean_galleries(listings):
    """Drop pictures that belong to other listings ("similar homes" strips) or that appear on many pages (banners).
    A picture found on exactly two listing pages stays with the page where it comes first (its own gallery
    is near the top; the other page shows it lower down as a related home)."""
    from collections import defaultdict
    mains = defaultdict(set)
    for x in listings:
        if x.get("photo"):
            mains[img_key(x["photo"])].add(id(x))
    where = defaultdict(list)            # key -> [(position, listing id)]
    for x in listings:
        for i, u in enumerate(x.get("photos") or []):
            where[img_key(u)].append((i, id(x)))
    for x in listings:
        ph = x.get("photos") or []
        if not ph:
            continue
        own = img_key(x.get("photo") or ph[0])
        keep, seen = [], set()
        for i, u in enumerate(ph):
            k = img_key(u)
            if k in seen:
                continue
            others = {lid for _, lid in where[k] if lid != id(x)}
            ok = i == 0 or k == own
            if not ok and not (mains[k] - {id(x)}):
                if not others:
                    ok = True
                elif len(others) == 1:
                    other_pos = min(p for p, lid in where[k] if lid != id(x))
                    ok = i < other_pos
            if ok:
                keep.append(u)
                seen.add(k)
        x["photos"] = keep[:GALLERY_SIZE]
