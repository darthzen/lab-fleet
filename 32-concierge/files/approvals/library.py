"""Projects and books added from the page: uploads and lab folders in, chapters out.
Ebooks and text are read here. PDFs, scanned pages and lab folders wait for the lab worker
(tools-v2/approvals_worker.py), which asks for work with a key made from the session key."""
import hashlib, hmac, json, os, re, secrets, shutil, tarfile, threading, time, urllib.error, urllib.parse, urllib.request
import intake
RUNNER = os.environ.get("RUNNER_URL", "http://127.0.0.1:8081").rstrip("/"); PASS = hmac.new(os.environ["APPROVALS_KEY"].encode(), b"runner", hashlib.sha256).hexdigest()
def ring(method, path, body=b"", wait=0, timeout=60):
    """Asks the runner (runner.py). `wait`: how many seconds to keep trying if it is just restarting. -> (code, type, bytes)"""
    end = time.time() + wait
    while True:
        try:
            with urllib.request.urlopen(urllib.request.Request(RUNNER + path, method=method, data=body if method != "GET" else None, headers={"X-Runner": PASS, "Content-Type": "application/json"}), timeout=timeout) as r: return r.status, r.headers.get("Content-Type"), r.read()
        except urllib.error.HTTPError as e: return e.code, e.headers.get("Content-Type"), e.read()
        except OSError as e:
            if time.time() >= end or isinstance(e, TimeoutError): raise
            time.sleep(1)
def tell_runner(path, body):
    code, _, b = ring("POST", path, json.dumps(body).encode(), 90)
    if code != 200: raise RuntimeError(f"runner answered {code}")
    return json.loads(b)
D = os.environ.get("DATA_DIR", "/data"); SITE = D + "/site"; BOOKS = D + "/books"; IN = D + "/incoming"; MAX = 3 << 30
WORKER = hmac.new(os.environ["APPROVALS_KEY"].encode(), b"worker", hashlib.sha256).hexdigest()
JOBS = {}; Q = []; WAIT = {}; CV = threading.Condition(); SEEN = [0]; STORE = WRITE = LOCK = None
for x in (BOOKS, IN): os.makedirs(x, exist_ok=True)
def load(f, none=None):
    try: return json.load(open(f, encoding="utf-8"))
    except FileNotFoundError: return none
def dump(f, o):
    with open(f + ".tmp", "w", encoding="utf-8") as h: json.dump(o, h, ensure_ascii=False)
    os.replace(f + ".tmp", f)
def static(): return load(SITE + "/data/projects.json", [])
def mine(pid):
    d = f"{BOOKS}/{pid}"; return sorted((int(f[:-5]) for f in os.listdir(d) if re.fullmatch(r"\d+\.json", f))) if os.path.isdir(d) else []
def added(pid): return [load(f"{BOOKS}/{pid}/{n}.json") for n in mine(pid)]
def projects():
    L = static(); have = {p["id"] for p in L}; L += [{"id": k, "name": v["name"], "author": v.get("author", ""), "ready": False, "books": [], "own": True} for k, v in sorted(STORE["projects"].items(), key=lambda x: x[1]["made"]) if k not in have]
    for p in L:
        p["static"] = bool(p.get("ready")); m = load(f"{D}/built/{p['id']}/meta.json")
        if m: p["ready"] = True; p.update({k: m[k] for k in ("scene", "recommended", "why") if m.get(k)})
    for p in L: b = [x["title"] for x in added(p["id"])]; p["added"] = [len(p["books"]) + i + 1 for i in range(len(b))]; p["books"] = p["books"] + b; p["nums"] = [x.get("num") for x in added(p["id"])]
    return L
def find(pid): return next((p for p in projects() if p["id"] == pid), None)
def text(pid, n):
    p = find(pid)
    if not p: return None
    f = f"{SITE}/prompts/{pid}-text-{n}.json"
    if int(n) not in p["added"]: return load(f)
    b = added(pid)[p["added"].index(int(n))]; return b["chapters"]
