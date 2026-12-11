#!/usr/bin/env python3
"""
Bonaire listings updater.

Reads the "for sale" pages of the Bonaire estate agencies, merges what it finds
into listings.json and records per-agency status. Runs every 6 hours on GitHub
Actions (see .github/workflows/update.yml). Standard library only.

Safety rules, so a broken or blocked website never wipes good data:
  * an agency whose pages fail, or that suddenly shows far fewer listings than
    before, keeps its previous listings untouched;
  * a listing disappears only after it is missing in two successful runs in a
    row, or when its card says "sold";
  * hand-checked details (title, area, listing date) are never overwritten;
    price, status and photo are kept up to date.

Usage:  python update.py [--only SB,RM] [--dry] [--fixtures DIR] [--verbose]
"""
import argparse, gzip, html, json, os, re, sys, time, unicodedata, zlib
from datetime import datetime, timezone, timedelta
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from urllib.error import HTTPError

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "listings.json")
UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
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
DELAY = 1.2                      # seconds between requests to one website

# --------------------------------------------------------------------------- sources
SOURCES = {
    "SB": dict(name="Sunbelt Realty",
               pages=lambda n: f"https://www.sunbeltbonaire.com/en/for-sale?page={n}",
               link=r"^https?://(?:www\.)?sunbeltbonaire\.com/en/for-sale/([a-z0-9]+(?:-[a-z0-9]+){2,})/?$",
               url=lambda m: f"https://www.sunbeltbonaire.com/en/for-sale/{m.group(1)}",
               max_pages=10),
    "RM": dict(name="7th Heaven Properties",
               pages=lambda n: "https://www.7thheavenproperties.com/real-estate/bonaire/" + (f"page/{n}/" if n > 1 else ""),
               link=r"^https?://(?:www\.)?7thheavenproperties\.com/real-estate/bonaire/([a-z0-9-]*-\d{6,}(?:-\d+)?)/?$",
               url=lambda m: f"https://www.7thheavenproperties.com/real-estate/bonaire/{m.group(1)}/",
               max_pages=15),
    "HT": dict(name="Harbourtown Real Estate",
               pages=lambda n: "https://harbourtownbonaire.com/te-koop" + (f"?wplpage={n}" if n > 1 else ""),
               link=r"^https?://(?:www\.)?harbourtownbonaire\.com/(?:[a-z]{2}/)?properties/(\d+)-([a-z0-9-]+)/?$",
               url=lambda m: f"https://harbourtownbonaire.com/nl/properties/{m.group(1)}-{m.group(2)}/",
               key=lambda m: m.group(1), hid=lambda m: int(m.group(1)),
               max_pages=8),
    "BR": dict(name="Bonaire Real Estate Group",
               pages=lambda n: "https://bonairerealestategroup.com/listings-for-sale/" + (f"page/{n}/" if n > 1 else ""),
               link=r"^https?://(?:www\.)?bonairerealestategroup\.com/property/([a-z0-9-]+)/?$",
               url=lambda m: f"https://bonairerealestategroup.com/property/{m.group(1)}/",
               max_pages=8),
    "QV": dict(name="Qvillas",
               pages=lambda n: "https://www.qvillas.com/en/for-sale" + (f"?page={n}" if n > 1 else ""),
               link=r"^https?://(?:www\.)?qvillas\.com/en/for-sale/([a-z0-9]+(?:-[a-z0-9]+)*)/?$",
               url=lambda m: f"https://www.qvillas.com/en/for-sale/{m.group(1)}",
               max_pages=8),
    "LX": dict(name="Lux Realty Bonaire (on Second Home)",
               pages=lambda n: "https://www.secondhome.nl/en/makelaar/lux-realty-bonaire" + (f"?page={n}" if n > 1 else ""),
               link=r"^https?://(?:www\.)?secondhome\.nl/en/property/bonaire/([a-z0-9-]+)/([a-z-]+)-(\d+)/?$",
               url=lambda m: f"https://www.secondhome.nl/en/property/bonaire/{m.group(1)}/{m.group(2)}-{m.group(3)}/",
               key=lambda m: m.group(3), max_pages=4),
    # single listings that are only re-checked (removed when the page is gone)
    "PV": dict(name="Private seller (on Second Home)", check_only=True),
    "SW": dict(name="Sunwise Bonaire", check_only=True),
}

