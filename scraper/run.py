"""The updater: read every agency, merge into listings.json, keep data safe when a site fails.

Safety rules, so a broken or blocked website never wipes good data:
  * an agency whose pages fail, refuse, or suddenly show far fewer listings keeps its previous listings;
  * a listing disappears only after it is missing (or marked sold) in two successful runs in a row;
  * hand-checked details (title, area, listing date) are never overwritten; price, status and photos stay current;
  * "seen" (first_seen) and "listed" dates of existing listings are kept.
"""
from __future__ import annotations
import json, os, re
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import urljoin

from .agencies import AGENCIES, BY_CODE
from .core.fetch import Fetcher, Refused
from .core.listpage import scrape_agency
from .core.detail import detail_info
from .core.fields import (BAD_IMG, NOT_LISTING, ON_REQUEST, find_kind, find_area, street_key, good_title, clean_title,
                          slug_title, size_string, ulid_date, upload_date)
from .core.gallery import pick_gallery, clean_galleries
from .site import refresh_site

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOW = datetime.now(timezone.utc).replace(microsecond=0)
TODAY = NOW.date().isoformat()
MAX_DETAIL_FETCHES = 90          # per run, for new listings / photo galleries
MAX_DETAIL_PER_SOURCE = 20
GALLERY_SIZE = 5
GALLERY_RETRY_DAYS = 14
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
AREA_NAMES = {"kra": "Kralendijk centre", "kras": "Kralendijk south", "lec": "Playa Lechi & Harbour Village", "hato": "Hato",
    "ant": "Antriol", "nsal": "Noord Saliña", "nik": "Nikiboko", "tk": "Tera Kora", "naw": "Nawati", "amb": "Amboina",
    "vr": "Vista Royal", "vlijt": "Saliña di Vlijt", "bel": "Belnem", "pv": "Punt Vierkant", "sp": "Sabal Palm / La Palma",
    "sab": "Sabadeco", "sb": "Santa Barbara", "cc": "Caribbean Club", "bb": "Bona Bista", "sbl": "Seru Blenchi",
    "lag": "Lagoen", "kun": "Kunuku", "sg": "Seru Grandi", "rin": "Rincon", "mon": "Montaña", "lac": "Sorobon & Lac Bay",
    "unk": "Bonaire"}
KIND_NAMES = {"h": "House / villa", "a": "Apartment", "l": "Land", "c": "Commercial"}

NEWS_FILE = os.path.join(HERE, "new_listings.md")

def write_news(news, cuts, fx):
    """A short message about new listings; the workflow turns it into a GitHub issue, which GitHub emails you."""
    if os.path.exists(NEWS_FILE):
        os.remove(NEWS_FILE)
    if not news:
        return
    rate = fx.get("usd_per_eur") or 1.0864
    def price(x, p=None):
        p = x.get("price") if p is None else p
        if not p:
            return "Price on request"
        if x.get("cur") == "€":
            return f"€{p:,} (≈ ${round(p * rate, -3):,.0f})"
        return f"${p:,} (≈ €{round(p / rate, -3):,.0f})"
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    site = f"https://{repo.split('/')[0].lower()}.github.io/{repo.split('/')[1]}/" if "/" in repo else ""
    lines = []
    for x in sorted(news, key=lambda x: x.get("price") or 10**12):
        bits = [KIND_NAMES.get(x.get("kind"), ""), f"{x['beds']} bd" if x.get("beds") else "", x.get("size", ""),
                (BY_CODE[x["src"]].name if x["src"] in BY_CODE else x["src"])]
        if x.get("status") == "p":
            bits.insert(0, "under offer")
        lines.append(f"### [{x['title']}]({x['url']})\n**{price(x)}** · {AREA_NAMES.get(x.get('area'), 'Bonaire')}\n"
                     f"{' · '.join(b for b in bits if b)}\n")
        if x.get("photo"):
            lines.append(f"<img src=\"{x['photo']}\" width=\"360\">\n")
    if cuts:
        lines.append("### Price cuts\n" + "\n".join(f"- [{x['title']}]({x['url']}): {price(x, a)} → **{price(x, b)}**" for x, a, b in cuts))
    if site:
        lines.append(f"\n[Open the Bonaire property map]({site})")
    n = len(news)
    title = f"{n} new listing{'s' if n != 1 else ''} on Bonaire: " + ", ".join(x["title"] for x in news[:3]) + ("…" if n > 3 else "")
    with open(NEWS_FILE, "w", encoding="utf-8") as f:
        f.write(title[:240] + "\n" + "\n".join(lines) + "\n")
    print(f"Wrote notification for {n} new listing(s).")