def reading(pid):
    p = find(pid)
    if not p: return None
    d = load(f"{SITE}/data/{pid}-reading.json"); fresh = d is None
    if fresh: c = load(f"{SITE}/data/cradle-reading.json") or load(f"{SITE}/data/model-scores.json"); d = {**{k: c[k] for k in ("models", "facts", "start") if k in c}, "chapters": {}, "first": "", "steps": [], "note": "These scores were recorded on Cradle, book one. Run a chapter below to see how a mix does here."}
    m = load(f"{SITE}/data/model-scores.json")
    if m and m.get("sets"): d = {**d, **{k: m[k] for k in ("models", "sets", "kinds", "note")}}   # the wider test, over several authors
    for n, b in zip(p["added"], added(pid)): d["chapters"][str(n)] = [{"id": i, "label": c["label"], "words": sum(len(x.split()) for x in c["paragraphs"].values())} for i, c in b["chapters"].items()]
    if d["chapters"] and not d["first"]: d["first"] = next(iter(d["chapters"].values()))[0]["id"]
    if not p["static"]: C = [c for b in d["chapters"].values() for c in b]; k = len(d["chapters"]); w = sum(c["words"] for c in C); d["steps"] = [{"n": str(k), "t": "book" if k == 1 else "books turned into text"}, {"n": str(len(C)), "t": "chapters"}, {"n": f"{round(w, -3) if w > 2000 else w:,}", "t": "words, roughly"}] if k else []
    if not p["static"] and p["ready"]: m = load(f"{D}/built/{pid}/meta.json")["counts"]; d["steps"] += [{"n": str(m[k]), "t": t} for k, t in (("character", "people worth drawing"), ("location", "places"), ("object", "key objects"), ("scene", "scenes, each with a moment to draw"))]
    return d
def show(j): return {**{k: j[k] for k in ("id", "project", "state", "skipped", "error", "at")}, "books": [{k: b.get(k) for k in ("title", "kind", "state", "done", "total", "chapters", "words", "error")} for b in j["books"]], "worker": time.time() - SEEN[0] < 60}
def keep(j): dump(f"{IN}/{j['id']}/job.json", {k: v for k, v in j.items() if k != "lock"})
def create(r):
    """A new import, and a new project if a name is given. -> (code, answer)"""
    pid = str(r.get("project") or ""); name = re.sub(r"\s+", " ", str(r.get("name") or "")).strip()[:80]; F = [{"name": str(f["name"])[:400], "size": int(f["size"])} for f in (r.get("files") or [])][:20000]; folder = str(r.get("folder") or "")
    if sum(f["size"] for f in F) > MAX: return 413, "That's more than 3 GB. Add the books a few at a time."
    if shutil.disk_usage(D).free < sum(f["size"] for f in F) * 2.2 + (200 << 20): return 507, "There isn't enough room on the server for that."
    if name:
        base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "project"; have = {p["id"] for p in projects()}; pid = base; n = 2
        if re.search(r"-(scenes|outfits|places|reading|about)$", pid): pid = base = pid + "-books"
        while pid in have or pid in ("new", "styles", "projects", "locked"): pid = f"{base}-{n}"; n += 1
        with LOCK: STORE["projects"][pid] = {"name": name, "author": str(r.get("author") or "").strip()[:80], "made": time.time()}; WRITE()
    elif not find(pid): return 400, "Pick a project or name a new one."
    if not F and not folder: return (201, {"project": pid}) if name else (400, "Choose some books to add.")
    i = secrets.token_hex(6); os.makedirs(f"{IN}/{i}/src"); j = {"id": i, "project": pid, "state": "uploading", "files": F, "folder": folder, "pick": [str(x) for x in (r.get("pick") or [])][:500], "books": [], "skipped": [], "error": "", "at": time.time(), "put": 0}; JOBS[i] = j; keep(j); return 201, {"id": i, "project": pid}
def part(i, n, at, stream, size):
    j = JOBS.get(i)
    if not j or j["state"] != "uploading" or not 0 <= n < len(j["files"]): return 404, "That upload isn't open any more."
    if at < 0 or at + size > j["files"][n]["size"]: return 400, "That piece doesn't fit the file."
    f = f"{IN}/{i}/src/{n}"
    with open(f, "r+b" if os.path.exists(f) else "wb") as h:
        h.seek(at); left = size
        while left:
            b = stream.read(min(left, 1 << 20))
            if not b: return 400, "The upload was cut off."
            h.write(b); left -= len(b)
    return 200, {"ok": 1}
