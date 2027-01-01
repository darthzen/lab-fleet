"""Styles someone adds on the page: a name, a few words and some example pictures. A model that can
see the examples writes the style guide, a sample is drawn from it, and the sample is checked
against the examples and the guide corrected once. They live in /data/styles.json and are laid over
the built-in ones whenever styles are read, so every project can use them. Nothing is ever deleted:
a removed style is only hidden, and a project already using it keeps it."""
import base64, json, os, re, secrets, threading, time, urllib.request
import library, reader
from reader import API, KEY, fit, obj, S
B = {"type": "boolean"}; F = os.environ.get("DATA_DIR", "/data") + "/styles.json"; LOCK = threading.RLock(); EYES = ("anthropic/claude-sonnet-5.6", "openai/gpt-6.1-terra"); GROUP = "Your styles"
PAINT = SHOT = None   # the server's ways to draw a picture and to find a stored one
RULES = """words: the style guide, 250 to 450 words. Start with `MEDIUM, MOST IMPORTANT:` and say what the picture is made of and how it is made, then what it must not be mistaken for (`NOT ...`). Then short titled parts for what matters in this style, such as LINE, COLOUR, LIGHT, PEOPLE, BACKGROUND, STAGING: concrete things a hand would do, real colours, and how faces, cloth, hair and places are handled. Be specific enough that two illustrators would make matching pictures, and general enough to fit any scene in any book.
Describe method only. Never name an artist, film, show, game, studio, brand or character; if the person names one, put what it looks like into words. Never carry over the particular people, places, objects, captions or compositions in the examples. If the examples show nudity or sex, take only the technique.
End with: Everyone is fully dressed in the clothes of the book's own world. Ages are true to the description. No text, logos, signature or watermark, and no existing characters.
plain: only if this style makes people glamorous or alluring, the whole guide again without that, for pictures of young people. Otherwise an empty string."""
WRITE = """You write the style guide an AI illustrator follows for every picture in a book. You get a person's name for a style, their own words about it, and perhaps example pictures of it. Where there are examples, work out how they were made and match that closely; their words say what to keep, change or stress. With no examples, build the style their words ask for.
""" + RULES + """
line: one plain sentence under 20 words for the style's card.
sample: 50 to 90 words describing one scene that shows this style at its best, with one or two invented adults (give age, hair and ordinary full clothing), a place and something happening. Nothing taken from the examples and no known character."""
WRITE_S = obj(words=S, plain=S, line=S, sample=S)
CHECK = """You compare a test picture with the look it was meant to have. First come the example pictures, then, last, the test picture drawn from the style guide below. Judge only how it is made: medium, line, colour, light, how faces and cloth are handled, backgrounds, framing. Ignore what it shows.
close: true if someone would say the test picture belongs with the examples. differs: under 40 words on what is off, or an empty string.
Then give the guide again, corrected so the next picture comes closer: state the missing qualities first and plainly, and forbid what went wrong. If it is already close, give it back unchanged.
""" + RULES
CHECK_S = obj(close=B, differs=S, words=S, plain=S)
def mine(): return library.load(F, {})
def put(k, **v):
    with LOCK:
        L = mine()
        if k in L: L[k].update(v); library.dump(F, L)
def card(x): return {"key": x["key"], "name": x["name"], "line": x["line"] or x["note"][:160], "group": GROUP, "own": True, **{k: x.get(k) for k in ("state", "error", "pic", "note", "refs", "words", "step", "at")}, **({"hidden": True} if x.get("gone") else {})}
def lay(path, base):
    """The built-in styles with the added ones over them. `base` is never changed."""
    L = sorted(mine().values(), key=lambda x: -x["made"])
    if path.startswith("data/"): return [card(x) for x in L] + list(base)
    out = dict(base)
    for x in L:
        if x["words"]: out[x["key"]] = x["words"]
        if x["words"] and x.get("plain"): out[x["key"] + "~plain"] = x["plain"]
    return out