# --------------------------------------------------------------------------- merge
def listing_key(src, url):
    ag = BY_CODE.get(src)
    m = ag.match(url) if ag else None
    return src + ":" + (ag.key_of(m) if m else url.lower().rstrip("/"))


def run(out_path, only=None, dry=False, verbose=False, fixtures=None, site_html=None):
    with open(out_path, encoding="utf-8") as f:
        db = json.load(f)
    fetcher = Fetcher(fixtures=fixtures, verbose=verbose)
    first_run = not db.get("runs")
    old = db["listings"]
    learned = {}
    for x in old:
        k = street_key(x["title"])
        if k and x.get("area") and x["area"] != "unk":
            learned.setdefault(k, x["area"])
    by_key = {listing_key(x["src"], x["url"]): x for x in old}
    status = db.get("sources", {})
    detail_budget = [MAX_DETAIL_FETCHES]
    removed_total = added_total = 0
    news, cuts = [], []
    fx = db.get("fx") or {"usd_per_eur": 1.0864, "date": "2026-12-09", "source": "ECB"}
    try:
        xml = fetcher.get(ECB_URL)
        m = re.search(r"currency=['\"]USD['\"]\s+rate=['\"]([\d.]+)", xml)
        d_ = re.search(r"time=['\"](\d{4}-\d\d-\d\d)", xml)
        if m:
            fx = {"usd_per_eur": float(m.group(1)), "date": d_.group(1) if d_ else TODAY, "source": "ECB"}
            print(f"Exchange rate: 1 EUR = {fx['usd_per_eur']} USD ({fx['date']})")
    except Exception as e:
        print("Exchange rate not updated:", e)
    db["fx"] = fx

    def enrich(x, need_all, per_source=None, ag=None):
        if detail_budget[0] <= 0 or (per_source is not None and per_source[0] <= 0):
            return None
        detail_budget[0] -= 1
        if per_source is not None:
            per_source[0] -= 1
        try:
            return detail_info(x["url"], fetcher, (ag.detail or ag.render) if ag else "http", ag.img_hosts if ag else ())
        except Refused:
            raise
        except Exception as e:
            if verbose:
                print("   detail failed:", x["url"], e)
            return None

    def set_gallery(x, d):
        if d is None:
            return
        x["gal"] = TODAY
        ag = BY_CODE.get(x["src"])
        g = pick_gallery(d.get("gallery") or [], x["url"], x.get("photo") or None, 24, ag.img_hosts if ag else ())
        if g:
            x["photos"] = g
            if not x.get("photo"):
                x["photo"] = g[0]

    def wants_gallery(x):
        if len(x.get("photos") or []) >= 2:
            return False
        g = x.get("gal")
        return not g or (NOW.date() - datetime.fromisoformat(g).date()).days >= GALLERY_RETRY_DAYS

    def handle(ag):
        nonlocal removed_total, added_total
        code = ag.code
        mine = [x for x in old if x["src"] == code]
        st = {"name": ag.name, "site": ag.site, "checked": NOW.isoformat().replace("+00:00", "Z")}
        if ag.check_only:
            gone = 0
            for x in mine:
                try:
                    if x.get("photo") and not wants_gallery(x):
                        fetcher.get(x["url"])
                    else:
                        d = detail_info(x["url"], fetcher)
                        if d.get("photo") and not x.get("photo") and not BAD_IMG.search(d["photo"]):
                            x["photo"] = urljoin(x["url"], d["photo"])
                        set_gallery(x, d)
                    x["miss"] = 0
                except HTTPError as e:
                    if e.code in (404, 410):
                        x["miss"] = x.get("miss", 0) + 1
                        gone += x["miss"] >= 2
                except Exception:
                    pass
            if gone:
                drop = {id(x) for x in mine if x.get("miss", 0) >= 2}
                old[:] = [x for x in old if id(x) not in drop]
                removed_total += gone
            status[code] = dict(st, ok=True, last_ok=st["checked"], found=len(mine) - gone, added=0, removed=gone, msg="checked page still exists")
            print(f"{code} {ag.name}: re-checked {len(mine)} page(s), {gone} gone")
            return
        try:
            found, labels_seen, pages, diag = scrape_agency(ag, fetcher, verbose)
        except Refused as e:
            msg = e.why + "; kept the listings from the last successful check"
            status[code] = dict(status.get(code, {}), **st, ok=False, msg=msg)
            print(f"{code} {ag.name}: NOT READ - {msg}")
            return
        except Exception as e:
            msg = f"could not read the website ({type(e).__name__}: {str(e)[:120]}); kept previous listings"
            status[code] = dict(status.get(code, {}), **st, ok=False, msg=msg)
            print(f"{code} {ag.name}: FAILED - {msg}")
            return
        if verbose:
            print(f"   cards found as: {diag['cards']}")
        also = 0
        if ag.same_as and ag.ident:            # homes another agency in the app already shows
            other = BY_CODE.get(ag.same_as)
            by_id = {ag.ident(x["url"]): x for x in old if x["src"] == ag.same_as}
            shared = set(by_id) - {None}
            dup = {k for k, v in found.items() if ag.ident(v["url"]) in shared}
            # The other agency sometimes shows a euro price with a $ sign (same number). This agency's own
            # page has the right currency, so take it from here; keep euro prices current here too.
            for k in dup:
                v, y = found[k], by_id.get(ag.ident(found[k]["url"]))
                if not (y and v.get("price") and v.get("cur")):
                    continue
                if v["cur"] != y.get("cur", "$") and v["price"] == y.get("price"):
                    print(f"   currency fix: {y['title']}: {y.get('cur', '$')}{y['price']} -> {v['cur']}{v['price']}")
                    y["cur"] = v["cur"]
                elif v["cur"] == y.get("cur") == "€" and y.get("price") and v["price"] != y["price"]:
                    y["was"], y["chg"], y["price"] = y["price"], TODAY, v["price"]
            also = len(dup)
            found = {k: v for k, v in found.items() if k not in dup}
            if found == {} and also:
                gone = [x for x in mine]
                for x in gone:
                    x["miss"] = x.get("miss", 0) + 1
                old[:] = [x for x in old if not (x["src"] == code and x.get("miss", 0) >= 2)]
                status[code] = dict(st, ok=True, last_ok=st["checked"], found=0, added=0, removed=0, changed=0,
                                    msg=f"all {also} listings are also listed by {other.name if other else ag.same_as} and shown there")
                print(f"{code} {ag.name}: {status[code]['msg']}")
                return
        new_agency = first_run or not status.get(code, {}).get("last_ok")   # its listings aren't "new"
        live = {k: v for k, v in found.items() if v["status"] != "x"}
        sold = {k for k, v in found.items() if v["status"] == "x"}
        per_source = [MAX_DETAIL_PER_SOURCE]
        prev = len(mine)
        trusted = len(live) > 0 and not (prev >= 6 and len(live) < 0.45 * prev)
        added = removed = changed = 0
        seen_keys = set()
        for k, info in found.items():
            key = code + ":" + k
            seen_keys.add(key)
            x = by_key.get(key)
            if info["status"] == "x":
                seen_keys.discard(key)        # handled like a missing listing: gone after two runs
                continue
            if x is not None:
                x["miss"] = 0
                if info["price"] and info["cur"] == x.get("cur", "$") and x.get("price") != info["price"]:
                    if x.get("price"):
                        x["was"], x["chg"] = x["price"], TODAY
                        if info["price"] < x["price"]:
                            cuts.append((x, x["price"], info["price"]))
                    x["price"] = info["price"]
                    changed += 1
                elif info["on_request"] and not info["price"] and x.get("price"):
                    x["was"], x["chg"], x["price"] = x["price"], TODAY, None
                    changed += 1
                if labels_seen and info["status"] != x.get("status"):
                    x["status"] = info["status"]
                    changed += 1
                if info.get("photo") and info["photo"] != x.get("photo"):
                    x["photo"] = info["photo"]
                for f in ("beds", "baths"):
                    if not x.get(f) and info.get(f):
                        x[f] = info[f]
                continue
            if not trusted or NOT_LISTING.match(info["slug"]) or re.match(r"^silent listings?$", info["title"] or "", re.I):
                continue
            # a new listing
            d = enrich({"url": info["url"]}, True, per_source, ag)   # also gives the photo gallery
            d = d or {}
            price, cur = info["price"], info["cur"]
            if not price and d.get("price"):
                price, cur = d["price"], d.get("cur")
            if not price and not (info["on_request"] or d.get("on_request")):
                continue          # no price and no "on request": probably not a listing card
            stt = info["status"] if info["status"] != "a" else d.get("status", "a")
            if stt == "x":
                continue
            title = info["title"] or (good_title(clean_title(d.get("title") or "", code)) if d.get("title") else None) or slug_title(info["slug"])
            title = re.sub(r"\s+(for sale|te koop)$", "", title, flags=re.I)
            blob = " ".join([title, info["slug"].replace("-", " "), info.get("labels", "")])
            kind = find_kind(title, info["slug"], info.get("labels", ""), d.get("desc", ""), info["_text"]) or "h"
            beds = info.get("beds") or d.get("beds")
            baths = info.get("baths") or d.get("baths")
            live_m2, plot_m2 = info.get("live") or d.get("live"), info.get("plot") or d.get("plot")
            if kind == "h" and not beds and plot_m2 and not live_m2 and re.search(r"lot|plot|land|kavel|perceel", blob, re.I):
                kind = "l"
            if kind == "l" and beds:
                kind = "h"
            area = find_area(learned, blob, info["_text"], d.get("desc", ""), d.get("text", "")[:3000]) or "unk"
            photo = info.get("photo") or d.get("photo") or ""
            listed, dq = TODAY, ("b" if new_agency else "f")
            if code == "SB" and ulid_date(photo):
                listed = ulid_date(photo)
                dq = "b" if re.search(r"/properties/(01kzdz|01m201)", photo, re.I) else "x"
            elif code == "QV" and upload_date(photo):
                listed, dq = upload_date(photo), "x"
            x = {"src": code, "title": title[:90], "note": "", "area": area, "price": price, "cur": cur or "$",
                 "status": stt, "kind": kind, "beds": beds or 0, "baths": baths or 0,
                 "size": size_string(kind, live_m2, plot_m2), "url": info["url"], "listed": listed, "dq": dq,
                 "hid": info.get("hid", 0), "photo": photo, "seen": NOW.isoformat().replace("+00:00", "Z"),
                 "was": None, "chg": None, "miss": 0}
            if d:
                set_gallery(x, d)
            old.append(x)
            by_key[key] = x
            added += 1
            if not new_agency:
                news.append(x)
        if trusted:
            missing = [x for x in old if x["src"] == code and listing_key(code, x["url"]) not in seen_keys]
            for x in missing:
                x["miss"] = x.get("miss", 0) + 1
            going = [x for x in missing if x["miss"] >= 2]
            if len(going) > max(3, 0.3 * prev):
                print(f"   {len(going)} listings missing twice - too many at once, keeping them for now")
            else:
                for x in going:
                    old.remove(x)
                    by_key.pop(listing_key(code, x["url"]), None)
                    removed += 1
        # photo galleries for older listings (a few per run, listings without any photo first)
        for x in sorted([x for x in old if x["src"] == code and wants_gallery(x)], key=lambda x: bool(x.get("photo"))):
            if detail_budget[0] <= 0 or per_source[0] <= 0:
                break
            try:
                d = enrich(x, False, per_source, ag)
            except Refused:
                break
            if d and d.get("photo") and not x.get("photo") and not BAD_IMG.search(d["photo"]):
                x["photo"] = urljoin(x["url"], d["photo"])
            set_gallery(x, d)
        n_now = len([x for x in old if x["src"] == code])
        msg = (f"{len(live)} listings on {pages} page(s)" + (f", {len(sold)} marked sold" if sold else "")) if trusted else \
              (f"only {len(live)} listings found (had {prev}); kept previous listings to be safe" if live else
               "no listings recognised on the website; kept previous listings")
        if also:
            msg += f" (+{also} also listed by {BY_CODE[ag.same_as].name}, shown there)"
        status[code] = dict(st, ok=trusted, found=n_now, added=added, removed=removed, changed=changed, msg=msg,
                            last_ok=st["checked"] if trusted else status.get(code, {}).get("last_ok"))
        added_total += added
        removed_total += removed
        print(f"{code} {ag.name}: {msg}; +{added} new, -{removed} removed, {changed} updated")

    for ag in AGENCIES:
        if only and ag.code not in only:
            continue
        try:
            handle(ag)
        except Exception as e:  # a bug for one agency must not stop the others
            import traceback; traceback.print_exc()
            status[ag.code] = dict(status.get(ag.code, {}), name=ag.name, site=ag.site, ok=False,
                                   checked=NOW.isoformat().replace("+00:00", "Z"),
                                   msg=f"updater error ({type(e).__name__}); kept previous listings")
    fetcher.close()

    clean_galleries(old)
    write_news(news, cuts, fx)
    order = [a.code for a in AGENCIES]
    db["listings"] = sorted(old, key=lambda x: (order.index(x["src"]) if x["src"] in order else 99,
                                                  x.get("price") or 10**12, x["url"]))
    db["sources"] = status
    db["updated"] = NOW.isoformat().replace("+00:00", "Z")
    db["runs"] = db.get("runs", 0) + 1
    print(f"Total {len(db['listings'])} listings (+{added_total} / -{removed_total}).")
    if not dry:
        tmp = out_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(db, f, ensure_ascii=False, indent=0, separators=(",", ":"))
            f.write("\n")
        os.replace(tmp, out_path)
        if site_html and os.path.exists(site_html):
            refresh_site(site_html, db)
    return db