def listing_key(src, url):
    cfg = SOURCES.get(src, {})
    if "link" in cfg:
        m = re.match(cfg["link"], url.split("#")[0].split("?")[0], re.I)
        if m:
            return src + ":" + (cfg["key"](m) if "key" in cfg else m.group(1)).lower()
    return src + ":" + url.lower().rstrip("/")

# --------------------------------------------------------------------------- tiny DOM
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "param", "source", "track", "wbr"}
SKIP_TEXT = {"script", "style", "template", "svg", "noscript"}

class Node:
    __slots__ = ("tag", "attrs", "kids", "parent")
    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.kids, self.parent = tag, attrs, [], parent
    def a(self, k):
        return self.attrs.get(k) or ""

class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None)
        self.cur = self.root
    def handle_starttag(self, tag, attrs):
        n = Node(tag, {k: (v or "") for k, v in attrs}, self.cur)
        self.cur.kids.append(n)
        if tag not in VOID:
            self.cur = n
    def handle_startendtag(self, tag, attrs):
        self.cur.kids.append(Node(tag, {k: (v or "") for k, v in attrs}, self.cur))
    def handle_endtag(self, tag):
        n = self.cur
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:
            self.cur = n.parent
    def handle_data(self, data):
        self.cur.kids.append(data)

def parse_html(text):
    b = _Builder()
    try:
        b.feed(text)
        b.close()
    except Exception:
        pass
    return b.root

def elems(n):
    stack = [n]
    while stack:
        x = stack.pop()
        if isinstance(x, Node):
            yield x
            stack.extend(reversed(x.kids))

def strings(n, skip=None):
    """Text fragments under n (no script/style), in document order."""
    out, stack = [], [n]
    while stack:
        x = stack.pop()
        if isinstance(x, str):
            out.append(x)
        elif x.tag not in SKIP_TEXT and not (skip and skip(x)):
            stack.extend(reversed(x.kids))
    return out

def text(n, skip=None):
    return re.sub(r"\s+", " ", " ".join(strings(n, skip))).strip()

def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower()).strip()

# --------------------------------------------------------------------------- fetching
_last_hit = {}
FIXTURES = None

def fetch(url, tries=3):
    if FIXTURES is not None:
        name = FIXTURES.get(url)
        if not name:
            raise HTTPError(url, 404, "not in fixtures", None, None)
        with open(name, encoding="utf-8") as f:
            return f.read()
    host = urlsplit(url).netloc
    wait = DELAY - (time.time() - _last_hit.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    err = None
    for i in range(tries):
        try:
            req = Request(url, headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9,nl;q=0.7",
                "Accept-Encoding": "gzip, deflate"})
            with urlopen(req, timeout=60) as r:
                raw = r.read()
                enc = (r.headers.get("Content-Encoding") or "").lower()
                if enc == "gzip":
                    raw = gzip.decompress(raw)
                elif enc == "deflate":
                    raw = zlib.decompress(raw, -zlib.MAX_WBITS)
                cs = r.headers.get_content_charset() or "utf-8"
                _last_hit[host] = time.time()
                return raw.decode(cs, "replace")
        except HTTPError as e:
            _last_hit[host] = time.time()
            if e.code in (404, 410):
                raise
            err = e
        except Exception as e:  # network trouble: retry
            err = e
        time.sleep(3 * (i + 1))
    raise err

# --------------------------------------------------------------------------- field parsers
NUMPAT = r"\d{1,3}(?:[.,   ]\d{3})+(?:[.,]\d{1,2})?|\d{4,9}(?:[.,]\d{1,2})?"
CURPAT = r"US\s?\$|USD|\$|€|EUR\b|EURO\b"
PRICE_BEFORE = re.compile(rf"({CURPAT})\s?({NUMPAT})", re.I)
PRICE_AFTER = re.compile(rf"({NUMPAT})\s?({CURPAT})", re.I)
PRICE_MILLION = re.compile(rf"({CURPAT})\s?(\d+(?:[.,]\d+)?)\s?(m|mln|million|miljoen)\b", re.I)
NOT_A_PRICE = re.compile(r"^\s*(?:/|per|p\.?\s?m\b|p/m|a month|month|maand|mnd|night|nacht|week|/m|m²|m2|sq)", re.I)
ON_REQUEST = re.compile(r"price on request|prijs op aanvraag|on request|op aanvraag|\bp\.?o\.?a\b|call for price|price upon request|prijs n\.?o\.?t\.?k", re.I)

