"""Turn listing text into structured fields: price, rooms, sizes, kind, area, status, photo, title."""
from __future__ import annotations
import html, re
from datetime import datetime, timezone
from urllib.parse import urljoin
from .dom import Node, elems, strings, text, norm

NUMPAT = r"\d{1,3}(?:[.,   ]\d{3})+(?:[.,]\d{1,2})?|\d{4,9}(?:[.,]\d{1,2})?"
CURPAT = r"US\s?\$|USD|\$|€|EUR\b|EURO\b"
PRICE_BEFORE = re.compile(rf"({CURPAT})\s?({NUMPAT})", re.I)
PRICE_AFTER = re.compile(rf"({NUMPAT})\s?({CURPAT})", re.I)
PRICE_MILLION = re.compile(rf"({CURPAT})\s?(\d+(?:[.,]\d+)?)\s?(m|mln|million|miljoen)\b", re.I)
NOT_A_PRICE = re.compile(r"^\s*(?:/|per|p\.?\s?m\b|p/m|a month|month|maand|mnd|night|nacht|week|/m|m²|m2|sq)", re.I)
ON_REQUEST = re.compile(r"price on request|prijs op aanvraag|on request|op aanvraag|\bp\.?o\.?a\b|call for price|price upon request|prijs n\.?o\.?t\.?k", re.I)

def _num(s):
    s = s.strip()
    if re.search(r"\s", s) and re.search(r"[.,]\d{3}", s):   # "15 279,000": a photo count before the price
        s = s.split()[-1]
    s = re.sub(r"[.,]\d{1,2}$", "", s)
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

STATUS_OFFER = re.compile(r"under (offer|contract|option)|onder (bod|bieding|optie|voorbehoud)|in behandeling|sale pending|verkocht o\.?\s?v|sold (stc|s\.t\.c|subject)|"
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
