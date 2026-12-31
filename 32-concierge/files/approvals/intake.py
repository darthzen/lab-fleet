"""Turns book files into chapters. Standard library only, shared by the page's server (ebooks and
text) and the lab worker (PDFs and scanned pages, which it reads with Docling first)."""
import html.parser, os, posixpath, re, shutil, urllib.parse, zipfile
import xml.etree.ElementTree as ET
TEXTS = {".epub", ".txt", ".md", ".markdown", ".docx", ".html", ".htm", ".xhtml"}; PICS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp"}; KINDLE = {".mobi", ".azw", ".azw3", ".kfx"}
CAP = 4 << 30
HEAD = re.compile(r"^\W*(chapter\s+[\w-]+|prologue|epilogue|interlude|(?:part|book)\s+(?:\d+|[ivxlc]+|one|two|three|four|five|six|seven|eight|nine|ten))\b.{0,80}$", re.I)
SKIP = re.compile(r"^\W*(copyright|contents|table of contents|title page|cover|dedication|acknowledge?ments?|about the (author|publisher|type)|also by|other books|by the same author|praise for|(book )?synopsis|about this e?book|author dedication|imprint|colophon|index|newsletter|join the mailing|map|maps|epigraph|glossary|bibliography|notes|footnotes|the full project gutenberg.*|transcriber.s notes?)\b", re.I)
def tidy(C):
    """Bloopers are jokes, not story, so they and whatever follows them in the last two chapters are left out."""
    ids = list(C); out = {}; gag = re.compile(r"\W*(bloopers?|outtakes?)\W*$", re.I)
    for n, k in enumerate(ids):
        c = C[k]
        if n >= len(ids) - 2 and n:
            if gag.match(c["label"]): break
            P = list(c["paragraphs"].items()); at = next((i for i, (_, p) in enumerate(P) if gag.match(p)), None)
            if at is not None:
                if at: out[k] = {**c, "paragraphs": dict(P[:at])}
                break
        out[k] = c
    return out
