"""Places and key objects someone adds by hand, with a name and a few words. The book is searched
for them the way a build does it, so they get cited facts and their scenes too. They are kept
apart from built tabs, in /data/extra/<project>.json, and laid over them whenever data is read,
so building again never loses one."""
import copy, json, os, re, secrets, threading, time
import builder, library
from reader import arr, norm, obj, S
D = builder.D; DIR = D + "/extra"; os.makedirs(DIR, exist_ok=True); LOCK = threading.RLock(); TURN = threading.Semaphore(2); N = {"type": "integer"}
def file(pid): return f"{DIR}/{pid}.json"
def mine(pid): return library.load(file(pid), [])
def edit(pid, i, fn):
    with LOCK:
        L = mine(pid); o = next((o for o in L if o["id"] == i), None)
        if o is None: return False
        fn(o, L); library.dump(file(pid), L); return True
class Job(builder.Job):
    """The builder's way of asking, without touching a build's own progress."""
    def save(j): pass
WHERE = """A reader wants to add ONE {k} to the illustration reference of a novel or series. You get their name for it, their own words about it, and the numbered scene list. scenes: the numbers of the scenes where it is likely seen, entered, used or described, surest first, at most 12; think about where in the story the reader's words point, including rooms, floors and things that the summaries only imply. words: up to 8 words or short phrases the book's own text probably uses for it, including the reader's name for it if that is likely; no everyday words that would match many other things."""
WHERE_S = obj(scenes=arr(N), words=arr(S))
SUM = """You write the reference card for ONE {k} that a reader added to a novel's illustration reference. You get the reader's name and words for it, numbered facts found in the text, and numbered scenes. wrong: the numbers of facts that are clearly about something else, such as another room, building or object of the same kind. look: 25 to 60 words saying what it looks like, from the remaining facts, using the reader's words only where the facts are silent and never against them: size, shape, materials, light, fixtures, colours. No people, creatures or events. scenes: {s} An empty list is a fine answer."""
SUM_S = obj(wrong=arr(N), look=S, scenes=arr(N))
KIND = {"place": "place inside a larger place", "location": "place", "object": "physical object"}
def full(pid): return library.load(builder.path(f"prompts/{pid}-scenes.json"), [])
def items(pid): return library.load(builder.path(f"data/{pid}.json"), [])
def search(pid, i):
    e = next((dict(o) for o in mine(pid) if o["id"] == i), None)
    if not e: return
    j = Job(pid)
    try:
        with TURN:
            p = library.find(pid); it = next((x for x in items(pid) + [as_item(o) for o in mine(pid) if o["kind"] == "location"] if x["id"] == e.get("inside")), None); inn = e["kind"] == "place"
            T = {n: library.text(pid, n) or {} for n in range(1, len(p["books"]) + 1)}
            SC = full(pid); near = {(s["book"], s["chapter"]) for s in SC if inn and s.get("location") == e["inside"]}
            if inn and near: B = {b for b, _ in near}; SC = [s for s in SC if s["book"] in B]
            what = f"NAME: {e['name']}\nREADER'S WORDS: {e['note'] or 'none'}" + (f"\nINSIDE: {it['name']}. {it['look'][:400]}" if inn and it else "")
            r = j.ask(builder.WRITER, WHERE.format(k=KIND[e["kind"]]), what + "\n\nSCENES\n" + "\n".join(f"{n}. [book {s['book']}, {s['chapter']}]{' (in ' + it['name'] + ')' if inn and it and s.get('location') == e['inside'] else ''} {s['place']}: {s['summary']}" for n, s in enumerate(SC))[:240000], WHERE_S, "medium")
            guess = list(dict.fromkeys((SC[n]["book"], SC[n]["chapter"]) for n in r["scenes"] if 0 <= n < len(SC)))[:12]
            words = [w for w in {norm(x) for x in r["words"] + [e["name"]]} if len(w) > 3]; hits = {}
            for n, C in T.items():
                for c, t in C.items():
                    x = norm(" ".join(t["paragraphs"].values())); k = sum(len(re.findall(r"\b" + re.escape(w), x)) for w in words)
                    if k: hits[(n, c)] = k
            top = sorted(hits, key=lambda c: -hits[c])
            if inn and near: top = [c for c in top if c in near or c in guess] + [c for c in near if c not in hits]
            C = [c for c in dict.fromkeys(guess + top) if c[1] in T.get(c[0], {})][:28 if inn else 40]
            desc = e["name"] + (f", inside {it['name']}" if inn and it else "") + (f" (the reader says: {re.sub(r'[\r\n]+', ' ', e['note'])[:400]})" if e["note"] else "")
            F = builder.says(j, {n: [(i, desc, "object" if e["kind"] == "object" else "place")] for n in {n for n, _ in C}}, [(n, c, T[n][c]) for n, c in sorted(C)]) if C else {}
            flat = [(n, g, x) for (_, n), f in sorted(F.items(), key=lambda z: z[0][1]) for g in ("looks", "changes") for x in f[g]]
            seen = {(n, x["cite"].split(".")[0]) for n, _, x in flat} | {(n, c.split(".")[0]) for n, _, x in flat for c in x["cites"]}
            taken = {s for o in merged_places(pid).get(e.get("inside"), []) if o["id"] != i for s in o["scenes"]} if inn else set()
            ss = [s for s in SC if s["id"] not in taken and (s.get("location") == e["inside"] if inn else (s["book"], s["chapter"]) in seen | set(guess))]
            ask = {"place": "the numbers of the scenes that mostly happen in this place.", "location": "the numbers of the scenes that mostly happen in this place.", "object": "the numbers of the scenes whose described moment would plainly show this object."}[e["kind"]]
            r = j.ask(builder.WRITER, SUM.format(k=KIND[e["kind"]], s=ask), what + "\n\nFACTS\n" + ("\n".join(f"{k}. [book {n}, {x['cite']}] {x['text']} | \"{x['quote']}\"" for k, (n, _, x) in enumerate(flat)) or "none found") + "\n\nSCENES\n" + "\n".join(f"{k}. [book {s['book']}, {s['chapter']}] {s['place']}: {s['summary']} | {s['moment'][:420]}" for k, s in enumerate(ss)), SUM_S, "medium")
            says = {}; bad = set(r["wrong"])
            for k, (n, g, x) in enumerate(flat):
                if k not in bad: says.setdefault(str(n), {"looks": [], "changes": []})[g].append(x)
            sc = [ss[k]["id"] for k in dict.fromkeys(r["scenes"]) if 0 <= k < len(ss)]; lost = j.bad["facts"]
            new = {"says": says, "look": (r["look"].strip() or e["note"]) if says else e["note"], "scenes": sorted(sc, key=lambda s: (int(s.split("-")[1]), s)), "state": "done", "error": "Part of the book got no answer from the models. Search again to fill it in." if lost else ""}
        edit(pid, i, lambda o, L: o.update(new)); print("extra", pid, i, len(C), "chapters", sum(len(f["looks"]) + len(f["changes"]) for f in says.values()), "facts", len(sc), "scenes", round(j.usd, 3), flush=True)
    except Exception as x:
        print("extra", pid, i, repr(x)[:300], flush=True); edit(pid, i, lambda o, L: o.update(state="failed", error="The search of the book didn't finish. Try it again."))
    finally: j.pool.shutdown(wait=False, cancel_futures=True)
