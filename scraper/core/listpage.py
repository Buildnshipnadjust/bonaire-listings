"""Read an agency's list pages and turn each listing card into a dict of fields."""
from __future__ import annotations
import html, re
from urllib.error import HTTPError
from urllib.parse import urljoin
from .dom import Node, parse_html, elems, strings, text, select
from .fields import (find_price, ON_REQUEST, find_status, good_title, find_count, RE_BEDS, RE_BATHS,
                     icon_count, find_sizes, find_photo)

def card_label(n):
    """Short description of a card element, e.g. 'article.property' (used in the diagnostics)."""
    cls = ".".join(n.a("class").split()[:3])
    return n.tag + ("." + cls if cls else "")


def scrape_agency(ag, fetcher, verbose=False):
    """All listings on an agency's list pages -> ({key: fields}, labels_seen, pages_read, diagnostics)."""
    found, order = {}, 0
    labels_seen = False
    pages = 0
    diag = {"cards": {}, "pages": []}
    if ag.next_page:
        clicked = fetcher.render_pages(ag.pages(1), ag.next_page, ag.max_pages, ag.wait_for)
    for n in range(1, ag.max_pages + 1):
        url = ag.pages(1 if ag.next_page else n)
        try:
            if ag.next_page:
                page = next(clicked, None)
                if page is None:
                    break
            else:
                page = fetcher.render(url, ag.wait_for) if ag.render == "browser" else fetcher.get(url)
        except HTTPError as e:
            if n > 1 and e.code in (404, 410):
                break
            raise
        pages += 1
        root = parse_html(page)
        anchors = []
        for e in elems(root):
            if e.tag != "a" or not e.a("href"):
                continue
            m = ag.match(urljoin(url, html.unescape(e.a("href"))))
            if m:
                anchors.append((e, m))
        cards_by_selector = {id(c): c for c in select(root, ag.card)} if ag.card else {}
        owner = {}            # id(node) -> set of listing keys inside it
        for e, m in anchors:
            k = ag.key_of(m)
            p = e
            while p is not None:
                owner.setdefault(id(p), set()).add(k)
                p = p.parent
        new_here = 0
        for e, m in anchors:
            k = ag.key_of(m)
            if k in found and found[k].get("_page") != n:
                continue
            card = None
            if cards_by_selector:
                p = e
                while p is not None and id(p) not in cards_by_selector:
                    p = p.parent
                card = p
            if card is None:
                card = e
                while card.parent is not None and len(owner.get(id(card.parent), ())) == 1 and not _page_level(card.parent):
                    card = card.parent
            t = text(card)
            if len(t) > 3000:     # climbed too far (page with a single listing)
                card, t = e, text(e)
            info = found.get(k)
            if info is None:
                order += 1
                new_here += 1
                diag["cards"][card_label(card)] = diag["cards"].get(card_label(card), 0) + 1
                info = found[k] = {"_page": n, "order": order, "url": ag.url_of(m),
                                   "hid": ag.hid(m) if ag.hid else 0,
                                   "slug": m.group(0).rstrip("/").split("/")[-1]}
            if len(t) <= len(info.get("_text", "")):
                continue
            info["_text"] = t
            pr = find_price(t)
            info["price"], info["cur"] = (pr if pr else (None, None))
            info["on_request"] = bool(ON_REQUEST.search(t))
            info["status"], seen_label = find_status(card)
            labels_seen |= seen_label
            heads = [text(h) for h in elems(card) if h.tag in ("h1", "h2", "h3", "h4", "h5", "h6")]
            named = [text(h) for h in elems(card) if re.search(r"title|name|address|street|adres", h.a("class"), re.I)]
            links = [text(a) for a, _ in anchors if a is e or _within(a, card)]
            alts = [a.a("alt") for a in elems(card) if a.tag == "img"]
            info["title"] = next((x for x in map(good_title, heads + named + links + alts) if x), None)
            if ag.title_fix and info["title"]:
                info["title"] = ag.title_fix(info["title"]) or info["title"]
            info["labels"] = " ".join(s.strip() for s in strings(card) if 0 < len(s.strip()) <= 30 and not re.search(r"\d", s))
            info["beds"] = find_count(t, RE_BEDS) or icon_count(card, ("bed", "slaap"))
            info["baths"] = find_count(t, RE_BATHS) or icon_count(card, ("bath", "badkamer", "shower"))
            info["live"], info["plot"] = find_sizes(t)
            info["photo"] = find_photo(card, url)
        diag["pages"].append((url, len(anchors), new_here))
        if verbose:
            print(f"   page {n}: {len(anchors)} links, {new_here} new listings")
        if new_here == 0:
            break
    if ag.next_page:
        clicked.close()
    for v in found.values():
        v.pop("_page", None)
    return found, labels_seen, pages, diag

PAGE_TAGS = {"#root", "html", "body", "main", "nav", "header", "footer", "form", "select", "h1"}

def _page_level(n):
    """True for elements that are (or contain) page furniture rather than one listing card."""
    if n.tag in PAGE_TAGS:
        return True
    return any(isinstance(k, Node) and k.tag in PAGE_TAGS for k in elems(n) if k is not n)

def _within(node, anc):
    while node is not None:
        if node is anc:
            return True
        node = node.parent
    return False
