"""Live reading: several models list what one chapter says people look like, their answers are
merged, and a separate model checks every merged fact against the text. Standard library only."""
import library
import collections, concurrent.futures as cf, json, os, re, secrets, threading, time, urllib.request, urllib.error
API = "https://openrouter.ai/api/v1/"; KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
DIR = os.environ.get("DATA_DIR", "/data") + "/reads"; TEXT = os.environ.get("DATA_DIR", "/data") + "/site/prompts"; os.makedirs(DIR, exist_ok=True)
JOBS = {}; LOCK = threading.Lock(); LIST = [0, []]; ID = re.compile(r"[a-z0-9._-]{1,60}/[A-Za-z0-9._:-]{1,100}")
def norm(s): return re.sub(r"\s+", " ", s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"').replace("\u2014", "-").replace("\u2013", "-")).strip().lower()
def obj(**p): return {"type": "object", "additionalProperties": False, "required": list(p), "properties": p}
S = {"type": "string"}
def arr(x): return {"type": "array", "items": x}
def enum(*v): return {"type": "string", "enum": list(v)}
FIND = """You build an illustration reference from a novel. Go through the chapter paragraph by paragraph and list EVERY statement the text makes about what a named character looks like, both lasting and momentary. Categories:
- appearance: lasting looks: face, hair, eyes, build, height, skin, marks.
- wardrobe: anything worn, put on, taken off, carried, held or strapped on, including badges, packs and weapons, even in passing.
- condition: the physical state right now: injuries, blood, bandages, dirt, soaked or torn clothes, visible exhaustion, visible powers.
- age: stated or shown age.
- demeanor: habitual posture, expression or manner (not a passing smile).
- change: a lasting alteration to looks that happens here.
One entry per statement. character: the fullest name used for them in this chapter; resolve pronouns and titles to the right person. paragraph: the id of the paragraph. quote: copied word for word from that paragraph, at most 30 words. value: a short plain restatement. Never infer, never use knowledge from outside this text. Skip animals, objects and people with no name."""
FIND_S = obj(entries=arr(obj(character=S, category=enum("appearance", "wardrobe", "condition", "age", "demeanor", "change"), value=S, paragraph=S, quote=S)))
CHECK = """You check statements extracted from a novel for an illustrator. For each numbered statement judge verdict: good = the text says this about THIS character and an artist could draw it or would need it to draw them; fleeting = a passing gesture, glance, expression, movement or pose that leaves no mark on their looks (injuries, blood, dirt, torn clothes and what is worn or carried are never fleeting); wrong_character = it is about someone else; unsupported = the text does not say this, or it is a metaphor, hypothetical, negated, a plan or a dream taken as real; not_visual = true but nothing an artist could see. Be strict. Return every number once."""
CHECK_S = obj(verdicts=arr(obj(n={"type": "integer"}, verdict=enum("good", "fleeting", "wrong_character", "unsupported", "not_visual"))))
class Bad(ValueError): pass
def fit(schema, v):
    """The answer held to the shape that was asked for. Some models leave a field out now and then: a list just loses that
    entry; anything else, or a list that is mostly broken, is no answer at all (Bad)."""
    t = schema.get("type")
    if t == "object":
        if not isinstance(v, dict) or any(k not in v for k in schema.get("required", [])): raise Bad("a field is missing")
        return {k: fit(schema["properties"][k], x) for k, x in v.items() if k in schema.get("properties", {})}
    if t == "array":
        if not isinstance(v, list): raise Bad("not a list")
        out = []
        for x in v:
            try: out.append(fit(schema["items"], x))
            except Bad: pass
        if len(out) * 2 < len(v): raise Bad("most of the list is broken")
        return out
    if t == "string":
        if isinstance(v, (int, float)) and not isinstance(v, bool): v = str(v)
        if not isinstance(v, str) or v not in schema.get("enum", [v]): raise Bad("not one of the choices")
    if t == "integer":
        if isinstance(v, str) and v.strip().lstrip("-").isdigit(): v = int(v)
        if isinstance(v, float) and v == int(v): v = int(v)
        if not isinstance(v, int) or isinstance(v, bool): raise Bad("not a number")
    return v
def ask(model, system, user, schema, tick=None):
    body = {"model": model, "stream": True, "usage": {"include": True}, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], "response_format": {"type": "json_schema", "json_schema": {"name": "out", "strict": True, "schema": schema}}, "reasoning": {"effort": "low"}, "provider": {"require_parameters": True}}
    r = urllib.request.urlopen(urllib.request.Request(API + "chat/completions", data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json", "X-Title": "Tapestry"}), timeout=120)
    text = ""; use = {}; end = time.time() + 420
    for line in r:
        if time.time() > end: raise TimeoutError("took too long")
        if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]": continue
        d = json.loads(line[6:]); use = d.get("usage") or use
        if d.get("error"): raise RuntimeError(str(d["error"].get("message"))[:160])
        for c in d.get("choices") or []:
            t = (c.get("delta") or {}).get("content")
            if t: text += t; tick and tick(text)
    if "{" not in text: raise RuntimeError("no answer came back")
    return fit(schema, json.loads(text[text.index("{"):text.rindex("}") + 1])), use
def words(s): return set(re.findall(r"[a-z0-9']+", norm(s))) - set("the a an of his her he she it was were is and in on to with had at from as".split())
GROUP = {"appearance": "body", "change": "body", "condition": "body", "wardrobe": "wear", "age": "age", "demeanor": "dem"}
def read(job, m, P, label):
    t0 = time.time(); m["state"] = "thinking"
    def tick(t): m["state"] = "writing"; m["seen"] = t.count('"quote"')
    for go in (1, 2):
        try:
            d, u = ask(m["id"], FIND, label + "\n\n" + "\n".join(f"[{k}] {v}" for k, v in P.items()), FIND_S, tick); keep = []
            for e in d["entries"]:
                p = str(e["paragraph"]).strip("[]"); q = norm(e["quote"]).strip(' "')
                if q and q in norm(P.get(p, "")) and len(q.split()) <= 40: keep.append({**e, "paragraph": p})
            m.update(state="done", seen=len(d["entries"]), kept=len(keep), dropped=len(d["entries"]) - len(keep), secs=round(time.time() - t0, 1), tokens=(u.get("prompt_tokens") or 0) + (u.get("completion_tokens") or 0), usd=u.get("cost")); return keep
        except Exception as x:
            why = f"OpenRouter answered {x.code}" if isinstance(x, urllib.error.HTTPError) else str(x)[:120] or type(x).__name__; m.update(state="thinking", seen=0)
            if isinstance(x, urllib.error.HTTPError) and x.code in (400, 401, 402, 403, 404): break
    m.update(state="failed", error=why, secs=round(time.time() - t0, 1)); return []
def merge(found, names):
    def who(n):
        w = [x for x in re.findall(r"[A-Za-z'-]+", n) if x.lower() not in ("elder", "young", "the", "first", "lord", "lady", "queen", "king", "mr", "mrs", "miss", "dr", "sir")]
        return (w[-1] if w else n).lower()
    F = []; by = collections.defaultdict(list)
    for i, E in enumerate(found):
        for e in E:
            k = (e["paragraph"], who(e["character"]), GROUP[e["category"]]); q = words(e["quote"]); v = words(e["value"]); names[who(e["character"])][e["character"]] += 1
            for f in by[k]:
                n = min(len(q), len(f["_q"])) or 1; o = len(q & f["_q"])
                if o >= .5 * n and (v & f["_v"] or o >= .8 * n):
                    if i not in f["by"]: f["by"].append(i)
                    break
            else:
                f = {"who": who(e["character"]), "cat": e["category"], "value": e["value"], "quote": e["quote"], "p": e["paragraph"], "by": [i], "_q": q, "_v": v}; by[k].append(f); F.append(f)
    for f in F: del f["_q"], f["_v"]
    return sorted(F, key=lambda f: f["p"])
def run(job, P, label):
    try:
        t0 = time.time()
        with cf.ThreadPoolExecutor(len(job["models"])) as e: found = list(e.map(lambda m: read(job, m, P, label), job["models"]))
        job["state"] = "merging"; names = collections.defaultdict(collections.Counter); F = merge(found, names)
        for f in F: f["who"] = max(names[f["who"]].items(), key=lambda x: (x[1], len(x[0])))[0]
        job["facts"] = F
        if not F and all(m["state"] == "failed" for m in job["models"]): job.update(state="failed", error="None of the models answered: " + (job["models"][0].get("error") or "no reason given"), secs=round(time.time() - t0, 1)); return
        if not F: job.update(state="done", secs=round(time.time() - t0, 1)); return   # some chapters describe nobody
        job["state"] = "checking"; ids = list(P); pos = {p: i for i, p in enumerate(ids)}; t1 = time.time(); J = job["judge"]; J["usd"] = 0; J["tokens"] = 0
        def grade(ix, again=True):
            seen = sorted({q for i in ix for q in ids[max(0, pos[F[i]["p"]] - 2):pos[F[i]["p"]] + 1]}, key=pos.get)
            try: d, u = ask(J["id"], CHECK, "TEXT\n" + "\n".join(f"[{q}] {P[q]}" for q in seen) + "\n\nSTATEMENTS\n" + "\n".join(f'{i}. {F[i]["who"]} | {F[i]["cat"]} | {F[i]["value"]} | [{F[i]["p"]}] "{F[i]["quote"]}"' for i in ix), CHECK_S)
            except Exception: return grade(ix, False) if again else None
            with LOCK: J["usd"] += u.get("cost") or 0; J["tokens"] += (u.get("prompt_tokens") or 0) + (u.get("completion_tokens") or 0)
            for v in d["verdicts"]:
                if v["n"] in ix: F[v["n"]]["verdict"] = v["verdict"]
            left = [i for i in ix if "verdict" not in F[i]]
            if left and again: grade(left, False)
        with cf.ThreadPoolExecutor(8) as e: list(e.map(grade, [list(range(i, min(i + 30, len(F)))) for i in range(0, len(F), 30)]))
        J["secs"] = round(time.time() - t1, 1); job.update(state="done", secs=round(time.time() - t0, 1))
    except Exception as x: print("read", job["id"], repr(x)[:200], flush=True); job.update(state="failed", error="Something went wrong while combining the answers. Try again.")
    finally:
        with open(f"{DIR}/{job['id']}.json", "w") as f: json.dump(job, f)
QF = os.path.dirname(DIR) + "/queue.json"; CV = threading.Condition(); Q = {"items": [], "count": {}, "paused": {}}; LAST = {}; ROW = {}; LANES = int(os.environ.get("READ_LANES", "4")); CREW = {}; CLOSING = threading.Event()   # set when this process has been told to stop
def under_way(): return sum(x["state"] == "reading" for x in Q["items"])
def index():
    """The newest finished reading of every chapter, so the page can show what's been read."""
    L = {}
    for f in os.listdir(DIR):
        try: j = json.load(open(f"{DIR}/{f}"))
        except Exception: continue
        note(j, L)
    LAST.clear(); LAST.update(L)
def note(j, L):
    k = (j["project"], str(j["book"]), j["chapter"]); o = L.get(k, {})
    if j["state"] == "done":
        if j["at"] >= o.get("at", ""): L[k] = {"run": j["id"], "at": j["at"], "kept": sum(f.get("verdict") == "good" for f in j["facts"])}
    elif not o.get("run"): L[k] = {"failed": j.get("error") or "It didn't finish."}
def save():
    with open(QF + ".tmp", "w") as f: json.dump(Q, f)
    os.replace(QF + ".tmp", QF)
def active(project): return any(x["project"] == project for x in Q["items"])
def add(r):
    """Puts chapters in the queue. -> (code, answer)"""
    if not KEY: return 503, "Reading isn't set up here."
    project = str(r.get("project") or ""); ms = list(dict.fromkeys(str(m) for m in r.get("models") or [])); judge = str(r.get("judge") or "openai/gpt-6.2-sol"); d = library.reading(project)
    if not d or not all(ID.fullmatch(m) for m in ms + [judge]): return 400, "Pick at least one chapter and one model."
    if not 1 <= len(ms) <= 12: return 400, "Pick between 1 and 12 models."
    have = {(b, c["id"]) for b, C in d["chapters"].items() for c in C}; W = [w for w in dict.fromkeys((str(b), str(c)) for b, c in r.get("picks") or []) if w in have]
    if not W: return 400, "Pick at least one chapter."
    with CV:
        if not active(project): Q["count"][project] = {"total": 0, "done": 0, "failed": 0}
        now = {(x["book"], x["chapter"]) for x in Q["items"] if x["project"] == project}; new = [{"id": secrets.token_hex(6), "project": project, "book": b, "chapter": c, "models": ms, "judge": judge, "state": "waiting"} for b, c in W if (b, c) not in now]
        Q["count"][project]["total"] += len(new); Q["items"] = new + Q["items"] if len(new) == 1 else Q["items"] + new; Q["paused"].pop(project, None); ROW[project] = 0; T = Q.setdefault("then", []); T.append(project) if r.get("then") and project not in T else T.remove(project) if not r.get("then") and project in T else None; save(); crew(project)
    return 202, {"added": len(new), "already": len(W) - len(new)}
def stop(project):
    """Drops everything still waiting. Chapters being read right now finish."""
    with CV:
        n = len(Q["items"]); Q["items"] = [x for x in Q["items"] if x["project"] != project or x["state"] == "reading"]; n -= len(Q["items"])
        if project in Q["count"]: Q["count"][project]["total"] -= n
        if project in Q.get("then", []): Q["then"].remove(project)
        save()
    return 200, {"dropped": n}
def resume(project):
    with CV: Q["paused"].pop(project, None); ROW[project] = 0; save(); crew(project)
    return 200, {"ok": 1}
def queue(project):
    with CV:
        L = {}
        for (p, b, c), v in LAST.items():
            if p == project: L.setdefault(b, {})[c] = v
        return {"items": [{k: x.get(k) for k in ("book", "chapter", "state", "run")} for x in Q["items"] if x["project"] == project], "count": Q["count"].get(project), "paused": Q["paused"].get(project, ""), "then": project in Q.get("then", []), "last": L}
def crew(project):
    """Every project has its own readers, so one never waits for another. Call with CV held."""
    w = sum(x["project"] == project and x["state"] == "waiting" for x in Q["items"])
    for _ in range(min(w, LANES - CREW.get(project, 0))): CREW[project] = CREW.get(project, 0) + 1; threading.Thread(target=worker, args=(project,), daemon=True).start()
def worker(project):
    """One of a project's readers: takes its next waiting chapter until there are none, then goes."""
    while True:
        with CV:
            x = None if CLOSING.is_set() or project in Q["paused"] else next((x for x in Q["items"] if x["project"] == project and x["state"] == "waiting"), None)
            if x is None: CREW[project] -= 1; return
            x["state"] = "reading"; save()
        job = {"id": secrets.token_hex(6), "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "t": time.time(), "project": x["project"], "book": x["book"], "chapter": x["chapter"], "state": "reading", "models": [], "judge": {"id": x["judge"]}, "facts": []}; provider = False
        try:
            C = library.text(x["project"], x["book"])[x["chapter"]]
            try: have = {m["id"]: m for m in models()}
            except Exception: have = {}
            n = sum(len(p.split()) for p in C["paragraphs"].values()); job["models"] = [{"id": m, "state": "waiting", "seen": 0} for m in x["models"] if m not in have or fits(have[m], n)]
            if not job["models"]: job.update(state="failed", error="The chapter is too long for every chosen model."); json.dump(job, open(f"{DIR}/{job['id']}.json", "w"))
            else: JOBS[job["id"]] = job; x["run"] = job["id"]; run(job, C["paragraphs"], C["label"]); provider = all(m["state"] == "failed" for m in job["models"])
        except Exception as e: print("queue", x["project"], x["book"], x["chapter"], repr(e)[:200], flush=True); job.update(state="failed", error="That chapter couldn't be loaded.")
        with CV:
            JOBS.pop(job["id"], None); note(job, LAST); Q["items"] = [y for y in Q["items"] if y["id"] != x["id"]]; c = Q["count"].get(x["project"])
            if c: c["done" if job["state"] == "done" else "failed"] += 1
            ROW[project] = ROW.get(project, 0) + 1 if provider else 0
            if ROW[project] >= 4 and active(project) and project not in Q["paused"]: Q["paused"][project] = "Four chapters in a row got no answer from any model: " + (job["models"][0].get("error") or "no reason given")
            go = x["project"] in Q.get("then", []) and not active(x["project"])
            if go: Q["then"].remove(x["project"])
            # each finished book refreshes the tabs while the rest is still being read
            part = not go and x["project"] in Q.get("then", []) and not any(y["project"] == x["project"] and y["book"] == x["book"] for y in Q["items"])
            save(); CV.notify_all()
        if go or part: import builder; builder.start(x["project"], True)
def forget(project):
    """Clears a deleted project's readings."""
    for f in os.listdir(DIR):
        try:
            if json.load(open(f"{DIR}/{f}"))["project"] == project: os.remove(f"{DIR}/{f}")
        except Exception: pass
    index()
def begin():
    index()
    try: Q.update(json.load(open(QF)))
    except Exception: pass
    if not isinstance(Q["paused"], dict): Q["paused"] = {x["project"]: Q["paused"] for x in Q["items"]} if Q["paused"] else {}   # written before each project had its own readers
    for x in Q["items"]: x["state"] = "waiting"; x.pop("run", None)
    with CV: [crew(p) for p in dict.fromkeys(x["project"] for x in Q["items"])]
def get(i):
    if i in JOBS: return {**JOBS[i], "now": time.time()}
    try: return json.load(open(f"{DIR}/{i}.json"))
    except Exception: return None
def recent(project):
    L = [j for j in JOBS.values()]; have = {j["id"] for j in L}
    for f in sorted(os.listdir(DIR), key=lambda f: -os.path.getmtime(f"{DIR}/{f}"))[:30]:
        if f[:-5] not in have:
            try: L.append(json.load(open(f"{DIR}/{f}")))
            except Exception: pass
    return [{"id": j["id"], "book": j["book"], "chapter": j["chapter"], "models": len(j["models"]), "state": j["state"], "kept": sum(f.get("verdict") == "good" for f in j["facts"]), "at": j["at"]} for j in sorted(L, key=lambda j: j["at"], reverse=True) if j["project"] == project][:12]
def renumber(project, to):
    """Keeps saved runs pointing at the right book after books are moved, removed or split. `to` maps a book, or is asked (book, chapter)."""
    for f in os.listdir(DIR):
        try: j = json.load(open(f"{DIR}/{f}"))
        except Exception: continue
        if j["project"] == project and (callable(to) or j["book"] in to):
            b = to(j["book"], j["chapter"]) if callable(to) else to[j["book"]]; JOBS.pop(j["id"], None)
            if b is None: os.remove(f"{DIR}/{f}")
            elif b != j["book"]: j["book"] = b; json.dump(j, open(f"{DIR}/{f}", "w"))
    index()
def limits(m):
    """What OpenRouter publishes: room for text, room for the answer, and whether it thinks first."""
    t = m.get("top_provider") or {}; g = m.get("reasoning") or {}; ctx = min(x for x in (m.get("context_length"), t.get("context_length"), 10**9) if x)
    return {"ctx": ctx, "out": min(t.get("max_completion_tokens") or ctx, ctx), "think": bool(g.get("mandatory") or g.get("default_enabled"))}
def price(m, read, check):
    """Dollars per 1,000 words read, and checked. Real spending where there is some, else the listed price times a typical answer (measured: 1.6 tokens in and 2.4 out a word to read, 2.4 and 0.45 to check)."""
    p = m.get("pricing") or {}
    try: a, b = float(p["prompt"]), float(p["completion"])
    except (KeyError, TypeError, ValueError): a = b = -1
    est = lambda i, o: round(1000 * (i * a + o * b), 6) if min(a, b) >= 0 else None
    return {"read": round(read[m["id"]], 6) if m["id"] in read else est(1.6, 2.4), "check": round(check[m["id"]], 6) if m["id"] in check else est(2.4, .45), "real": m["id"] in read}
def fits(m, words):
    """Whether a chapter fits. Measured on real runs: 1.45 tokens in per word; answers near 1 per word, plus thinking. The page has the same sum."""
    need = 1.2 * words + 1000 + (1.5 * words + 8000 if m["think"] else 0); return m["out"] >= need and m["ctx"] >= 1.5 * words + 500 + need
def spent():
    """What readings really cost here, in dollars per 1,000 words: {model: rate}, and {judge: rate}. Only where there are three or more."""
    W = {}; M = collections.defaultdict(lambda: [0, 0, 0]); C = collections.defaultdict(lambda: [0, 0, 0])
    for f in os.listdir(DIR):
        try:
            j = json.load(open(f"{DIR}/{f}")); k = (j["project"], j["book"])
            if j["state"] != "done": continue
            if k not in W: W[k] = {c: sum(len(p.split()) for p in x["paragraphs"].values()) for c, x in (library.text(*k) or {}).items()}
            n = W[k][j["chapter"]]
            for T, L in ((M, [m for m in j["models"] if m["state"] == "done"]), (C, [j["judge"]])):
                for m in L:
                    if m.get("usd"): x = T[m["id"]]; x[0] += 1; x[1] += n; x[2] += m["usd"]
        except Exception: continue
    return [{i: x[2] / x[1] * 1000 for i, x in T.items() if x[0] >= 3 and x[1]} for T in (M, C)]
def models():
    if time.time() - LIST[0] > 3600:
        d = json.load(urllib.request.urlopen(API + "models", timeout=30))["data"]
        S = spent(); LIST[:] = [time.time(), sorted([{"id": m["id"], "name": m["name"], **limits(m), **price(m, *S)} for m in d if "structured_outputs" in (m.get("supported_parameters") or []) and "text" in m["architecture"]["output_modalities"] and not re.search(r"^~|:", m["id"])], key=lambda m: m["name"])]
    return LIST[1]