def go(pid, i): threading.Thread(target=search, args=(pid, i), daemon=True).start()
def add(r):
    pid, kind = str(r["project"]), str(r["kind"]); name = " ".join(str(r.get("name") or "").split())[:80]; note = str(r.get("note") or "").strip()[:1500]; inside = str(r.get("inside") or "")
    p = library.find(pid)
    if not p or not p["ready"] or kind not in KIND: return 404, "That project has no tabs yet."
    if not name: return 400, "Give it a name first."
    if not builder.KEY: return 503, "Searching the book isn't set up here."
    with LOCK:
        L = mine(pid); I = items(pid); also = [as_item(o) for o in L if o["kind"] != "place"]
        if kind == "place":
            if not any(x["id"] == inside and x["type"] == "location" for x in I + also): return 404, "That location isn't here."
            old = merged_places(pid).get(inside, [])
        else: old = [x for x in I + also if x["type"] == kind]
        if any(norm(x["name"]) == norm(name) for x in old): return 409, f"{name} is already there."
        i = f"pl-{inside[:80]}-x{secrets.token_hex(3)}" if kind == "place" else f"{'loc' if kind == 'location' else 'obj'}-{builder.slug(name)[:40]}-x{secrets.token_hex(3)}"
        L.append({"id": i, "kind": kind, "inside": inside if kind == "place" else "", "name": name, "note": note, "look": note, "scenes": [], "says": {}, "state": "looking", "error": "", "at": time.time()}); library.dump(file(pid), L)
    go(pid, i); return 202, {"id": i}