def go(i):
    j = JOBS.get(i)
    if not j or j["state"] != "uploading": return 404, "That upload isn't open any more."
    j["state"] = "sorting"; keep(j); threading.Thread(target=sort, args=(j,), daemon=True).start(); return 202, {"ok": 1}
def sort(j):
    try:
        if j["folder"]: return push({"do": "folder", "job": j["id"], "path": j["folder"], "pick": j["pick"]})
        d = f"{IN}/{j['id']}"; F = []
        for n, f in enumerate(j["files"]):
            s = f"{d}/src/{n}"; t = s + os.path.splitext(f["name"])[1].lower()
            if t != s and not os.path.exists(s) and os.path.exists(t): F.append((f["name"], t)); continue   # renamed before a restart
            if not os.path.exists(s) or os.path.getsize(s) != f["size"]: raise ValueError("Some of the files didn't finish uploading. Try again.")
            os.replace(s, t); F.append((f["name"], t))
        shutil.rmtree(d + "/tmp", True); U, left = intake.units(F, d + "/tmp"); planned(j, U, left)
    except ValueError as x: fail(j, str(x))
    except Exception as x: print("import", j["id"], repr(x)[:300], flush=True); fail(j, "Those files couldn't be opened.")
def fail(j, why): j.update(state="failed", error=why); keep(j); shutil.rmtree(f"{IN}/{j['id']}/src", True); shutil.rmtree(f"{IN}/{j['id']}/tmp", True)
def planned(j, U, left):
    j["skipped"] = left[:50]
    if not U: return fail(j, "There were no books in there. It takes EPUB, PDF, Word, text and web files, or scanned page images.")
    j["books"] = [{**u, "state": "waiting", "done": 0, "total": len(u["src"]) if u["kind"] == "pages" else 0} for u in U]; j["state"] = "reading"; keep(j)
    for n, u in enumerate(j["books"]):
        if j["folder"]: continue
        if u["kind"] == "text":
            u["state"] = "reading"
            try: t, a, C = intake.read_text(u["src"][0]); finish(j, n, {"title": t or u["title"], "author": a, "chapters": C})
            except Exception as x: finish(j, n, {"error": str(x) if isinstance(x, ValueError) else "It couldn't be read. The file may be damaged or copy-protected."})
        else: push({"do": "read", "job": j["id"], "n": n, "kind": u["kind"]})
def finish(j, n, r):
    """Records one book's result, then files finished books into the project in order."""
    with CV:
        b = j["books"][n]
        if b["state"] in ("done", "failed"): return
        if r.get("error"): b.update(state="failed", error=r["error"])
        else:
            C = intake.tidy(r["chapters"]); b.update(num=intake.number(r.get("title") or "") or intake.number(b["title"]), title=intake.bare(r.get("title") or b["title"])[:120], state="done", chapters=len(C), words=sum(len(p.split()) for c in C.values() for p in c["paragraphs"].values())); dump(f"{IN}/{j['id']}/b{n}.json", {"title": b["title"], "num": b["num"], "chapters": C})
            if r.get("author") and j["project"] in STORE["projects"] and not STORE["projects"][j["project"]].get("author"):
                with LOCK: STORE["projects"][j["project"]]["author"] = r["author"][:80]; WRITE()
        for k, x in enumerate(j["books"]):
            if x["state"] not in ("done", "failed"): break
            f = f"{IN}/{j['id']}/b{k}.json"
            if x["state"] == "done" and os.path.exists(f): d = f"{BOOKS}/{j['project']}"; os.makedirs(d, exist_ok=True); shutil.move(f, f"{d}/{max(mine(j['project']), default=0) + 1}.json")
        if all(x["state"] in ("done", "failed") for x in j["books"]): j["state"] = "done" if any(x["state"] == "done" for x in j["books"]) else "failed"; j["error"] = "" if j["state"] == "done" else "None of those books could be read."; shutil.rmtree(f"{IN}/{j['id']}/src", True); shutil.rmtree(f"{IN}/{j['id']}/tmp", True)
        keep(j)