def _num(s):
    s = re.sub(r"[.,]\d{1,2}$", "", s.strip())
    s = re.sub(r"\D", "", s)
    return int(s) if s else None

def _cur(c):
    return "€" if re.match(r"€|eur", c, re.I) else "$"

def find_price(t):
    """First plausible sale price in text -> (amount, currency) or None."""
    found = []
    for m in PRICE_MILLION.finditer(t):
        v = float(m.group(2).replace(",", ".")) * 1e6
        found.append((m.start(), int(v), _cur(m.group(1)), m.end()))
    for m in PRICE_BEFORE.finditer(t):
        found.append((m.start(), _num(m.group(2)), _cur(m.group(1)), m.end()))
    for m in PRICE_AFTER.finditer(t):
        found.append((m.start(), _num(m.group(1)), _cur(m.group(2)), m.end()))
    for pos, v, c, end in sorted(found):
        if v and 15000 <= v <= 60_000_000 and not NOT_A_PRICE.match(t[end:end + 12]):
            return v, c
    return None

RE_BEDS = [re.compile(r"(\d{1,2})\s*(?:\+\s*\d\s*)?(?:bed(?:room)?s?|slaapkamers?|slpk\.?|bd)\b", re.I),
           re.compile(r"(?:bed(?:room)?s?|slaapkamers?)\s*[:\-]?\s*(\d{1,2})\b", re.I)]
RE_BATHS = [re.compile(r"(\d{1,2})(?:[.,]5)?\s*(?:bath(?:room)?s?|badkamers?|ba)\b", re.I),
            re.compile(r"(?:bath(?:room)?s?|badkamers?)\s*[:\-]?\s*(\d{1,2})\b", re.I)]

def find_count(t, pats):
    for p in pats:
        m = p.search(t)
        if m and 0 < int(m.group(1)) <= 30:
            return int(m.group(1))
    return None

def icon_count(card, words):
    """Numbers shown next to a bed/bath icon (class names like 'fa-bed')."""
    for e in elems(card):
        blob = " ".join(e.a(k) for k in ("class", "title", "aria-label", "data-original-title", "alt", "src", "data-icon"))
        toks = re.split(r"[^a-z]+", blob.lower())
        if not any(any(t.startswith(w) for w in words) for t in toks if t):
            continue
        for scope in (e, e.parent):
            if scope is None:
                continue
            t = text(scope)
            if len(t) <= 40:
                m = re.search(r"\b(\d{1,2})\b", t)
                if m and 0 < int(m.group(1)) <= 30:
                    return int(m.group(1))
    return None

RE_SIZE = re.compile(r"(\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,]\d+)?\s*(?:m²|m2\b|m\^2|sqm\b|sq\.?\s?m\b|square met)", re.I)
PLOT_WORDS = re.compile(r"plot|perceel|kavel|\blot\b|land|grond|terrain|\berf\b|lot size", re.I)
LIVE_WORDS = re.compile(r"living|woon|built|bebouw|floor|interior|house|gebruik|bvo|building|liveable|habitable", re.I)

def find_sizes(t):
    live = plot = None
    unlabeled = []
    for m in RE_SIZE.finditer(t):
        v = _num(m.group(1))
        if not v:
            continue
        before = re.split(r"m²|m2|\d", t[max(0, m.start() - 30):m.start()])[-1]
        after = re.split(r"\d|\|", t[m.end():m.end() + 16])[0]
        label = None
        for ctx in (before, after):
            if LIVE_WORDS.search(ctx):
                label = "live"
            elif PLOT_WORDS.search(ctx):
                label = "plot"
            if label:
                break
        if label == "plot":
            plot = plot or v
        elif label == "live":
            live = live or v
        else:
            unlabeled.append(v)
    for v in unlabeled:
        if live is None and v <= 3000:
            live = v
        elif plot is None and v != live:
            plot = v
    if live and plot and live > plot:   # labels were swapped
        live, plot = plot, live
    return live, plot