def again(pid, i):
    with LOCK:
        o = next((o for o in mine(pid) if o["id"] == i), None)
        if not o: return 404, "That one isn't here any more."
        if o["state"] == "looking": return 202, {"ok": 1}
        edit(pid, i, lambda o, L: o.update(state="looking", error=""))
    go(pid, i); return 202, {"ok": 1}
def remove(pid, i):
    with LOCK:
        gone = [o for o in mine(pid) if o["id"] == i]
        if not gone: return 404, "Only things added by hand can be removed."
        library.dump(file(pid), [o for o in mine(pid) if o["id"] != i and o.get("inside") != i])
    return 200, {"ok": 1}
def rebuilt(pid):
    """After a build the scenes and books may have moved, so look again; the old answer stays until then."""
    for o in mine(pid): again(pid, o["id"])
def forget(pid):
    if os.path.exists(file(pid)): os.remove(file(pid))
def own(o): return {"own": True, "note": o["note"], "state": o["state"], "error": o["error"]}
def as_place(o, first): return {"id": o["id"], "name": o["name"], "look": o["look"] or o["name"], "scenes": o["scenes"], "says": o["says"], "books": sorted({int(s.split("-")[1]) for s in o["scenes"]} | {int(n) for n in o["says"]}) or first, **own(o)}
def as_item(o):
    n = {b: len({c.split(".")[0] for x in f["looks"] + f["changes"] for c in x["cites"]}) for b, f in o["says"].items()}; sb = {s.split("-")[1] for s in o["scenes"]}
    return {"id": o["id"], "type": o["kind"], "name": o["name"], "tier": "primary", "look": o["look"] or o["name"], "mentions": sum(n.values()), "books": {b: {"chapters": n.get(b, 0), "looks": [], "changes": [], **o["says"].get(b, {})} for b in sorted(set(n) | sb, key=int)}, "cites": [], **own(o)}
def lay(rel, base):
    """What was built, with the hand-added things laid over it. `base` is never changed."""
    m = re.fullmatch(r"(data|prompts)/([a-z0-9-]{1,60}?)(-scenes|-places)?\.json", rel); L = mine(m.group(2)) if m else []
    if not L: return base
    if m.group(3) == "-places":
        out = {k: list(v) for k, v in base.items()}; I = {x["id"]: x for x in items(m.group(2))}
        for o in L:
            if o["kind"] == "place": out.setdefault(o["inside"], []).append(as_place(o, [int(n) for n in I.get(o["inside"], {}).get("books", {})][:1] or [1]))
        return out
    if m.group(3) == "-scenes":
        at = {}; [at.setdefault(s, []).append(o) for o in L if o["kind"] != "place" for s in o["scenes"]]
        def one(s):
            for o in at.get(s["id"], []):
                if o["kind"] == "object" and len(s.get("objects") or []) < 4: s = {**s, "objects": [*(s.get("objects") or []), o["id"]]}
                elif o["kind"] == "location" and not s.get("location"): s = {**s, "location": o["id"]}
            return s
        return {**base, "scenes": [one(s) for s in base["scenes"]]} if isinstance(base, dict) else [one(s) for s in base]
    return base + [as_item(o) for o in L if o["kind"] != "place"] if m.group(1) == "data" else base
def merged_places(pid): return lay(f"data/{pid}-places.json", library.load(builder.path(f"data/{pid}-places.json"), {}) or {})
def begin():
    for f in os.listdir(DIR):   # a restart carries on; finished answers are already on disk
        if f.endswith(".json"): [go(f[:-5], o["id"]) for o in mine(f[:-5]) if o["state"] == "looking"]