def natural(s): return [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", s)]
def clean(name):
    s = os.path.splitext(os.path.basename(name.rstrip("/")))[0]; s = re.sub(r"[_]+", " ", s); s = re.sub(r"\((nk|retail|epub|v?\d[\d.]*)\)|\[[^\]]*\]", "", s, flags=re.I); return re.sub(r"\s+", " ", s).strip(" -") or "Untitled"
def number(t):
    """The book's place in its series, if the title says: 7 for 'Cradle Book 7 - Uncrowned'."""
    m = re.search(r"(?:\bbooks?|\bvolume|\bvol\.?|#)\s*#?(\d{1,3})\b", t, re.I) or re.match(r"(\d{1,3})\s*[-–—.]+\s+\S", t); return int(m.group(1)) if m else None
def bare(t):
    """A book's own title, without the series and number around it: 'Cradle Book 7 - Uncrowned' is 'Uncrowned'."""
    n = r"(?:books?|volume|vol\.?|part|#)\s*#?\d{1,3}(?:\.\d)?"
    s = re.sub(rf"^(?:.{{0,60}}?[\s,(\[:–—-]+)?{n}\s*[)\]]?\s*[-–—:.,]+\s*(?=\S*[^\W\d])", "", t, flags=re.I); s = re.sub(rf"\s*[(\[][^()\[\]]{{0,60}}?{n}\s*[)\]]\s*$", "", s, flags=re.I)
    return re.sub(r"^\d{1,3}\s*[-–—.]+\s+(?=\S*[^\W\d])", "", s).strip() or t
def junk(p): return any(x.startswith((".", "__MACOSX")) for x in p.replace("\\", "/").split("/")) or os.path.basename(p) in ("Thumbs.db", "desktop.ini")
def unzip(path, to):
    """Unpacks plain files only, inside `to`, up to a size limit."""
    os.makedirs(to, exist_ok=True); root = os.path.realpath(to); n = 0
    with zipfile.ZipFile(path) as z:
        L = [i for i in z.infolist() if not i.is_dir() and not junk(i.filename) and (i.external_attr >> 28) != 0xA]
        if len(L) > 20000 or sum(i.file_size for i in L) > CAP: raise ValueError("That zip is too big to unpack.")
        for i in L:
            f = os.path.realpath(os.path.join(root, i.filename.replace("\\", "/").lstrip("/")))
            if not f.startswith(root + os.sep): continue
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with z.open(i) as a, open(f, "wb") as b:
                while c := a.read(1 << 20):
                    n += len(c)
                    if n > CAP: raise ValueError("That zip is too big to unpack.")
                    b.write(c)
def units(files, tmp, depth=0):
    """files: [(name shown, path on disk)] -> ([{title, kind: text|pdf|pages, src: [paths]}], [names left out])"""
    U = []; left = []; pics = {}
    for name, path in sorted(files, key=lambda f: natural(f[0])):
        if junk(name): continue
        e = os.path.splitext(name)[1].lower()
        if e in TEXTS: U.append({"title": clean(name), "kind": "text", "src": [path]})
        elif e == ".pdf": U.append({"title": clean(name), "kind": "pdf", "src": [path]})
        elif e in PICS: pics.setdefault(os.path.dirname(name.replace("\\", "/")), []).append(path)
        elif e == ".zip" and depth < 2:
            to = os.path.join(tmp, f"z{depth}-{len(os.listdir(tmp)) if os.path.isdir(tmp) else 0}")
            try:
                unzip(path, to); inner = [(os.path.relpath(os.path.join(d, f), to), os.path.join(d, f)) for d, _, F in os.walk(to) for f in F]; a, b = units(inner, tmp, depth + 1)
                pg = [u for u in a if u["kind"] == "pages"]
                if len(pg) == 1: pg[0]["title"] = clean(name)
                U += a; left += b
            except (zipfile.BadZipFile, ValueError, NotImplementedError, RuntimeError) as x: left.append(f"{name} ({x if isinstance(x, ValueError) else 'could not be opened'})")
        elif e in KINDLE: left.append(f"{name} (Kindle format, save it as EPUB first)")
    text = any(u["kind"] != "pages" for u in U)
    for d, P in pics.items():
        if len(P) >= (20 if text else 5): U.append({"title": clean(d) if d else "Scanned pages", "kind": "pages", "src": sorted(P, key=lambda p: natural(os.path.basename(p)))})
    return sorted(U, key=lambda u: natural(u["title"])), left
class Html(html.parser.HTMLParser):
    BLOCK = {"p", "div", "li", "blockquote", "br", "tr", "section", "article", "h1", "h2", "h3", "h4", "h5", "h6", "body", "td", "pre", "hr"}
    def __init__(s, marks=None): super().__init__(convert_charrefs=True); s.out = []; s.buf = ""; s.h = 0; s.mute = 0; s.marks = dict(marks or {})
    def flush(s):
        t = re.sub(r"\s+", " ", s.buf).strip(); s.buf = ""
        if t:
            if s.h and s.out and s.out[-1][0] == "h" and s.join: s.out[-1] = ("h", s.out[-1][1] + " " + t)
            else: s.out.append(("h" if s.h else "p", t))
            s.join = bool(s.h)
    join = False
    def handle_starttag(s, t, a):
        for k, v in a if s.marks else ():
            if k in ("id", "name") and v in s.marks: s.flush(); s.out.append(("s", s.marks.pop(v)))   # a chapter that starts partway through a file
        if t in ("script", "style", "head", "title", "nav"): s.mute += 1
        elif t in s.BLOCK:
            s.flush()
            if t in ("h1", "h2", "h3"): s.h += 1; s.join = False
    def handle_endtag(s, t):
        if t in ("script", "style", "head", "title", "nav"): s.mute = max(0, s.mute - 1)
        elif t in s.BLOCK:
            s.flush()
            if t in ("h1", "h2", "h3"): s.h = max(0, s.h - 1)
    def handle_data(s, d):
        if not s.mute: s.buf += d
def blocks_html(t, marks=None): p = Html(marks); p.feed(t); p.flush(); return p.out
def decode(b):
    for e in ("utf-8-sig", "cp1252"):
        try: return b.decode(e)
        except UnicodeDecodeError: pass
    return b.decode("latin-1")
def tag(e): return e.tag.rsplit("}", 1)[-1]
def epub(path):
    """-> (title, author, blocks). Each contents entry or file heading opens a section."""
    with zipfile.ZipFile(path) as z:
        def xml(n): return ET.fromstring(z.read(n))
        opf = next(e.get("full-path") for e in xml("META-INF/container.xml").iter() if tag(e) == "rootfile"); base = posixpath.dirname(opf); R = xml(opf); at = lambda h: posixpath.normpath(posixpath.join(base, urllib.parse.unquote(h.split("#")[0])))
        meta = lambda n: next((e.text.strip() for e in R.iter() if tag(e) == n and e.text and e.text.strip()), ""); M = {e.get("id"): e for e in R.iter() if tag(e) == "item"}; parts = {}; spine = [M[e.get("idref")] for e in R.iter() if tag(e) == "itemref" and e.get("idref") in M and e.get("linear") != "no"]; toc = {}
        for e in M.values():
            try:
                f = at(e.get("href")); d = posixpath.dirname(f); to = lambda h: posixpath.normpath(posixpath.join(d, urllib.parse.unquote(h.split("#")[0])))
                def note(h, l): toc.setdefault(to(h), l); parts.setdefault(to(h), {}).setdefault(urllib.parse.unquote(h.partition("#")[2]), l)
                if e.get("media-type") == "application/x-dtbncx+xml":
                    for n in xml(f).iter():
                        if tag(n) == "navPoint": note(next(c.get("src") for c in n if tag(c) == "content"), " ".join("".join(next(c for c in n if tag(c) == "navLabel").itertext()).split()))
                elif "nav" in (e.get("properties") or "").split():
                    for n in xml(f).iter():
                        if tag(n) == "a" and n.get("href"): note(n.get("href"), " ".join("".join(n.itertext()).split()))
            except (KeyError, StopIteration, ET.ParseError): pass
        B = []
        for e in spine:
            f = at(e.get("href")); t = toc.get(f); own = {k: l for k, l in parts.get(f, {}).items() if k and HEAD.match(l)}; own = own if len(own) > 1 else {}   # several chapters in one file
            try: b = blocks_html(decode(z.read(f)), own)
            except KeyError: continue
            if t and not (own and t in own.values()): b.insert(0, ("s", t))
            for n in [n for n, (h, _) in enumerate(b) if h == "s"][::-1]:   # the heading itself, when it only repeats the contents entry
                k = re.sub(r"\W+", "", b[n][1]).lower(); i = next((i for i, (h, x) in enumerate(b[n + 1:n + 5], n + 1) if h != "s" and (y := re.sub(r"\W+", "", x).lower()) and len(x) < 120 and (y in k or k in y)), None)
                if i is not None: del b[i]
            B += b
        a = next((i for i, (_, x) in enumerate(B) if re.search(r"\*\*\* ?START OF (THE|THIS) PROJECT", x)), -1); n = next((i for i, (_, x) in enumerate(B) if i > a and re.search(r"\*\*\* ?END OF (THE|THIS) PROJECT", x)), len(B))
        if a >= 0: B = [x for x in B[:a] if x[0] == "s"][-1:] + B[a + 1:n]   # Project Gutenberg's notice and license aren't part of the book
        return meta("title"), meta("creator"), [x for x in B if not re.fullmatch(r"(\d{4}m|\[?(Illustration|\d{1,4})\]?)", x[1]) or x[0] == "s"]
def docx(path):
    with zipfile.ZipFile(path) as z: R = ET.fromstring(z.read("word/document.xml"))
    B = []
    for p in R.iter():
        if tag(p) != "p": continue
        t = "".join((e.text or "") if tag(e) == "t" else "\t" if tag(e) == "tab" else "" for e in p.iter()); t = re.sub(r"\s+", " ", t).strip(); st = next((next(iter(e.attrib.values()), "") for e in p.iter() if tag(e) == "pStyle"), "")
        if t: B.append(("h" if re.match(r"(heading|title)", st, re.I) else "p", t))
    return "", "", B
def plain(path):
    t = decode(open(path, "rb").read()).replace("\r\n", "\n").replace("\r", "\n"); a = re.search(r"\*\*\* ?START OF.*?\*\*\*", t); z = re.search(r"\*\*\* ?END OF", t); m = re.search(r"^Title:\s*(.+)$", t[:3000], re.M); w = re.search(r"^Author:\s*(.+)$", t[:3000], re.M); t = t[a.end() if a else 0:z.start() if z else len(t)]
    L = re.split(r"\n\s*\n", t); L = L if len(L) > t.count("\n") / 40 else t.split("\n"); B = []
    for x in L:
        x = re.sub(r"\s+", " ", x).strip()
        if x: B.append(("h" if re.match(r"#{1,3} ", x) else "p", re.sub(r"^#+\s*", "", x)))
    return m.group(1).strip() if m else "", w.group(1).strip() if w else "", B
NUM = re.compile(r"((?=[IVXLC])(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})|\d{1,3})(?:[.:]\s*|\s+(?=[A-Z\"“‘])|$)(?:[A-Z\"“‘].{0,70})?$")
def chapters(B):
    """blocks -> {ch01: {label, paragraphs}}. Contents entries first, then 'Chapter N' lines, then headings, then even parts."""
    words = lambda P: sum(len(x.split()) for x in P)
    def cut(test, num=False):
        S = []; lost = []
        for k, t in (marked if num else B):
            if test(k, t): S.append([t.strip(" *#"), []])
            elif S: S[-1][1].append(t)
            else: lost.append(t)
        T = []
        for l, P in S:
            if words(P) < 150 and T and T[-1][2] and not HEAD.match(T[-1][0]): pass
            T.append([l, P, words(P) < 60])
        out = []; lead = ""; pre = [" / ".join(lost)[:300]] if lost else []   # short sections before a chapter, such as a title page: kept as a clue, never read as story
        for l, P, tiny in T:
            if tiny or words(P) < 150 or SKIP.match(l): pre.append(" / ".join([l, *P])[:200])
            if tiny: lead = l if HEAD.match(l) and not re.match(r"\W*(part|book)\b", l, re.I) else ""; continue
            if re.fullmatch(r"(\d{1,3}|[IVXLC]{1,7})\.?", l.strip()): l = "Chapter " + l.strip(" .")
            elif lead and not HEAD.match(l) and not re.match(r"\d", l): l = f"{lead}: {l}"
            lead = ""
            if not SKIP.match(l) and words(P) >= 150: out.append((l[:90], P, " | ".join(pre)[:800])); pre = []
        return out
    total = words([t for k, t in B if k != "s"]); best = []
    def number(t):
        m = NUM.match(t.strip()) if len(t) < 80 else None
        if not m or t.strip()[-1] in ",;": return 0
        x = m.group(1); v = dict(I=1, V=5, X=10, L=50, C=100); return int(x) if x.isdigit() else sum(-v[c] if i + 1 < len(x) and v[x[i + 1]] > v[c] else v[c] for i, c in enumerate(x))
    want = 1; run = set()   # bare numbers count as headings only when they go up one at a time
    for i, (k, t) in enumerate(B):
        n = number(t)
        if n and n in (want, 1): run.add(i); want = n + 1
    marked = [("n" if i in run and k != "s" else k, t) for i, (k, t) in enumerate(B)]
    def openings():
        """Books whose chapter numbers can't be read but whose chapters each open with a line in capitals."""
        def caps(t):
            w = t.split(); a = [c for c in " ".join(w[:5]) if c.isalpha()]; return len(w) > 5 and len(a) > 11 and sum(c.isupper() for c in a) > .7 * len(a) and not ("!" in t and t.upper() == t)
        at = []; run = 0; since = 10**9
        for i, (k, t) in enumerate(B):
            if k == "s": continue
            head = k == "h" and (HEAD.match(t) or re.match(r"\W*(bloopers|outtakes|bonus (scene|chapter|story))\b", t, re.I)) and len(t) < 90
            if (caps(t) and since >= 700) or head:
                j = i
                if not head and i and B[i - 1][0] == "h" and len(B[i - 1][1]) < 90: j = i - 1   # its own heading comes with it
                if not at or j > at[-1]: at.append(j); since = 0
            since += len(t.split())
        seen = {}   # how names are written elsewhere, so labels don't lose their capitals
        for _, t in B:
            for w in re.findall(r"(?<=[a-z,] )[A-Z][a-z]+\b", t): seen[w.lower()] = seen.get(w.lower(), 0) + 1
        low = {}
        for _, t in B:
            for w in re.findall(r"\b[a-z]+\b", t): low[w] = low.get(w, 0) + 1
        def plain(P):
            w = [x.lower() for x in " ".join(P[0].split()[:7]).split()]; w = [re.sub(r"[a-z]+", lambda m: m[0].capitalize() if seen.get(m[0], 0) > 2 * low.get(m[0], 0) else m[0], x, count=1) for x in w]
            s = " ".join(w).strip(" ,.;:"); return s[:1].upper() + s[1:]
        out = []; n = 0
        for a, z in zip(at, at[1:] + [len(B)]):
            own = B[a][0] == "h"; P = [t for k, t in B[a + own:z] if k != "s"]
            if own and out and sum(len(x.split()) for x in P) < 150: out[-1][1].extend([B[a][1], *P]); continue
            n += 1; out.append((B[a][1].strip(" *#")[:90] if own else f"Section {n}: " + plain(P) + "…", P, " | ".join(t for k, t in B[:a] if k != "s")[:800] if not out else ""))
        return [x for x in out if not SKIP.match(x[0])]
    for num, test in enumerate((lambda k, t: k == "s", lambda k, t: k != "s" and len(t) < 110 and HEAD.match(t) and (k == "h" or len(t.split()) < 12), None, lambda k, t: k == "h", lambda k, t: k == "n")):
        C = cut(test, num == 4) if test else openings()
        if len(C) >= (3 if test else 6) and words([x for _, P, _ in C for x in P]) > .75 * total and total / len(C) < (25000 if test else 9000): best = C; break
    if not best:
        P = [t for k, t in B if k == "p"]; best = []; cur = []
        for x in P:
            cur.append(x)
            if words(cur) > 4000: best.append((f"Part {len(best) + 1}", cur, "")); cur = []
        if cur and (words(cur) > 400 or not best): best.append((f"Part {len(best) + 1}", cur, ""))
    return {f"ch{n:02d}": {"label": l, "paragraphs": {f"ch{n:02d}.p{k:03d}": x for k, x in enumerate(P, 1)}, **({"before": b} if b else {})} for n, (l, P, b) in enumerate(best, 1)}
def opening(C, title):
    """A first section named after the book is its title page, or chapter one under the book's name."""
    k = next(iter(C), None); same = lambda s: re.sub(r"\W+", "", s).lower(); c = C.get(k)
    if not c or len(C) < 4 or not title or same(c["label"])[:12] != same(title)[:12]: return C
    P = list(c["paragraphs"].items()); L = list(C.items())
    if sum(len(p.split()) for _, p in P) < 400:
        n = {k: v for k, v in L[1:]}; j = L[1][0]; n[j] = {**n[j], "before": (" / ".join(p for _, p in P)[:600] + " | " + n[j].get("before", ""))[:800]}; return n
    if HEAD.match(P[0][1]) and len(P[0][1]) < 120: C[k] = {**c, "label": P[0][1][:90], "paragraphs": dict(P[1:])}
    return C
def read_text(path):
    """-> (title, author, chapters)"""
    e = os.path.splitext(path)[1].lower(); t, a, B = epub(path) if e == ".epub" else docx(path) if e == ".docx" else ("", "", blocks_html(decode(open(path, "rb").read()))) if e in (".html", ".htm", ".xhtml") else plain(path)
    C = opening(chapters(B), t)
    if sum(len(p.split()) for c in C.values() for p in c["paragraphs"].values()) < 100: raise ValueError("There is no readable text in it. It may be copy-protected.")
    return t, a, C