def size_string(kind, live, plot):
    f = lambda v: f"{v:,} m²"
    if kind == "l":
        v = plot or live
        return f(v) if v else ""
    if live and plot:
        return f"{f(live)} · plot {f(plot)}"
    if live:
        return f(live)
    if plot:
        return "plot " + f(plot)
    return ""

KIND_WORDS = [
    ("c", r"apartment complex|appartementencomplex|commercial|business premises|bedrijfspand|bedrijfs|hotel|resort complex|"
          r"boutique resort|guesthouse|guest house|office|kantoor|retail|winkel|restaurant|warehouse|multi[- ]unit|investment property"),
    ("a", r"apartment|appartement|condo|condominium|studio|penthouse|\bflat\b|\bapt\b|\bunit\b|suite"),
    ("h", r"villa|house|\bhome\b|woning|\bhuis\b|bungalow|cottage|townhouse|cunucu|kunuku house|landhuis|chalet|duplex"),
    ("l", r"\bland\b|\blot\b|\bplot\b|kavel|perceel|bouwgrond|building site|\bgrond\b|terrain|acres?\b"),
]

def find_kind(*texts):
    for t in texts:
        t = norm(t).replace("-", " ")
        best = None
        for k, pat in KIND_WORDS:
            m = re.search(pat, t)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), k)
        if best:
            return best[1]
    return None

AREA_RULES = [
    (r"sorobon|lac bay|lac cai|\blac\b", "lac"), (r"rincon", "rin"),
    (r"seru grandi|nature villas", "sg"), (r"seru blenchi", "sbl"),
    (r"bona bista|pure ?36|finca verde", "bb"), (r"kunuku|luga aleha|bolivia", "kun"),
    (r"lagoen|lagun", "lag"), (r"montana", "mon"), (r"caribbean club", "cc"),
    (r"sabadeco|crown terrace|crown west|crown park|crown shores?|reef villas|\breef \d", "sab"),
    (r"santa barbara", "sb"),
    (r"harbour village|playa lechi|lechi|hausmann", "lec"),
    (r"noord salina|nord salina", "nsal"), (r"salina di vlijt|\bvlijt", "vlijt"),
    (r"punt vierkant", "pv"), (r"sabal palm|la palma|suikerpalm", "sp"),
    (r"belnem|bachelor'?s beach", "bel"), (r"vista royal", "vr"), (r"tera kora", "tk"),
    (r"nawati", "naw"), (r"nikiboko", "nik"), (r"amboina", "amb"), (r"antriol", "ant"),
    (r"\bhato\b", "hato"), (r"boulevard|bulevar|j\.? ?a\.? abraham", "kras"),
    (r"kralendijk", "kra"),
]
GENERIC = set("""villa villas house home homes apartment apartments condo lot land plot building beautiful new modern
oceanfront ocean view views luxury spacious the a an for sale bonaire studio penthouse unit apt residence
residences resort for-sale with and of in at on de het een te koop large small family beach bay sea park garden
gardens hill hills court village boutique club point royal grand sunset paradise palm tropical caribbean front
waterfront breeze lagoon cottage complex project lots plots private""".split())

def street_key(title):
    w = [x for x in re.findall(r"[a-z']+", norm(title))]
    w = [x for x in w if x not in ("kaya",)][:2] if w and w[0] == "kaya" else w[:2]
    w = [x for x in w if x not in GENERIC]
    if not w or (len(w) == 1 and len(w[0]) < 6):
        return None
    return " ".join(w)

def find_area(learned, primary, *secondary):
    """Area code from the title/slug first (place names, then streets known from earlier listings), then other text."""
    t = norm(primary).replace("-", " ")
    for pat, code in AREA_RULES:
        if re.search(pat, t):
            return code
    for k, code in learned.items():
        if re.search(r"\b" + re.escape(k) + r"\b", t):
            return code
    for t in secondary:
        t = norm(t).replace("-", " ")
        for pat, code in AREA_RULES:
            if re.search(pat, t):
                return code
    return None

