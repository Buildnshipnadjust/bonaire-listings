"""Tiny, forgiving HTML tree (standard library only) plus a small CSS-selector helper."""
from __future__ import annotations
import re, unicodedata
from html.parser import HTMLParser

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

def _match_simple(n, part):
    """part like 'div', '.card', 'div.card.big', '#main', 'a[href]'."""
    m = re.fullmatch(r"([a-zA-Z0-9]*)((?:[.#][\w-]+)*)(?:\[([\w-]+)\])?", part)
    if not m:
        return False
    tag, rest, attr = m.groups()
    if tag and n.tag != tag.lower():
        return False
    classes = n.a("class").split()
    for kind, name in re.findall(r"([.#])([\w-]+)", rest):
        if kind == "." and name not in classes:
            return False
        if kind == "#" and n.a("id") != name:
            return False
    if attr and attr not in n.attrs:
        return False
    return True

def select(root, selector):
    """Very small CSS selector engine: comma lists, descendant combinator, tag/.class/#id/[attr]."""
    out = []
    for sel in [s.strip() for s in selector.split(",") if s.strip()]:
        parts = sel.split()
        for n in elems(root):
            if n is root or not _match_simple(n, parts[-1]):
                continue
            i, p = len(parts) - 2, n.parent
            while i >= 0 and p is not None:
                if _match_simple(p, parts[i]):
                    i -= 1
                p = p.parent
            if i < 0 and n not in out:
                out.append(n)
    return out