def push(t):
    with CV: t["id"] = secrets.token_hex(6); Q.append(t); CV.notify_all()
    return t["id"]
def take():
    """The worker asks for work and waits up to 25 seconds for some."""
    SEEN[0] = time.time()
    with CV: CV.wait_for(lambda: Q, 25); SEEN[0] = time.time(); return Q.pop(0) if Q else {}
def folders(path):
    """Asks the worker what is in a folder. -> (code, answer)"""
    if time.time() - SEEN[0] > 60: return 503, "The lab isn't answering right now, so its folders can't be shown. Uploading still works."
    i = push({"do": "list", "path": path[:1000]})
    with CV: CV.wait_for(lambda: i in WAIT, 15); r = WAIT.pop(i, None)
    return (400, r["error"]) if r and r.get("error") else (200, r) if r else (504, "The lab took too long to answer. Try again.")
def answer(r):
    """Everything the worker reports: folder listings, plans, progress, finished books."""
    SEEN[0] = time.time(); do = r.get("do")
    if do == "list":
        with CV: WAIT[r["id"]] = r["answer"]; CV.notify_all()
        return
    if do == "hello":   # the lab started afresh and has forgotten its list
        with CV: Q[:] = [t for t in Q if t["do"] not in ("read", "folder")]
        for j in list(JOBS.values()):
            if j["state"] == "reading": again(j)
            elif j["state"] == "sorting" and j["folder"]: push({"do": "folder", "job": j["id"], "path": j["folder"], "pick": j["pick"]})
        return
    j = JOBS.get(r.get("job"))
    if not j: return
    if do == "plan": planned(j, r["units"], r["left"]) if not r.get("error") else fail(j, r["error"])
    elif do == "progress": j["books"][r["n"]].update(state="reading", done=r["done"], total=r["total"])
    elif do == "book": finish(j, r["n"], r)
def bundle(i, n):
    """One book's files as a tar for the worker."""
    j = JOBS.get(i); d = f"{IN}/{i}"; f = f"{d}/u{n}.tar"
    if not j or not 0 <= n < len(j["books"]): return None
    with tarfile.open(f, "w") as t:
        for k, s in enumerate(j["books"][n]["src"]): t.add(s, f"{k:05d}{os.path.splitext(s)[1].lower()}")
    return f
def remove(pid, n):
    p = find(pid)
    if not p or (n and int(n) not in p["added"]): return 404, "Only books added on this page can be removed."
    if any(j["project"] == pid and j["state"] in ("sorting", "reading") for j in JOBS.values()): return 409, "Books are still being read into this project. Wait for that to finish."
    if reading_now(pid): return 409, BUSY
    if n: return arrange(pid, p, [x for x in p["added"] if x != int(n)])
    if pid not in STORE["projects"]: return 400, "Only projects made on this page can be deleted."
    try: tell_runner("/in/forget", {"project": pid})
    except Exception: return 503, AWAY
    with LOCK:
        del STORE["projects"][pid]
        for c in ("pics", "requests", "scenes", "decisions", "state"):   # its pictures and choices go with it
            for k, v in list(STORE[c].items()):
                if (v.get("project") == pid) or k == pid or k.startswith(pid + "~"):
                    if c == "pics" and re.fullmatch(r"[0-9a-f]{32}", str(v.get("asset"))): [os.remove(f"{D}/uploads/{f}") for f in (v["asset"] + e for e in (".png", ".jpg", ".webp", ".s.jpg")) if os.path.exists(f"{D}/uploads/{f}")]
                    del STORE[c][k]
        WRITE()
    shutil.rmtree(f"{BOOKS}/{pid}", True); return 200, {"ok": 1}
def reading_now(pid):
    """Whether it is being read or built. If the runner can't say, it counts as yes, so nothing is moved under it."""
    try: return tell_runner("/in/busy", {"project": pid})["busy"]
    except Exception: return True