STATUS_OFFER = re.compile(r"under (offer|contract|option)|onder (bod|optie|voorbehoud)|verkocht o\.?\s?v|sold (stc|s\.t\.c|subject)|"
                          r"reserved|gereserveerd|sale pending|^pending$|in option|^optie|^option$|offer accepted|accepted offer|in negotiation", re.I)
STATUS_SOON = re.compile(r"coming soon|binnenkort|available soon|pre-?sale", re.I)
STATUS_SOLD = re.compile(r"^(sold|verkocht|sold out)\W*$", re.I)
STATUS_RENT = re.compile(r"^(for rent|te huur|rented|verhuurd|for lease)\W*$", re.I)

def find_status(card):
    """'a' available, 'p' under offer, 's' coming soon, 'x' sold / rental (drop). Plus whether a label was seen."""
    labels = [s.strip() for s in strings(card) if 0 < len(s.strip()) <= 40]
    labels += [e.a("alt") for e in elems(card) if e.tag == "img" and 0 < len(e.a("alt")) <= 40]
    st = "a"
    for s in labels:
        if STATUS_OFFER.search(s):
            return "p", True
        if STATUS_SOLD.match(s) or STATUS_RENT.match(s):
            st = "x"
        elif STATUS_SOON.search(s) and st == "a":
            st = "s"
    return st, st != "a"

BAD_IMG = re.compile(r"(?:^|[/_-])(?:avatar|agent|contact|profile)[-_./]|\.svg(\?|$)|^data:|placeholder|blank\.|spacer|/logo|logo[-_.]|icon|loader|lazy[-_]?(?:load|img)|gravatar|flag", re.I)

def best_from_srcset(ss):
    best = None
    for part in ss.split(","):
        bits = part.strip().split()
        if not bits:
            continue
        w = 0
        if len(bits) > 1 and bits[1].endswith("w"):
            try:
                w = int(bits[1][:-1])
            except ValueError:
                w = 0
        score = abs(w - 700) if w else 5000
        if best is None or score < best[0]:
            best = (score, bits[0])
    return best[1] if best else None

def find_photo(card, base):
    for e in elems(card):
        cands = []
        if e.tag in ("img", "source"):
            for k in ("data-srcset", "srcset", "data-lazy-srcset"):
                if e.a(k):
                    cands.append(best_from_srcset(e.a(k)))
            for k in ("data-src", "data-lazy-src", "data-original", "data-lazy", "data-bg", "src"):
                if e.a(k):
                    cands.append(e.a(k))
        st = e.a("style") + " " + e.a("data-bg") + " " + e.a("data-background") + " " + e.a("data-background-image")
        m = re.search(r"url\(['\"]?([^'\")]+)", st)
        if m:
            cands.append(m.group(1))
        elif re.match(r"https?://\S+\.(jpe?g|png|webp)", e.a("data-bg") or e.a("data-background")):
            cands.append(e.a("data-bg") or e.a("data-background"))
        for c in cands:
            if c and not BAD_IMG.search(c):
                u = urljoin(base, html.unescape(c.strip()))
                if u.startswith("http"):
                    return u.replace("http://", "https://", 1)
    return None

NAV_WORDS = re.compile(r"^(read more|more info|meer info|view|view details|details|bekijk|bekijken|lees meer|see more|"
                       r"more|meer|new|nieuw|featured|for sale|te koop|sold|under offer|coming soon|\d+ photos?)$", re.I)

NOT_LISTING = re.compile(r"^(silent(-listings)?|listings?|search|map|compare|favou?rites|all|page)$", re.I)

def good_title(s):
    s = re.sub(r"\s+", " ", s or "").strip(" -–|·")
    if not (3 <= len(s) <= 140):
        return None
    if re.fullmatch(r"[A-Za-zÀ-ÿ' .-]{2,40},\s*(bonaire|caribbean netherlands)", s, re.I):
        return None          # just a place name, not the listing's title
    if NAV_WORDS.match(s) or find_price(s) or ON_REQUEST.search(s) or re.fullmatch(r"[\d\s.,$€m²]+", s):
        return None
    return s

