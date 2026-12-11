"""Getting pages: plain HTTP for normal sites, a headless browser (Playwright) for sites that build their
listings with JavaScript.

House rules, so the updater stays a polite visitor:
  * a random pause of a few seconds between requests to the same website;
  * robots.txt is honoured;
  * when a website refuses (HTTP 401/403/429 or a bot-check page), the updater stops asking that website
    for the rest of the run and reports it. It never switches tools or disguises itself to get around
    a refusal.
"""
from __future__ import annotations
import gzip, random, re, time, zlib
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from urllib import robotparser

UA = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36")
HEADERS = {"User-Agent": UA,
           "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "Accept-Language": "en-US,en;q=0.9,nl;q=0.7",
           "Accept-Encoding": "gzip, deflate"}
PAUSE = (1.5, 4.0)          # seconds between requests to one website
TIMEOUT = 60


class Refused(Exception):
    """The website said no (401/403/429, a bot check, or robots.txt). Don't retry this run."""
    def __init__(self, url, why):
        super().__init__(f"{why} ({url})")
        self.url, self.why = url, why


class Fetcher:
    def __init__(self, fixtures=None, pause=PAUSE, verbose=False):
        self.fixtures = fixtures            # {url: path} for offline tests
        self.pause = pause if fixtures is None else (0, 0)
        self.verbose = verbose
        self._last = {}
        self._robots = {}
        self._refused = {}
        self._pw = self._browser = self._context = None
        self.last_requests, self.last_buttons = [], []

    # ------------------------------------------------------------------ helpers
    def _wait(self, host):
        lo, hi = self.pause
        due = self._last.get(host, 0) + random.uniform(lo, hi)
        if time.time() < due:
            time.sleep(due - time.time())
        self._last[host] = time.time()

    def allowed(self, url):
        if self.fixtures is not None:
            return True
        parts = urlsplit(url)
        base = f"{parts.scheme}://{parts.netloc}"
        rp = self._robots.get(base)
        if rp is None:
            rp = robotparser.RobotFileParser()
            try:
                with urlopen(Request(base + "/robots.txt", headers=HEADERS), timeout=20) as r:
                    rp.parse(r.read().decode("utf-8", "replace").splitlines())
            except HTTPError as e:
                rp.parse([] if e.code in (404, 410) else ["User-agent: *", "Disallow:"])
            except Exception:
                rp.parse([])
            self._robots[base] = rp
        return rp.can_fetch(UA, url) and rp.can_fetch("*", url)

    def _check_refused(self, host, url):
        if host in self._refused:
            raise Refused(url, self._refused[host])

    def _refuse(self, host, url, why):
        self._refused[host] = why
        raise Refused(url, why)

    # ------------------------------------------------------------------ plain HTTP
    def get(self, url, tries=3):
        if self.fixtures is not None:
            name = self.fixtures.get(url)
            if not name:
                raise HTTPError(url, 404, "not in fixtures", None, None)
            with open(name, encoding="utf-8") as f:
                return f.read()
        host = urlsplit(url).netloc
        self._check_refused(host, url)
        if not self.allowed(url):
            self._refuse(host, url, "robots.txt asks robots not to read this page")
        err = None
        for i in range(tries):
            self._wait(host)
            try:
                with urlopen(Request(url, headers=HEADERS), timeout=TIMEOUT) as r:
                    raw = r.read()
                    enc = (r.headers.get("Content-Encoding") or "").lower()
                    if enc == "gzip":
                        raw = gzip.decompress(raw)
                    elif enc == "deflate":
                        raw = zlib.decompress(raw, -zlib.MAX_WBITS)
                    page = raw.decode(r.headers.get_content_charset() or "utf-8", "replace")
                    if _bot_check(page):
                        self._refuse(host, url, "the website showed a bot check")
                    return page
            except HTTPError as e:
                if e.code in (404, 410):
                    raise
                if e.code in (401, 403, 429):
                    self._refuse(host, url, f"the website refuses automatic reading (HTTP {e.code})")
                err = e
            except (URLError, TimeoutError, OSError) as e:
                err = e
            time.sleep(3 * (i + 1))
        raise err

    # ------------------------------------------------------------------ headless browser
    def _open(self, url, wait_for=None, scroll=True):
        """Open url in a new browser tab; returns (tab, html). The caller closes the tab."""
        host = urlsplit(url).netloc
        self._check_refused(host, url)
        if not self.allowed(url):
            self._refuse(host, url, "robots.txt asks robots not to read this page")
        if self._browser is None:
            from playwright.sync_api import sync_playwright      # installed by the workflow
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True)
            self._context = self._browser.new_context(viewport={"width": 1366, "height": 900}, locale="en-US")
        self._wait(host)
        page = self._context.new_page()
        self.last_requests = []
        page.on("request", lambda r: self.last_requests.append(r.url) if r.resource_type in ("xhr", "fetch") else None)
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT * 1000)
            status = resp.status if resp else 0
            if status in (401, 403, 429):
                self._refuse(host, url, f"the website refuses automatic reading (HTTP {status})")
            if status in (404, 410):
                raise HTTPError(url, status, "not found", None, None)
            try:
                if wait_for:
                    page.wait_for_selector(wait_for, timeout=25000)
                else:
                    page.wait_for_load_state("networkidle", timeout=25000)
            except Exception:
                pass                                   # use whatever has rendered so far
            if scroll:                                 # lazy-loaded cards and photos
                for _ in range(6):
                    page.mouse.wheel(0, 2500)
                    page.wait_for_timeout(600)
            html = page.content()
            if _bot_check(html):
                self._refuse(host, url, "the website showed a bot check")
            self.last_buttons = page.eval_on_selector_all(
                "button, [role=button], a.more, .load-more, .pagination a, nav[aria-label*=agin] a",
                "els => els.map(e => (e.tagName + '.' + (e.className || '') + ' [' + (e.innerText || '').trim().slice(0, 40) + ']'))")
            return page, html
        except BaseException:
            page.close()
            raise

    def render(self, url, wait_for=None, scroll=True):
        """Load a page in headless Chromium and return the HTML after its JavaScript has run."""
        if self.fixtures is not None:
            return self.get(url)
        page, html = self._open(url, wait_for, scroll)
        page.close()
        return html

    def render_pages(self, url, next_page, max_pages, wait_for=None):
        """For sites whose page numbers are buttons (no page URLs): load the first page in the headless
        browser, then click "page 2", "page 3", … like a visitor would. Yields the HTML of each page."""
        if self.fixtures is not None:
            yield self.get(url)
            return
        host = urlsplit(url).netloc
        page, html = self._open(url, wait_for)
        try:
            yield html
            links = "() => [...document.querySelectorAll('a[href]')].map(a => a.href).join('\\n')"
            for n in range(2, max_pages + 1):
                btn = page.locator(next_page(n)).first
                try:
                    if btn.count() == 0 or btn.is_disabled():
                        return
                    before = page.evaluate(links)
                    self._wait(host)
                    btn.scroll_into_view_if_needed(timeout=10000)
                    btn.click(timeout=15000)
                except Exception:
                    return
                changed = False
                for _ in range(30):                   # up to ~15 s for the new page to appear
                    page.wait_for_timeout(500)
                    try:
                        if page.evaluate(links) != before:
                            changed = True
                            break
                    except Exception:
                        pass                          # page is navigating
                if not changed:
                    return
                try:
                    page.wait_for_load_state("networkidle", timeout=10000)
                except Exception:
                    pass
                for _ in range(3):
                    page.mouse.wheel(0, 2500)
                    page.wait_for_timeout(500)
                yield page.content()
        finally:
            page.close()

    def close(self):
        try:
            if self._browser:
                self._browser.close()
            if self._pw:
                self._pw.stop()
        except Exception:
            pass


def _bot_check(page):
    head = page[:6000].lower()
    return bool(re.search(r"<title>\s*(just a moment|attention required|access denied|verify you are human)", head)
                or "cf-chl-" in head or "captcha-delivery" in head)