AWAY = "The part that reads and builds is restarting. Try again in a minute."
BUSY = "This project is being read or built right now. Stop that or let it finish first."
def arrange(pid, p, want):
    """Puts the added books in this order (numbers as shown on the page); any left out are removed."""
    with CV:
        K = dict(zip(p["added"], mine(pid))); d = f"{BOOKS}/{pid}"; first = min(p["added"])
        for x, k in K.items(): os.replace(f"{d}/{k}.json", f"{d}/{k}.old")
        for i, x in enumerate(want): os.replace(f"{d}/{K[x]}.old", f"{d}/{i + 1}.json")
        for x in K:
            if x not in want: os.remove(f"{d}/{K[x]}.old")
        tell_runner("/in/renumber", {"project": pid, "books": {str(x): str(first + want.index(x)) if x in want else None for x in K}})
    return 200, {"ok": 1}
def order(pid, want):
    p = find(pid)
    if not p or sorted(want) != p["added"]: return 409, "The books changed since this page loaded. Reload and try again."
    if any(j["project"] == pid and j["state"] in ("sorting", "reading") for j in JOBS.values()): return 409, "Books are still being read into this project. Set the order once that finishes."
    if reading_now(pid): return 409, BUSY
    return arrange(pid, p, want)
def catalog(q):
    """Titles from Open Library, free and without a key. Only a check on spelling, so any trouble means none."""
    try: D = json.load(urllib.request.urlopen(urllib.request.Request("https://openlibrary.org/search.json?" + urllib.parse.urlencode({"q": q[:150], "limit": 20, "fields": "title,author_name,first_publish_year"}), headers={"User-Agent": "Tapestry/1.0"}), timeout=8))["docs"]
    except Exception: return []
    return [f"{d.get('title')} by {', '.join(d.get('author_name') or ['?'])[:80]} ({d.get('first_publish_year', '?')})" for d in D]
GUESS = """One file may hold several novels bound together. You get the project it belongs to, the file's title, its chapters in order with the words just before and at the start of each, and titles from a library catalog. List the separate books in reading order. start: the id of the chapter each one begins with; the first book begins with the first chapter. A new book usually shows as a title page or an ending just before a chapter, or chapter numbers starting over; numbered parts of one novel are not separate books. title: the book's own title alone, with no series name or number, as its title page gives it; if the file never says, use what you surely know of this series or the catalog; if you are not sure, leave it empty. source: where the title came from. If it is all one novel, list just one."""
GUESS_S = {"type": "object", "additionalProperties": False, "required": ["books"], "properties": {"books": {"type": "array", "items": {"type": "object", "additionalProperties": False, "required": ["start", "title", "source"], "properties": {"start": {"type": "string"}, "title": {"type": "string"}, "source": {"type": "string", "enum": ["the file", "known series", "catalog", "unsure"]}}}}}}
def guess(pid, n):
    """Where the books inside one file start and what they're called, for the person to check."""
    import builder, extra
    p = find(pid)
    if not p or n not in p["added"]: return 404, "That book isn't here."
    if not builder.KEY: return 503, "Finding titles isn't set up here."
    b = added(pid)[p["added"].index(n)]; C = b["chapters"]; ids = list(C); j = extra.Job(pid); tail = ""; L = []
    for c in ids:
        P = list(C[c]["paragraphs"].values()); L.append(f"[{c}] {C[c]['label']} ({sum(len(x.split()) for x in P)} words)\n  before: {(tail + ' | ' + C[c].get('before', ''))[-700:]}\n  starts: {' '.join(P[:2])[:160]}"); tail = " / ".join(P[-8:])[-300:]
    try: r = j.ask(builder.WRITER, GUESS, f"PROJECT: {p['name']}{' by ' + p['author'] if p.get('author') else ''}\nFILE TITLE: {b['title']}\nOTHER BOOKS HERE: {'; '.join(t for k, t in enumerate(p['books'], 1) if k != n)}\n\nCATALOG\n" + "\n".join(catalog(f"{b['title']} {p.get('author', '')}") + catalog(f"{p['name']} {p.get('author', '')}")) + "\n\nCHAPTERS\n" + "\n".join(L), GUESS_S, "medium")
    except Exception as x: print("guess", pid, n, repr(x)[:200], flush=True); return 502, "The titles couldn't be found. You can still type them."
    finally: j.pool.shutdown(wait=False, cancel_futures=True)
    B = [x for x in r["books"] if x["start"] in C]; at = [ids.index(x["start"]) for x in B]
    if not B or at[0] or at != sorted(set(at)): return 502, "The titles couldn't be found. You can still type them."
    return 200, {"books": [{"at": a, "title": intake.bare(x["title"].strip())[:120], "source": x["source"]} for a, x in zip(at, B)]}