def slug_title(slug):
    s = re.sub(r"-?\d{6,}(-\d+)?$", "", slug)
    s = re.sub(r"-(for-sale|te-koop)$", "", s)
    s = s.replace("-", " ").strip()
    return (s[:1].upper() + s[1:])[:80] or slug

def clean_title(t, src):
    t = re.split(r"\s+[|–—]\s+|\s+-\s+(?=[^-]*(?:realty|real estate|properties|qvillas|harbourtown|sunbelt|second home|makelaar))", t)[0]
    return t.strip()

# --------------------------------------------------------------------------- list pages
def scrape_source(code, verbose=False):
    cfg = SOURCES[code]
    rx = re.compile(cfg["link"], re.I)
    found, order = {}, 0
    labels_seen = False
    pages = 0
    for n in range(1, cfg["max_pages"] + 1):
        url = cfg["pages"](n)
        try:
            page = fetch(url)
        except HTTPError as e:
            if n > 1 and e.code in (404, 410):
                break
            raise
        pages += 1
        root = parse_html(page)
        # all detail links on this page, grouped by listing
        anchors = []
        for e in elems(root):
            if e.tag != "a" or not e.a("href"):
                continue
            href = urljoin(url, html.unescape(e.a("href"))).split("#")[0].split("?")[0]
            m = rx.match(href)
            if m:
                anchors.append((e, m))
        owner = {}            # id(node) -> set of listing keys inside it
        for e, m in anchors:
            k = cfg["key"](m).lower() if "key" in cfg else m.group(1).lower()
            p = e
            while p is not None:
                owner.setdefault(id(p), set()).add(k)
                p = p.parent
        new_here = 0
        for e, m in anchors:
            k = cfg["key"](m).lower() if "key" in cfg else m.group(1).lower()
            if k in found and found[k].get("_page") != n:
                continue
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
                info = found[k] = {"_page": n, "order": order, "url": cfg["url"](m),
                                   "hid": cfg["hid"](m) if "hid" in cfg else 0,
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
            info["labels"] = " ".join(s.strip() for s in strings(card) if 0 < len(s.strip()) <= 30 and not re.search(r"\d", s))
            info["beds"] = find_count(t, RE_BEDS) or icon_count(card, ("bed", "slaap"))
            info["baths"] = find_count(t, RE_BATHS) or icon_count(card, ("bath", "badkamer", "shower"))
            info["live"], info["plot"] = find_sizes(t)
            info["photo"] = find_photo(card, url)
        if verbose:
            print(f"   page {n}: {len(anchors)} links, {new_here} new listings")
        if new_here == 0:
            break
    for v in found.values():
        v.pop("_page", None)
    return found, labels_seen, pages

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

# --------------------------------------------------------------------------- detail pages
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

def pick_gallery(cands, listing_url, first=None, limit=GALLERY_SIZE):
    """Up to `limit` distinct pictures, preferring a size that suits a phone screen (~700 px)."""
    dom = _reg_domain(listing_url)
    best, order, widest = {}, [], {}
    for u in ([first] if first else []) + cands:
        if not u or BAD_IMG.search(u) or not u.startswith("http"):
            continue
        d = _reg_domain(u)
        if d != dom and "optimole.com" not in d and d not in ("secondhome.nl",):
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

def detail_info(url):
    page = fetch(url)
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
    out["gallery"] = pick_gallery(cands, url, og, 24)
    return out

# --------------------------------------------------------------------------- dates from photo paths
def ulid_date(photo):
    m = re.search(r"/properties/([0-9a-hjkmnp-tv-z]{26})/", photo or "", re.I)
    if not m:
        return None
    ab = "0123456789abcdefghjkmnpqrstvwxyz"
    ms = 0
    for ch in m.group(1)[:10].lower():
        ms = ms * 32 + ab.index(ch)
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat()

def upload_date(photo):
    m = re.search(r"/(20\d\d)/(\d\d)/(\d\d)/", photo or "")
    return "-".join(m.groups()) if m else None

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

# --------------------------------------------------------------------------- diagnostics
def debug_pages(path):
    """Print where a detail page keeps its pictures (only when debug_urls.txt exists)."""
    from collections import Counter
    for url in [l.strip() for l in open(path) if l.strip().startswith("http")]:
        print("=== DEBUG", url)
        try:
            page = fetch(url)
        except Exception as e:
            print("   fetch failed:", e)
            continue
        raw = re.findall(r"https?:(?:\\?/){2}[^\"'\s)<>]+?\.(?:jpe?g|png|webp|avif)", page, re.I)
        raw = [u.replace("\\/", "/") for u in raw]
        print("   image hosts:", Counter(urlsplit(u).netloc for u in raw).most_common(8))
        seen = []
        for u in raw:
            if u not in seen:
                seen.append(u)
        for u in seen[:25]:
            i = page.find(u.split("/")[-1])
            ctx = re.sub(r"\s+", " ", page[max(0, i - 160):i])[-160:]
            print("   ", u[:150], "| before:", ctx)
        root = parse_html(page)
        classes = Counter()
        for e in elems(root):
            if e.tag in ("img", "a", "div", "li") and re.search(r"gallery|slide|carousel|swiper|lightbox|fancybox|photo|image", e.a("class"), re.I):
                classes[(e.tag, e.a("class")[:60])] += 1
        print("   gallery-like elements:", classes.most_common(12))
        for e in elems(root):
            if re.search(r"wpl_prp_gallery|top-gallery-section|property__slider|property__imagery", e.a("class")):
                chain, n = [], e
                while n is not None and n.tag != "#root":
                    chain.append(f"{n.tag}.{n.a('class')[:40]}#{n.a('id')[:20]}")
                    n = n.parent
                print("   ancestors of", e.a("class")[:40], ":", " < ".join(chain[:12]))
                break
        if "bonairerealestategroup" in url:
            cands = page_images(root, url, lambda n: False)
            print("   raw candidates:", [(c[-60:], img_width(c)) for c in cands if "uploads" in c][:30])
        try:
            print("   gallery found:", [g[-70:] for g in detail_info(url)["gallery"]])
        except Exception as e:
            print("   detail_info failed:", e)
        for k in ("data-images", "data-gallery", "data-photos"):
            for e in elems(root):
                if e.a(k):
                    print("   ", k, e.a(k)[:300])
                    break

# --------------------------------------------------------------------------- notification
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
                SOURCES.get(x["src"], {}).get("name", x["src"])]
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
def run(only=None, dry=False, verbose=False):
    with open(OUT, encoding="utf-8") as f:
        db = json.load(f)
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
        xml = fetch(ECB_URL)
        m = re.search(r"currency=['\"]USD['\"]\s+rate=['\"]([\d.]+)", xml)
        d_ = re.search(r"time=['\"](\d{4}-\d\d-\d\d)", xml)
        if m:
            fx = {"usd_per_eur": float(m.group(1)), "date": d_.group(1) if d_ else TODAY, "source": "ECB"}
            print(f"Exchange rate: 1 EUR = {fx['usd_per_eur']} USD ({fx['date']})")
    except Exception as e:
        print("Exchange rate not updated:", e)
    db["fx"] = fx

    def enrich(x, need_all, per_source=None):
        if detail_budget[0] <= 0 or (per_source is not None and per_source[0] <= 0):
            return None
        detail_budget[0] -= 1
        if per_source is not None:
            per_source[0] -= 1
        try:
            return detail_info(x["url"])
        except Exception as e:
            if verbose:
                print("   detail failed:", x["url"], e)
            return None

    def set_gallery(x, d):
        if d is None:
            return
        x["gal"] = TODAY
        g = pick_gallery(d.get("gallery") or [], x["url"], x.get("photo") or None, 24)
        if g:
            x["photos"] = g
            if not x.get("photo"):
                x["photo"] = g[0]

    def wants_gallery(x):
        if len(x.get("photos") or []) >= 2:
            return False
        g = x.get("gal")
        return not g or (NOW.date() - datetime.fromisoformat(g).date()).days >= GALLERY_RETRY_DAYS

    def handle(code, cfg):
        nonlocal removed_total, added_total
        mine = [x for x in old if x["src"] == code]
        st = {"name": cfg["name"], "checked": NOW.isoformat().replace("+00:00", "Z")}
        if cfg.get("check_only"):
            gone = 0
            for x in mine:
                try:
                    if x.get("photo") and not wants_gallery(x):
                        fetch(x["url"])
                    else:
                        d = detail_info(x["url"])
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
            print(f"{code} {cfg['name']}: re-checked {len(mine)} page(s), {gone} gone")
            return
        try:
            found, labels_seen, pages = scrape_source(code, verbose)
        except Exception as e:
            code_ = getattr(e, "code", None)
            msg = ("the website refuses automatic reading (HTTP 403); kept the listings from the last successful check"
                   if code_ == 403 else f"could not read the website ({type(e).__name__}: {str(e)[:120]}); kept previous listings")
            status[code] = dict(status.get(code, {}), **st, ok=False, msg=msg)
            print(f"{code} {cfg['name']}: FAILED - {msg}")
            return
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
            d = enrich({"url": info["url"]}, True, per_source)   # also gives the photo gallery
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
            listed, dq = TODAY, ("b" if first_run else "f")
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
            if not first_run:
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
            d = enrich(x, False, per_source)
            if d and d.get("photo") and not x.get("photo") and not BAD_IMG.search(d["photo"]):
                x["photo"] = urljoin(x["url"], d["photo"])
            set_gallery(x, d)
        n_now = len([x for x in old if x["src"] == code])
        msg = (f"{len(live)} listings on {pages} page(s)" + (f", {len(sold)} marked sold" if sold else "")) if trusted else \
              (f"only {len(live)} listings found (had {prev}); kept previous listings to be safe" if live else
               "no listings recognised on the website; kept previous listings")
        status[code] = dict(st, ok=trusted, found=n_now, added=added, removed=removed, changed=changed, msg=msg,
                            last_ok=st["checked"] if trusted else status.get(code, {}).get("last_ok"))
        added_total += added
        removed_total += removed
        print(f"{code} {cfg['name']}: {msg}; +{added} new, -{removed} removed, {changed} updated")

    for code, cfg in SOURCES.items():
        if only and code not in only:
            continue
        try:
            handle(code, cfg)
        except Exception as e:  # a bug for one agency must not stop the others
            import traceback; traceback.print_exc()
            status[code] = dict(status.get(code, {}), name=cfg["name"], ok=False, checked=NOW.isoformat().replace("+00:00", "Z"),
                                msg=f"updater error ({type(e).__name__}); kept previous listings")

    clean_galleries(old)
    write_news(news, cuts, fx)
    db["listings"] = sorted(old, key=lambda x: (list(SOURCES).index(x["src"]) if x["src"] in SOURCES else 99,
                                                  x.get("price") or 10**12, x["url"]))
    db["sources"] = status
    db["updated"] = NOW.isoformat().replace("+00:00", "Z")
    db["runs"] = db.get("runs", 0) + 1
    print(f"Total {len(db['listings'])} listings (+{added_total} / -{removed_total}).")
    if not dry:
        tmp = OUT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(db, f, ensure_ascii=False, indent=0, separators=(",", ":"))
            f.write("\n")
        os.replace(tmp, OUT)
    return db

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="comma-separated agency codes, e.g. SB,RM")
    ap.add_argument("--dry", action="store_true", help="don't write listings.json")
    ap.add_argument("--fixtures", help="folder with index.json mapping URLs to saved pages (testing)")
    ap.add_argument("--out", help="listings.json path")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    if os.path.exists(os.path.join(HERE, "debug_urls.txt")):
        debug_pages(os.path.join(HERE, "debug_urls.txt"))
    if a.out:
        OUT = a.out
    if a.fixtures:
        with open(os.path.join(a.fixtures, "index.json")) as f:
            FIXTURES = {u: os.path.join(a.fixtures, p) for u, p in json.load(f).items()}
        DELAY = 0
    run(set(a.only.split(",")) if a.only else None, a.dry, a.verbose)