def talk(system, text, pics, schema):
    err = "no answer"
    for m in (EYES[0], EYES[0], EYES[1]):
        c = [{"type": "text", "text": text}] + [{"type": "image_url", "image_url": {"url": f"data:image/{'png' if f.endswith('.png') else 'webp' if f.endswith('.webp') else 'jpeg'};base64,{base64.b64encode(open(f, 'rb').read()).decode()}"}} for f in pics]
        try:
            q = urllib.request.Request(API + "chat/completions", data=json.dumps({"model": m, "messages": [{"role": "system", "content": system}, {"role": "user", "content": c}], "response_format": {"type": "json_schema", "json_schema": {"name": "out", "strict": True, "schema": schema}}, "provider": {"require_parameters": True}}).encode(), headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json", "X-Title": "Tapestry"})
            t = json.load(urllib.request.urlopen(q, timeout=300))["choices"][0]["message"]["content"]; return fit(schema, json.loads(t[t.index("{"):t.rindex("}") + 1]))
        except Exception as e: err = str(e)[:120] or type(e).__name__; print("style", m, repr(e)[:200], flush=True); time.sleep(3)
    raise RuntimeError(err)
def sample(words, scene): return PAINT(f"Create one finished book illustration.\n\nART STYLE, MOST IMPORTANT: {words}\n\nSCENE: {scene}\n\nIf the style limits colour or detail, the style wins. No text, lettering, signature or seal.", "3:2")
def work(k, run):
    """Writes the guide, draws the sample, and with examples to compare against corrects both once."""
    x = mine().get(k); ours = lambda: mine().get(k, {}).get("run") == run   # a later edit takes over
    try:
        pics = [f for f in map(SHOT, x["refs"]) if f]; words, plain, line, scene = x["words"], x.get("plain", ""), x["line"], x.get("scene", "")
        if not x.get("fixed"):
            put(k, step="Studying it and writing the style" if pics else "Writing the style"); r = talk(WRITE, f"NAME: {x['name']}\nTHEIR WORDS: {x['note'] or 'none, go by the pictures'}\nEXAMPLE PICTURES: {len(pics)}", pics, WRITE_S); words, plain, line, scene = (r[i].strip() for i in ("words", "plain", "line", "sample"))
            if not ours(): return
        put(k, step="Drawing a sample"); pic = sample(words, scene)
        if not ours(): return
        if pics and not x.get("fixed"):
            put(k, step="Comparing the sample with your pictures", words=words, plain=plain, line=line, scene=scene, pic=pic)
            try:
                c = talk(CHECK, f"STYLE GUIDE\n{words}\n\nPLAIN VERSION\n{plain or 'none'}\n\nEXAMPLE PICTURES: {len(pics)}, then 1 test picture", pics + [SHOT(pic)], CHECK_S); print("style", k, "close" if c["close"] else "corrected: " + c["differs"], flush=True)
                if not c["close"] and len(c["words"].split()) > 80:
                    if not ours(): return
                    put(k, step="Correcting it and drawing again"); w = c["words"].strip(); pic = sample(w, scene); words, plain = w, c["plain"].strip()
            except RuntimeError as e: print("style", k, "kept the first version", e, flush=True)
        if ours(): put(k, words=words, plain=plain, line=line, scene=scene, pic=pic, state="ready", step="", error="", at=time.time())
    except Exception as e:
        print("style", k, repr(e)[:300], flush=True)
        if ours(): put(k, state="failed", step="", error="The style couldn't be finished. Try it again.")
def go(k):
    run = secrets.token_hex(4); put(k, state="making", error="", run=run); threading.Thread(target=work, args=(k, run), daemon=True).start()
def tidy(r):
    name = " ".join(str(r.get("name") or "").split())[:60]; note = str(r.get("note") or "").strip()[:3000]; refs = [str(i) for i in r.get("refs") or [] if re.fullmatch(r"[0-9a-f]{32}", str(i)) and SHOT(str(i))][:8]; return name, note, refs
def add(r):
    """-> (code, answer)"""
    if not KEY: return 503, "Making styles isn't set up here."
    name, note, refs = tidy(r)
    if not name: return 400, "Give the style a name first."
    if not note and not refs: return 400, "Describe the look, or add a picture or two that show it."
    with LOCK:
        L = mine()
        if any(x["name"].lower() == name.lower() and not x.get("gone") for x in L.values()): return 409, f"You already have a style called {name}."
        k = f"us-{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')[:30] or 'style'}-{secrets.token_hex(3)}"; L[k] = {"key": k, "name": name, "note": note, "refs": refs, "words": "", "plain": "", "line": "", "scene": "", "pic": "", "state": "making", "error": "", "step": "", "made": time.time(), "at": time.time()}; library.dump(F, L)
    go(k); return 202, {"key": k}
def change(k, r):
    """A new name alone is only a rename. New words or examples write the guide again. An edited guide is used exactly as typed."""
    name, note, refs = tidy(r); x = mine().get(k)
    if not x: return 404, "That style isn't here any more."
    if not name: return 400, "Give the style a name first."
    words = str(r.get("words") or "").strip()[:8000]; typed = bool(words) and words != x["words"]; same = note == x["note"] and refs == x["refs"] and not typed and not r.get("again")
    if not note and not refs and not words: return 400, "Describe the look, or add a picture or two that show it."
    put(k, name=name, note=note, refs=refs, **({} if same else {"fixed": typed, **({"words": words} if typed else {})}))
    if not same: go(k)
    return 202, {"key": k, "drawing": not same}
def remove(k):
    if k not in mine(): return 404, "Only styles you added can be removed."
    put(k, gone=True); return 200, {"ok": 1}
def begin(paint, shot):
    global PAINT, SHOT
    PAINT, SHOT = paint, shot; [go(k) for k, x in mine().items() if x["state"] == "making"]   # a restart starts an unfinished one again