def split(pid, n, parts):
    """One added book becomes several, cut between chapters. Chapters keep their ids, so what was already read stays with them."""
    p = find(pid)
    if not p or n not in p["added"]: return 404, "Only books added on this page can be split."
    if any(j["project"] == pid and j["state"] in ("sorting", "reading") for j in JOBS.values()): return 409, "Books are still being read into this project. Split it once that finishes."
    if reading_now(pid): return 409, BUSY
    with CV:
        k = mine(pid)[p["added"].index(n)]; d = f"{BOOKS}/{pid}"; b = load(f"{d}/{k}.json"); C = list(b["chapters"]); at = [C.index(str(x["start"])) for x in parts]; T = [re.sub(r"\s+", " ", str(x["title"])).strip()[:120] for x in parts]
        if not 2 <= len(at) <= 40 or at[0] or at != sorted(set(at)): return 400, "Pick at least one chapter, after the first, where a new book starts."
        if not all(T): return 400, "Give each book a title."
        m = len(at) - 1; whose = {c: str(n + sum(i >= a for a in at) - 1) for i, c in enumerate(C)}
        dump(f"{d}/whole-{int(time.time())}.json", b)   # the book as it was, in case a cut has to be undone
        for x in reversed(mine(pid)):
            if x > k: os.replace(f"{d}/{x}.json", f"{d}/{x + m}.json")
        for i in range(m, -1, -1): dump(f"{d}/{k + i}.json", {**b, "title": T[i], "num": None, "chapters": {c: b["chapters"][c] for c in C[at[i]:(at + [None])[i + 1]]}})
        tell_runner("/in/renumber", {"project": pid, "books": {str(x): str(x + m) for x in range(n + 1, len(p["books"]) + 1)}, "chapters": {str(n): whose}})
    return 200, {"ok": 1}
def rename(pid, n, title):
    p = find(pid); t = re.sub(r"\s+", " ", str(title)).strip()[:120]
    if not p or n not in p["added"]: return 404, "Only books added on this page can be renamed."
    if not t: return 400, "Give the book a title."
    with CV:
        f = f"{BOOKS}/{pid}/{mine(pid)[p['added'].index(n)]}.json"; b = load(f); dump(f, {**b, "title": t}); g = f"{D}/built/{pid}/meta.json"; m = load(g)
        if m and m.get("titles") == p["books"]: m["titles"][n - 1] = t; dump(g, m)   # a new name is no reason to build again
    return 200, {"ok": 1}
def current(pid): L = [j for j in JOBS.values() if j["project"] == pid and j["state"] != "uploading"]; return show(max(L, key=lambda j: j["at"])) if L else {}
def again(j):
    """Asks the lab for whatever of this import isn't read yet. The lab ignores what it already has under way."""
    for n, u in enumerate(j["books"]):
        if u["state"] not in ("done", "failed"): push({"do": "read", "job": j["id"], "n": n, "kind": u["kind"], **({"src": u["src"]} if j["folder"] else {})})
def begin(store, write, lock):
    global STORE, WRITE, LOCK
    STORE, WRITE, LOCK = store, write, lock
    for i in os.listdir(IN):
        j = load(f"{IN}/{i}/job.json")
        if not j or time.time() - j["at"] > (1 if j["state"] == "uploading" else 14) * 86400: shutil.rmtree(f"{IN}/{i}", True); continue
        JOBS[i] = j
        if j["state"] == "sorting":
            if j["folder"]: push({"do": "folder", "job": i, "path": j["folder"], "pick": j["pick"]})
            else: threading.Thread(target=sort, args=(j,), daemon=True).start()   # the files are all here, so just open them again
        elif j["state"] == "reading": again(j)
