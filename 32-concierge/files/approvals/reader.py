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
    return json.loads(text[text.index("{"):text.rindex("}") + 1]), use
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
        if not F: job.update(state="failed", error="None of the models returned anything usable.", secs=round(time.time() - t0, 1)); return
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
def start(r):
    """Returns (code, answer)."""
    if not KEY: return 503, "Reading isn't set up here."
    project, book, ch = (str(r.get(k) or "") for k in ("project", "book", "chapter")); ms = list(dict.fromkeys(str(m) for m in r.get("models") or [])); judge = str(r.get("judge") or "openai/gpt-6.2-sol")
    if not (re.fullmatch(r"[a-z0-9-]{1,60}", project) and re.fullmatch(r"\d{1,2}", book)) or not all(ID.fullmatch(m) for m in ms + [judge]): return 400, "Pick a chapter and at least one model."
    if not 1 <= len(ms) <= 12: return 400, "Pick between 1 and 12 models."
    try: C = library.text(project, book)[ch]
    except Exception: return 400, "That chapter isn't loaded."
    try: have = {m["id"]: m for m in models()}
    except Exception: have = {}
    n = sum(len(x.split()) for x in C["paragraphs"].values()); bad = [have[m]["name"] for m in ms if m in have and not fits(have[m], n)]
    if bad: return 400, f"That chapter is too long for {', '.join(bad)}."
    with LOCK:
        if sum(j["state"] not in ("done", "failed") for j in JOBS.values()) >= 2: return 409, "Two readings are already running. Wait for one to finish."
        job = {"id": secrets.token_hex(6), "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "t": time.time(), "project": project, "book": book, "chapter": ch, "state": "reading", "models": [{"id": m, "state": "waiting", "seen": 0} for m in ms], "judge": {"id": judge}, "facts": []}; JOBS[job["id"]] = job
    threading.Thread(target=run, args=(job, C["paragraphs"], C["label"]), daemon=True).start(); return 202, {"id": job["id"]}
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
    """Keeps saved runs pointing at the right book after books are moved or removed."""
    for f in os.listdir(DIR):
        try: j = json.load(open(f"{DIR}/{f}"))
        except Exception: continue
        if j["project"] == project and j["book"] in to:
            b = to[j["book"]]; JOBS.pop(j["id"], None)
            if b is None: os.remove(f"{DIR}/{f}")
            elif b != j["book"]: j["book"] = b; json.dump(j, open(f"{DIR}/{f}", "w"))
def limits(m):
    """What OpenRouter publishes: room for text, room for the answer, and whether it thinks first."""
    t = m.get("top_provider") or {}; g = m.get("reasoning") or {}; ctx = min(x for x in (m.get("context_length"), t.get("context_length"), 10**9) if x)
    return {"ctx": ctx, "out": min(t.get("max_completion_tokens") or ctx, ctx), "think": bool(g.get("mandatory") or g.get("default_enabled"))}
def fits(m, words):
    """Whether a chapter fits. Measured on real runs: 1.45 tokens in per word; answers near 1 per word, plus thinking. The page has the same sum."""
    need = 1.2 * words + 1000 + (1.5 * words + 8000 if m["think"] else 0); return m["out"] >= need and m["ctx"] >= 1.5 * words + 500 + need
def models():
    if time.time() - LIST[0] > 3600:
        d = json.load(urllib.request.urlopen(API + "models", timeout=30))["data"]
        LIST[:] = [time.time(), sorted([{"id": m["id"], "name": m["name"], **limits(m)} for m in d if "structured_outputs" in (m.get("supported_parameters") or []) and "text" in m["architecture"]["output_modalities"] and not re.search(r"^~|:", m["id"])], key=lambda m: m["name"])]
    return LIST[1]
