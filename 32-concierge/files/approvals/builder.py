"""Turns a project's read chapters into its tabs: characters, locations, key objects, scenes,
outfits and a suggested style. The rules are the ones settled on Cradle (tools-v2: cast, tier,
timeline, places, scene_moments, outfits, scene_keys, tone). Every model answer is kept on
disk by its question, so a restart or a second build only asks what is new."""
import collections, concurrent.futures as cf, hashlib, json, os, re, shutil, threading, time, urllib.error, urllib.request
import library, reader
from reader import API, KEY, Bad, arr, enum, fit, norm, obj, S
D = os.environ.get("DATA_DIR", "/data"); OUT = D + "/built"; WORK = D + "/build"; N = {"type": "integer"}; B = {"type": "boolean"}
WRITER = ("openai/gpt-6.1-terra", "anthropic/claude-sonnet-5.6"); JUDGE = ("openai/gpt-6.2-sol", "anthropic/claude-sonnet-5.6"); TONE = ("anthropic/claude-sonnet-5.6", "openai/gpt-6.1-terra"); FIND = ("deepseek/deepseek-v4.1-flash-1214", "z-ai/glm-5.3-flash")
RUN = {}; CV = threading.Condition()
for x in (OUT, WORK): os.makedirs(x, exist_ok=True)
STEPS = [("cast", "Working out who is who"), ("scenes", "Splitting chapters into scenes"), ("looks", "Tracking what everyone looks like"), ("places", "Finding places and key objects"), ("moments", "Choosing the moment to draw in each scene"), ("outfits", "Working out outfits"), ("parts", "Finding the places inside each location"), ("facts", "Collecting every description of each place and object"), ("keys", "Picking the scenes that matter most"), ("style", "Reading the tone and suggesting a style"), ("about", "Writing who each character is"), ("ages", "Settling how old to draw everyone"), ("hair", "Finishing each outfit, from hair to shoes"), ("when", "Finding flashbacks and time skips"), ("forms", "Following lasting changes to people's bodies")]
class Stopped(Exception): pass
def pub(pid, name, none=None): return library.load(f"{OUT}/{pid}/{name}.json", none)
def path(rel):
    """Where a page data file lives: what was built here, else what was published with the page."""
    m = re.fullmatch(r"(data|prompts)/([a-z0-9-]{1,60}?)(-scenes|-outfits|-places|-about)?\.json", rel)
    if m: f = f"{OUT}/{m.group(2)}/{'full' if m.group(1) == 'prompts' and m.group(3) else {None: 'items', '-scenes': 'scenes', '-outfits': 'outfits', '-places': 'places', '-about': 'about'}[m.group(3)]}.json"; f = f if m.group(1) == "data" or m.group(3) else ""; return f if f and os.path.exists(f) else f"{library.SITE}/{rel}"
    return f"{library.SITE}/{rel}"
def meta(pid): return pub(pid, "meta", {})
def slug(s): return re.sub(r"[^a-z0-9]+", "-", norm(s)).strip("-")[:60] or "x"
class Job:
    def __init__(j, pid): j.pid = pid; j.dir = f"{WORK}/{pid}"; j.cache = j.dir + "/cache"; os.makedirs(j.cache, exist_ok=True); j.stop = False; j.usd = 0; j.bad = collections.Counter(); j.lock = threading.Lock(); j.st = {"state": "waiting", "steps": {}, "step": "", "error": "", "at": time.time(), "notes": []}; j.pool = cf.ThreadPoolExecutor(16)
    def step(j, k, total): j.st["step"] = k; j.st["steps"][k] = [0, total]; j.save()
    def tick(j): j.lock.acquire(); j.st["steps"][j.st["step"]][0] += 1; j.lock.release()
    def save(j): library.dump(j.dir + "/status.json", j.st)
    def ask(j, models, system, user, schema, effort="low", hint=""):
        """One question, answered from disk if it was asked before. `hint` never changes which answer is reused."""
        if j.stop: raise Stopped()
        f = f"{j.cache}/{hashlib.sha256(json.dumps([models[0], system, user, schema, effort], sort_keys=True).encode()).hexdigest()[:40]}.json"; got = library.load(f)
        if got is not None:
            try: return fit(schema, got)
            except Bad: pass   # a saved answer that is unusable is asked for again
        err = None
        for k, m in enumerate((models[0], models[0], models[-1], models[-1])):
            if j.stop: raise Stopped()
            body = {"model": m, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user + hint}], "response_format": {"type": "json_schema", "json_schema": {"name": "out", "strict": True, "schema": schema}}, "reasoning": {"effort": effort}, "usage": {"include": True}, "provider": {"require_parameters": True}}
            try:
                r = json.load(urllib.request.urlopen(urllib.request.Request(API + "chat/completions", data=json.dumps(body).encode(), headers={"Authorization": "Bearer " + KEY, "Content-Type": "application/json", "X-Title": "Tapestry"}), timeout=600)); t = r["choices"][0]["message"]["content"]; a = json.loads(t[t.index("{"):t.rindex("}") + 1])
                with j.lock: j.usd += (r.get("usage") or {}).get("cost") or 0
                a = fit(schema, a); library.dump(f, a); return a
            except urllib.error.HTTPError as e: err = f"OpenRouter answered {e.code}"; print("build", j.pid, m, e.code, e.read()[:200], flush=True)
            except Exception as e: err = str(e)[:120] or type(e).__name__; print("build", j.pid, m, repr(e)[:200], flush=True)
            time.sleep(3 * (k + 1))
        raise RuntimeError(err)
    def each(j, fn, L):
        def one(x):
            r = fn(x); j.tick(); return r
        return list(j.pool.map(one, L))
CAST = """These are character names as extracted from one novel by several readers, with statement counts, age statements and chapters. Group names that are the same person. If the person is already in KNOWN CAST use that id and name exactly; otherwise make `id` a lowercase-hyphen slug of the fullest name. `aliases`: every listed name that maps to them, exactly as listed. Do not merge different people who share a family or clan name or a title; a bare title used for one identifiable person maps to them only if the evidence shows it. `sort`: `person` for any single individual who is a character, including a named animal, spirit or other creature, and including a main character or narrator who is only ever called by a title; `kind` for a distinct people, species or type of creature whose members look alike and that has its own described look (not a job, family, army or crowd); `none` for objects, ordinary groups and passing unnamed roles. `age_class`: adult, minor or unknown, from the age statements, titles and family relations shown (parent of teenagers = adult; under eighteen, or in a child's body = minor). Every listed name appears in exactly one group."""
CAST_S = obj(people=arr(obj(id=S, name=S, aliases=arr(S), sort=enum("person", "kind", "none"), age_class=enum("adult", "minor", "unknown"))))
SCENES = """You index the scenes of a novel chapter for an illustrator. The chapter comes split at its printed breaks into blocks. Split each block further into scenes wherever the place changes, time jumps, or the text moves between reality and a vision, projection or memory shown at length; do not split for mere conversation beats or movement within one place. Give each scene as `first`, the id of its first paragraph. The first paragraph of every block must start a scene. For every scene list `present`: ids from the cast list of characters physically there and visible at any point in the scene (not people only talked about, remembered or thought of; include people watching from hiding). `others`: short labels for unnamed or unlisted people or creatures who matter. `era`: `past` if the scene happens years before the main story, `vision` if the whole scene is a dream, prophecy or simulated future, else `present`. `location`: a short place name from the text. `summary`: at most 20 words. Return scenes in text order. Use only this text."""
SCENES_S = obj(scenes=arr(obj(first=S, present=arr(S), others=arr(S), era=enum("present", "past", "vision"), location=S, summary=S)))
SLOT = ("face", "hair", "eyes", "build", "height", "skin", "marks", "body", "condition", "age", "demeanor", "clothing", "accessories", "other")
LOOKS = """You build the appearance timeline of ONE character of a novel so that any scene can be illustrated correctly. You get the character's scenes in order (id, era, whether they are present) and numbered statements from the text, each with its scene and paragraph. Merge statements about the same thing into `looks`. Rules:
- `text`: one plain phrase, only what the statements say. Keep different garments and different states of one feature as separate looks.
- Slot `condition` is for injuries, blood, dirt, soaking, exhaustion and visible effects. Merge near-duplicates hard: many statements repeat the same garment, weapon or injury. Statements marked `carried` were true when the previous book ended; keep them as looks starting in the first scene unless this book contradicts them.
- `kind`: `permanent` = true of the character at any age (eye colour, natural hair colour); `standing` = holds from its start until something replaces it (scars, a usual outfit, a carried item, build); `temporary` = holds only for certain scenes (a borrowed outfit, an injury that heals, dirt, a disguise); `past` = only true years before the main story; `vision` = seen only in a dream, prophecy or simulated future.
- `start`: the scene id where the look BEGINS. If the character already has it when first seen, or it dates from before the story, use `start_basis` `already` and the character's first present-era scene. If the text shows it happening or being put on, use `happens` and that scene. Otherwise `first_mentioned` and the scene of the first statement.
- `end`: the last scene id where it holds, or an empty string if it still holds at the end of the book. A temporary look must have an `end`; if nothing says, end it at its last mention.
- `replaces`: `key`s of looks that this one hides or overrides while it holds (a new outfit replaces the old outfit). Things worn on top or alongside replace nothing. When a temporary look ends, what it replaced comes back by itself.
- `key`: a short unique slug. `from`: statement numbers. Every statement number must be used in exactly one look. Never add knowledge from outside these statements."""
LOOKS_S = obj(looks=arr(obj(key=S, slot=enum(*SLOT), text=S, kind=enum("permanent", "standing", "temporary", "past", "vision"), start=S, start_basis=enum("already", "happens", "first_mentioned"), end=S, replaces=arr(S), **{"from": arr(N)})))
PLACES = """You catalogue places and physical objects for a book illustrator. From this chapter list (1) every distinct location where action happens or that is described visually, and (2) every distinctive physical object an illustrator must draw the same way each time (named weapons, badges, vessels, artifacts, vehicles, recurring props). Skip people, creatures, generic furniture and ordinary clothing. name: the shortest name the text itself uses. look: only what the text says it looks like, in one or two plain sentences; empty string if the text gives no look. quote: a short exact phrase (under 20 words) from the paragraph that supports it. paragraph: that paragraph's id. Never invent."""
PLACES_S = obj(items=arr(obj(kind=enum("location", "object"), name=S, look=S, quote=S, paragraph=S)))
MERGE = """You merge a book series' {k} list for an illustrator. Group names that clearly mean the same {k}; keep different ones apart, and keep a room apart from its building. id: kebab-case; if the {k} is in the KNOWN list use that id and name exactly. members: the exact listed names in the group. look: at most three plain sentences combining only the listed looks; empty if none. drop: generic for things too vague or ordinary to need a reference picture. Return only groups that total 2 or more chapters, that have a distinctive look, or that are KNOWN."""
MERGE_S = obj(entities=arr(obj(id=S, name=S, members=arr(S), look=S, drop=enum("no", "generic", "person_or_creature"))))
MOMENT = """You pick the one moment in a book scene that would make the best illustration, for an illustrator who has not read it.
title: 3 to 7 plain words naming the moment.
moment: 45 to 80 words in your own words, present tense, describing exactly what is seen in that single instant: who is where, what each is doing, expressions, the setting, time of day and light, key effects. Use the characters' names. No dialogue, thoughts, backstory or quoted text. Show danger without gore.
cast: ids of the listed characters who are visible in that moment, most important first, at most 5.
extras: unnamed people or creatures that are visible, briefly; empty string if none.
location: the id from the location list that this place is or is inside of; empty string if none fits.
objects: ids from the object list that are clearly visible and matter, at most 3."""
MOMENT_S = obj(title=S, moment=S, cast=arr(S), extras=S, location=S, objects=arr(S))
OUTFITS = """You work out the distinct outfits a character wears across a book series, for an illustrator. You get numbered clothing states, each a list of clothing facts true in some scenes, in story order.
Group the states into outfits. The same outfit when it is torn, dirty, wet, bloodied, missing a small piece or described with more or less detail is still ONE outfit. Clothes swapped for different clothes make a new outfit. A state listing leftovers of two outfits belongs to the one actually worn: prefer the most recently put on, most specific full garment. A spare outfit that is carried is not worn. States that name no real garment go in `unclear`.
For each outfit: same_as: the id of the KNOWN OUTFIT it is, else an empty string. name: 2 to 5 plain words. look: 25 to 60 words describing the whole outfit, clean and undamaged, from the facts only: garments, colours, fabric, fastenings, footwear, armor and worn badges. No body, face, hair, weapons held or feelings. states: the numbers. Every state number appears exactly once overall. Use as few outfits as the facts allow."""
OUTFITS_S = obj(outfits=arr(obj(same_as=S, name=S, look=S, states=arr(N))), unclear=arr(N))
PARTS = """You work out the distinct smaller places inside one larger place of a book series, for an illustrator who so far has only one picture of the larger place as a whole. You get the larger place, numbered scenes set there, and what the text says places in those chapters look like.
List the smaller places inside it that need a reference picture of their own because they look different from the overall view: a room, laboratory, hall, tunnel, street, courtyard, shore or habitat. Only places where two or more of the scenes happen. The same place under different wordings is ONE place. Leave out any that are on the OWN CARD list. Scenes set in the larger place in general, or somewhere outside it, belong to none.
same_as: the id of the KNOWN PLACE it is, else an empty string. name: 2 to 6 plain words, without the larger place's name. look: 25 to 60 words saying what it looks like, only from the scenes and the text facts: size, shape, materials, light, fixtures, colours. No people, creatures or events. scenes: the numbers of the scenes that happen there. No scene number appears twice. An empty list is a fine answer."""
PARTS_S = obj(places=arr(obj(same_as=S, name=S, look=S, scenes=arr(N))))
def parts(j, L, scenes, facts, known, was):
    """Places inside each location, like outfits for a character. -> {location: [{id, name, look, scenes, books}]}"""
    own = "\n".join(f"- {x['name']}" for x in L); at = collections.defaultdict(list); [at[s["location"]].append(s) for s in scenes if s.get("location")]; order = lambda s: (int(s.split("-")[1]), s)
    def one(x):
        i = x["id"]; ss = at[i]; have = known.get(i, [])
        if len(ss) < 2: return i, have
        C = {(s["book"], s["chapter"]) for s in ss}; seen = []; [seen.append(f"{f['name']}: {f['look']}") for f in facts if f["kind"] == "location" and f["look"] and (f["book"], f["ch"]) in C and f"{f['name']}: {f['look']}" not in seen]
        q = f"LARGER PLACE: {x['name']}. {x.get('look', '')}\n\nOWN CARD\n{own}\n\n" + ("KNOWN PLACES\n" + "\n".join(f"{o['id']}: {o['name']}. {o['look']}" for o in have) + "\n\n" if have else "") + "SCENES\n" + "\n".join(f"{n}. [book {s['book']}, {s['chapter']}] {s['place']}: {s['summary']} | {s['moment'][:420]}" for n, s in enumerate(ss)) + "\n\nTEXT FACTS\n" + "\n".join(seen)[:24000]
        try: r = j.ask(WRITER, PARTS, q, PARTS_S, "medium")["places"]
        except RuntimeError: j.bad["parts"] += 1; return i, have
        out = [json.loads(json.dumps(o)) for o in have]; used = set(); add = []
        for o in r:
            sc = [ss[n]["id"] for n in dict.fromkeys(o["scenes"]) if 0 <= n < len(ss) and n not in used]; used |= set(o["scenes"]); same = next((h for h in out if h["id"] == o["same_as"]), None)
            if same: same["scenes"] = sorted(set(same["scenes"]) | set(sc), key=order); same["books"] = sorted({int(s.split("-")[1]) for s in same["scenes"]})
            elif len(sc) > 1 and o["look"].strip(): add.append({"name": o["name"], "look": o["look"], "scenes": sorted(sc, key=order), "books": sorted({int(s.split("-")[1]) for s in sc})})
        add.sort(key=lambda o: order(o["scenes"][0])); old = {norm(o["name"]): o["id"] for o in was.get(i, [])}; ids = {o["id"] for o in out}; c = len(out)
        for o in add:
            k = old.get(norm(o["name"]), "")
            while not k or k in ids: c += 1; k = f"pl-{i}-{c}"
            o["id"] = k; ids.add(k)
        return i, out + add
    return {i: o for i, o in j.each(one, L) if o}
SAYS = """You build an illustration reference from a novel. Go through the chapter paragraph by paragraph and list EVERY statement the text makes about what any place or object on the LIST looks like. An artist must be able to draw each one from your entries alone. Count size, shape, layout, materials, colours, light, weather, sky, ground, plants, fixtures, furniture, markings, moving or glowing parts, what stands around it, wear and damage.
One entry per statement, so a sentence that says three things gives three entries. id: the listed id it is about; for a place inside a larger one use the smaller place's id when the text is about that part. value: a short plain restatement. kind: lasting = how it is; change = something about its looks alters here for good (built, burnt, broken, opened); moment = true only for this scene (night, rain, a crowd). paragraph: the id of the paragraph. quote: copied word for word from that paragraph, at most 30 words. Never infer, never use knowledge from outside this text. Skip people, creatures and clothing, and skip anything that is not visual."""
SAYS_S = obj(entries=arr(obj(id=S, value=S, kind=enum("lasting", "change", "moment"), paragraph=S, quote=S)))
FOLD = """You tidy an illustration reference for ONE {k} of a novel. You get numbered statements taken from the text, in story order. Merge statements that say the same thing into one fact; keep different details as separate facts. text: one plain phrase, only what the statements say. kind: lasting, change (its looks alter for good from here on) or moment. from: the numbers merged into it. Every number is used exactly once, except those that say nothing visual or are about something else, which you leave out. Most important for drawing it first."""
FOLD_S = obj(facts=arr(obj(text=S, kind=enum("lasting", "change", "moment"), **{"from": arr(N)})))
def says(j, things, chapters):
    """Every cited visual statement about places and objects, per book, in the shape characters use.
    things: {book: [(id, name, kind)]}; chapters: [(book, chapter, {label, paragraphs})]. -> {(id, book): {looks, changes}}"""
    J = [(n, c, T, m) for n, c, T in chapters for m in FIND if things.get(n)]; j.step("facts", len(J)); label = {(n, c): T["label"] for n, c, T in chapters}
    def find(a):
        n, c, T, m = a; P = T["paragraphs"]; ok = {i for i, _, _ in things[n]}; out = []
        try: L = j.ask((m, WRITER[0]), SAYS, "LIST\n" + "\n".join(f"{i}: {nm} ({k})" for i, nm, k in things[n]) + "\n\nCHAPTER\n" + "\n".join(f"[{k}] {v}" for k, v in P.items()), SAYS_S)["entries"]
        except RuntimeError: j.bad["facts"] += 1; return out
        for e in L:
            q = norm(e["quote"]).strip(' "'); k = e["paragraph"].strip("[]")
            if q and (k not in P or q not in norm(P[k])): k = next((x for x, v in P.items() if q in norm(v)), None)
            if e["id"] in ok and q and k in P and len(q.split()) <= 40: out.append({**e, "p": k, "n": n, "c": c, "q": q})
        return out
    G = collections.defaultdict(list)
    for r in j.each(find, J):
        for e in r:
            g = G[(e["id"], e["n"])]
            if not any(x["p"] == e["p"] and norm(x["value"]) == norm(e["value"]) for x in g): g.append(e)
    kind = {i: k for L in things.values() for i, _, k in L}; name = {i: nm for L in things.values() for i, nm, _ in L}; pos = {(n, k): x for n, c, T in chapters for x, k in enumerate(T["paragraphs"])}; W = sorted(G); j.st["steps"]["facts"][1] += len(W)
    def fold(w):
        g = sorted(G[w], key=lambda e: (e["c"], pos[(e["n"], e["p"])], e["value"]))[:400]
        try: F = j.ask(WRITER, FOLD.format(k=kind[w[0]]), f"{name[w[0]]}\n\n" + "\n".join(f"{k}. [{e['p']}] {e['kind']}: {e['value']} | \"{e['quote']}\"" for k, e in enumerate(g, 1)), FOLD_S)["facts"]
        except RuntimeError: j.bad["facts"] += 1; F = [{"text": e["value"], "kind": e["kind"], "from": [k]} for k, e in enumerate(g, 1)]
        looks = []; changes = []
        for f in F:
            fr = [g[k - 1] for k in f["from"] if 1 <= k <= len(g)]
            if not fr: continue
            x = {"text": f["text"], "cite": fr[0]["p"], "cites": list(dict.fromkeys(e["p"] for e in fr))[:6], "quote": fr[0]["quote"]}
            if f["kind"] == "change": changes.append({"from": fr[0]["c"], "at": label[(w[1], fr[0]["c"])], **x})
            else: looks.append({**x, **({"moment": True} if f["kind"] == "moment" else {})})
        looks.sort(key=lambda x: bool(x.get("moment"))); return w, {"looks": looks[:60], "changes": changes[:30]}
    return dict(j.each(fold, W))
KEYS = """From this book's full scene list, pick the 12 scenes that most deserve an illustration, best first: the turning points readers remember, first appearances that matter, the climax, and strong pictures. Spread them across the whole book and vary the mood, place and cast; do not pick two pictures of the same moment. why: under 14 plain words on why it matters in the story."""
STYLE = """You are an art director choosing ONE illustration style for every book in a project, from a fixed library. Use only the text samples and scene list. `recommended`: the key of the library style that best serves the tone, world, people and hardest scenes of these books, unchanged, across all of them. `why`: under 25 plain words. `scene`: 90 to 130 words describing one picture that will be drawn the same way in every style, so styles can be compared: a strong, recognisable place from the books with its light and weather, one ordinary unnamed adult of that world seen from behind or in three-quarter view with plain clothes true to the setting, and one striking thing or effect from the world. No named characters. Give the layout: what is lower left, centre and upper half. End with: No text, lettering, signature or seal."""
STYLE_S = obj(recommended=S, why=S, scene=S)
ABOUT = """You write the note that tells someone who a character is and how they fit into the story, for a reference card beside that character's picture. You get the character, the scenes they are in, in story order, and passages that mention them.
Say who they are, where they come from, what they want, how they are connected to the main characters (family, teacher, rival, ally, enemy), and what part they play. Tell the whole story as it stands in this material, endings and secrets included. When accounts conflict because a truth comes out later, give the truth and say it was hidden.
{size}
Write plain, lively sentences in the present tense, using people's names. Start with the character's name. Use only this material and nothing you know from elsewhere; leave out what it doesn't say, without mentioning the gap. Leave out what they look like and wear, which the card shows elsewhere. Do not quote, and do not mention scenes, passages, chapters or the material itself."""
ABOUT_S = obj(about=S); LEAD = "This is one of the main characters: write one or two paragraphs, 100 to 190 words in all, with a blank line between paragraphs. The second paragraph, if there is one, follows how they change over the story."; SIDE = "This is a secondary character: write 2 or 3 sentences, at most 65 words."
def about(j, pid, items, full, p, was):
    """Who each character is and how they fit the story. Main characters get a paragraph or two, everyone else 2 to 3 sentences. -> {id: text}"""
    C = [x for x in items.values() if x["type"] == "character"]; j.step("about", len(C)); num = lambda x: sum(b.get("scenes", 0) for b in x["books"].values()); cut = max([num(x) for x in C] or [0]) * (.12 if len(p["books"]) == 1 else .07); lead = {x["id"] for x in C if num(x) >= max(1, cut)}   # the page's rule for the primary cast
    words = lambda s: {w for w in re.findall(r"[A-Z][\w'’-]+", s) if w.lower() not in GEN and len(w) > 2}; tok = collections.Counter(w for x in C for w in words(x["name"])); order = lambda s: (int(s["book"]), s["chapter"], s["id"]); T = {n: library.text(pid, n) or {} for n in range(1, len(p["books"]) + 1)}
    text = {str(n): [(n, k, q) for c in (t.get("chapters", t) if isinstance(t, dict) else {}).values() for k, q in c["paragraphs"].items()] for n, t in T.items()}; at = collections.defaultdict(list); [at[i].append(s) for s in sorted(full, key=order) for i in {*s["cast"], *s["looks"]}]
    def spread(L, k, first): return L if len(L) <= k else L[:first] + [L[first + round(a * (len(L) - first - 1) / (k - first - 1))] for a in range(k - first)]
    def one(x):
        i = x["id"]; big = i in lead; ss = at[i]; full_ = [f"[book {s['book']}] {s['summary']} {s['moment'][:300]}" for s in ss]; short = [f"[book {s['book']}] {s['summary']}" for s in ss]; L = full_ if sum(map(len, full_)) < 70000 else short; L = L if sum(map(len, L)) < 90000 else spread(L, 500, 60)
        names = {x["name"]} | {w for w in words(x["name"]) if tok[w] == 1}; rx = re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + r")\b"); hit = [f"[book {n}] {q[:700]}" for b in sorted(x["books"], key=int) for n, k, q in text.get(b, []) if len(q.split()) > 8 and rx.search(q)]
        if not L and not hit: return i, was.get(i, "")
        q = f"CHARACTER: {x['name']}" + (" (a whole people or kind of creature: describe them as a group)" if x.get("group") else "") + "\nMAIN CHARACTERS: " + ", ".join(y["name"] for y in C if y["id"] in lead) + "\nBOOKS IN ORDER: " + "; ".join(f"{n}. {t}" for n, t in enumerate(p["books"], 1)) + "\n\nSCENES\n" + "\n".join(L) + "\n\nPASSAGES\n" + "\n".join(spread(hit, 60 if big else 24, 12))
        try: return i, j.ask(WRITER, ABOUT.replace("{size}", LEAD if big else SIDE), q, ABOUT_S, "medium" if big else "low")["about"].strip()
        except RuntimeError: j.bad["about"] += 1; return i, was.get(i, "")
    return {i: t for i, t in j.each(one, C) if t}
AGES = """You decide how old an artist should draw each character of a novel or series, one answer per character per book. You get the characters with their scene counts, numbered statements about them, passages from the books that mention ages, and ages already settled for other characters.
Draw each person at the age they are for MOST of their scenes in that book. A childhood memory, a flashback, a vision or a prologue years earlier never sets the age.
Work the ages out together. Use stated ages, and chain the relative ones: if one person is seventeen and another is a year younger, the second is about sixteen. Friends who grew up together and are treated as equals are about the same age unless the text says otherwise. Time passing moves ages on, and a later book is never younger than an earlier one. Use what people do: posts they hold, children they have, how long ago things happened.
`girl`, `boy`, `child`, `kid`, `young man` and `young lady`, said by or about a teenager, are ordinary talk. They do not make the person a small child. Equally, being `like a grown woman` or looking `years older` for a moment is a figure of speech and does not make a teenager an adult.
years: the age they look, as one number; for an ageless being, the age they appear to be; 0 only if nothing at all points to an age.
text: 4 to 14 plain words for the artist, giving the rough age and the stage of life, such as `about 16, a teenager, not a small child` or `in his late fifties, still fit`. If years is 0, an empty string.
why: at most 25 words on what in the material settles it.
other: numbers of that character's statements that describe them at a clearly different time of life from `years`.
drop: numbers of that character's statements that would mislead an artist about age: a family relation (`a child of the king`), ordinary talk (`described as a child`), a figure of speech (`like a grown woman`).
Answer for every character and every book listed for them. Use only this material."""
AGES_S = obj(people=arr(obj(id=S, books=arr(obj(book=N, years=N, text=S, why=S, other=arr(N), drop=arr(N))))))
KIN = """You check the ages an illustrator will draw a book's characters at. You get each person's settled age in each book and a note on who each person is. Find only real contradictions between people: a parent less than 18 years older than their child (a parent should be 20 to 35 years older unless told otherwise), a grandparent less than 36 years older, siblings or others said to be the same age who differ, an older brother or sister who is younger. Ageless beings are never wrong.
Keep the better supported age, which is usually the younger person's or one stated in the text, and correct the other in every book they are in. fixes: one entry per person per book to change, with the new years and text (4 to 14 plain words for the artist) and why, at most 20 words. If nothing is wrong, return an empty list; that is common."""
KIN_S = obj(fixes=arr(obj(id=S, book=N, years=N, text=S, why=S)))
NUM = "(?:ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|[1-9][0-9])(?:-(?:one|two|three|four|five|six|seven|eight|nine))?"
AGED = re.compile(rf"\b(?:{NUM}[- ]years?[- ]old|years? (?:older|younger|his junior|her junior|his senior|her senior)|(?:older|younger) than|(?:same|own|her|his|their|your|my) age\b|in (?:his|her|their) (?:early |mid-?|late )?(?:teens|twenties|thirties|forties|fifties|sixties|seventies)|(?:turned|aged|age of|at|was|were|past) {NUM}(?=[,.;]| when| now| years))", re.I)
YOUNG = re.compile(r"\b(child|girl|boy|kid|lad|lass|teen\w*|youth\w*|young\w*|old(er)?|aged?|elderly|grown|adult|infant|baby|toddler|adolescent)\b", re.I)
def how_old(j, pid, items, full, p):
    """How old to draw each person in each book: the age they are for most of it. Sets books[n]["drawn"]."""
    C = sorted((x for x in items.values() if x["type"] == "character" and not x.get("group")), key=lambda x: (-sum(b.get("scenes", 0) for b in x["books"].values()), x["id"])); G = [C[k:k + 24] for k in range(0, len(C), 24)]; j.step("ages", len(G)); T = {str(n): library.text(pid, n) or {} for n in range(1, len(p["books"]) + 1)}
    said = []; seen = collections.defaultdict(set)
    for n, t in T.items():
        for c in t.values():
            for k, q in c["paragraphs"].items():
                for m in AGED.finditer(q): a = max(0, m.start() - 170); said.append((n, k, q[a:m.end() + 130].replace("\n", " ")))
    for s in full:
        for i, d in s["looks"].items(): seen[(i, str(s["book"]))] |= set(d["look"].get("age") or [])
    done = []; out = {}
    for g in G:
        W = {w for x in g + C[:12] for w in re.findall(r"[A-Z][\w'’-]+", x["name"]) if w.lower() not in GEN and len(w) > 2}; rx = re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, W), key=len, reverse=True) or ["$^"]) + r")\b"); L = {}; q = []
        near = [x for x in said if rx.search(x[2])]; rest = [x for x in said if not rx.search(x[2])]; near = near if len(near) <= 220 else near[::max(1, len(near) // 220)]
        for x in g:
            q.append(f"{x['id']}: {x['name']}"); k = 0
            for n, b in sorted(x["books"].items(), key=lambda t: int(t[0])):
                A = [l["text"] for l in b.get("looks", []) + b.get("changes", []) if l.get("slot") == "age" or YOUNG.search(l["text"])]; A = list(dict.fromkeys(A + sorted(seen[(x["id"], n)]))); q.append(f"  book {n}, {b.get('scenes', 0)} scenes")
                for a in A: L[(x["id"], k)] = (n, a); q.append(f"    {k}. {a}"); k += 1
        u = "CHARACTERS\n" + "\n".join(q) + ("\n\nALREADY SETTLED\n" + "\n".join(done) if done else "") + "\n\nPASSAGES ABOUT AGE\n" + "\n".join(f"[book {n}, {k}] ...{t}..." for n, k, t in near + rest[:60])
        try: R = j.ask(WRITER, AGES, u[:160000], AGES_S, "medium")["people"]
        except RuntimeError: j.bad["ages"] += 1; j.tick(); continue
        by = {x["id"]: x for x in g}
        for r in R:
            x = by.get(r["id"])
            for a in r["books"] if x else []:
                b = x["books"].get(str(a["book"]))
                if b is None or not a["text"].strip() or not 0 < a["years"] < 100000: continue
                y = a["years"]; line = lambda K: list(dict.fromkeys(L[(x["id"], k)][1] for k in K if (x["id"], k) in L and L[(x["id"], k)][0] == str(a["book"])))
                # under 18 is always young; someone the cast list calls young is only grown when clearly past it
                b["drawn"] = {"years": y, "text": a["text"].strip(), "why": a["why"].strip(), "young": y < 18 or (y < 20 and (x.get("age") != "adult" or any(z.get("drawn", {}).get("years", 99) < 18 for z in x["books"].values()))), "other": line(a["other"]), "drop": line(a["drop"])}; done.append(f"{x['name']}, book {a['book']}: {a['text']}")
        j.tick()
def family(j, items, told):
    """Parents must be old enough for their children. Corrects books[n]["drawn"] where the settled ages can't all be true."""
    C = [x for x in items.values() if x["type"] == "character" and any(b.get("drawn") for b in x["books"].values())]
    if len(C) < 2: return
    u = "AGES\n" + "\n".join(f"{x['id']}: {x['name']}: " + "; ".join(f"book {n}, {b['drawn']['years']} ({b['drawn']['why']})" for n, b in sorted(x["books"].items(), key=lambda t: int(t[0])) if b.get("drawn")) for x in C) + "\n\nWHO THEY ARE\n" + "\n".join(f"{x['id']}: {told.get(x['id'], '')[:900]}" for x in C if told.get(x["id"]))
    try: F = j.ask(JUDGE, KIN, u, KIN_S, "medium")["fixes"]
    except RuntimeError: j.bad["ages"] += 1; return
    for a in F:
        d = ((items.get(a["id"]) or {}).get("books", {}).get(str(a["book"])) or {}).get("drawn")
        if d and a["years"] > 0 and a["text"].strip() and not (d["young"] and a["years"] >= 18): d.update(years=a["years"], text=a["text"].strip(), why=a["why"].strip(), young=a["years"] < 18 or d["young"])
HAIR = """You are the costume and hair designer for an illustrated novel. The books describe each outfit one character wears in a few words. Finish each one so an artist can draw it from head to foot without guessing, and so that it plainly looks as rich or as poor as it is. You get the character, what the books say about their hair, and numbered outfits with a few of the scenes each is worn in.
What the books say comes first, always. Never contradict or swap a garment, colour, material or shoe they give, and never change hair colour, length, texture or a fixed hairstyle the character is known for. Where the books are silent, decide, to match the outfit, the person's station and age, and their world.
hair: 10 to 30 plain words: one definite, nameable arrangement (`braided and coiled into a crown around the head`, `pinned up in a smooth low knot`), with how well kept it is. Never just `neatly arranged`. Ragged or filthy clothes: unkempt, tangled, tied back any old way. Village and working clothes: simple and a little untidy. Travel and fighting clothes: practical, tied or braided out of the way. Uniforms: neat, disciplined, every strand in place. Fine and court clothes: put up or dressed in full by a maid, smooth and polished, with no loose strands across the face. Outfits of very different standing must not share a hairstyle unless the hair is cropped or fixed. The same goes for a beard. An empty string if there is no hair, or it is fully covered.
finish: 30 to 60 plain words on what the description leaves out: cut, length, neckline, sleeves, layers, how the cloth hangs and shines, trim, embroidery, fastenings, belt. Court and formal clothes: truly grand, as royalty or nobility of that world would wear to be seen, full-length, rich cloth in quantity, fine embroidery, structured and spotless. Poor clothes: coarse, faded, patched or frayed. Uniforms: crisp and regulation. Necks and shoulders covered for anyone under 20, and nobody in anything revealing unless the books say so.
shoes: 4 to 16 plain words on what is on the feet, fitting this outfit: fine slippers or heeled court shoes in matching silk or leather with a gown, worn leather shoes with village clothes, sturdy boots for travel. Never travel boots under a gown unless the books say so. An empty string for a creature that wears none.
This picture shows each outfit as it normally looks, clean and undamaged, so leave out what only happened in one scene: wet, sodden, blown about, bloodied, messed up in a fight or covered by a hood. With a hood, describe the hair with the hood down.
hair_book and shoes_book: true only if the books themselves say it is worn this way, or these shoes, with this outfit.
Answer for every outfit number."""
HAIR_S = obj(outfits=arr(obj(n=N, hair=S, hair_book=B, finish=S, shoes=S, shoes_book=B)))
LOCKS = re.compile(r"\b(hair\w*|braid\w*|bald|beard\w*|curl\w*|locks|ponytail|topknot|bun|shaved|moustache|mustache|mane|bangs|tresses)\b", re.I)
def hair_for(j, items, full, OF):
    """How each outfit is finished, head to foot: hair, cut and richness, shoes. From the book where it says, else to suit the clothes. Sets outfit["hair"], ["finish"] and ["shoes"]."""
    at = {s["id"]: s for s in full}; who = [items[i] for i, L in OF.items() if L and i in items and not items[i].get("group")]; j.step("hair", len(who))
    def one(x):
        L = OF[x["id"]]; F = list(dict.fromkeys(f"[book {n}] {l['text']}" for n, b in sorted(x["books"].items(), key=lambda t: int(t[0])) for l in b.get("looks", []) + b.get("changes", []) if l.get("slot") == "hair" or LOCKS.search(l["text"]))); q = f"CHARACTER: {x['name']}\nDRAWN AGE: " + next((b["drawn"]["text"] for b in x["books"].values() if b.get("drawn")), "not known") + "\n\nWHAT THE BOOKS SAY ABOUT THEIR HAIR\n" + ("\n".join(F) or "nothing") + "\n\nOUTFITS"
        for n, o in enumerate(L):
            ss = [at[s] for s in o["scenes"] if s in at]; h = list(dict.fromkeys(t for s in ss for k, v in ((s["looks"].get(x["id"]) or {}).get("look") or {}).items() for t in v if (k == "hair" or LOCKS.search(t))))[:6]; q += f"\n{n}. {o['name']}: {o['look']}" + "".join(f"\n   scene: {s['summary']}" for s in ss[:: max(1, len(ss) // 4)][:4]) + (f"\n   hair in some of those scenes: {'; '.join(h)}" if h else "")
        try: R = j.ask(WRITER, HAIR, q, HAIR_S, "medium")["outfits"]
        except RuntimeError: j.bad["hair"] += 1; return
        for r in R:
            if 0 <= r["n"] < len(L): L[r["n"]].update(hair={"text": r["hair"].strip(), "book": r["hair_book"]} if r["hair"].strip() else None, shoes={"text": r["shoes"].strip(), "book": r["shoes_book"]} if r["shoes"].strip() else None, finish=r["finish"].strip())
    j.each(one, who)
WHEN = """You find the scenes of ONE book that happen at a clearly different time from the rest of it, so an illustrator draws everyone there at the right age. You get the age each character is drawn at for most of the book, and the book's scenes in order with who is there. Under a scene are the words it or its chapter opens with and any passages about time.
List a span for every run of scenes that is shown as happening years before or after the book's main time: a prologue set years earlier, a flashback or memory played out on the page, a vision of someone at another age, or a jump of years after which everyone is older. Scenes where people only talk about or briefly remember the past do not count, and nor does a jump of days or months. A book with none gets an empty list; that is common.
first and last: the ids of the first and last scene of the span, both included. After a jump forward with no return, last is the book's last scene.
what: 3 to 10 plain words, such as `flashback, eight years earlier`.
quote: an exact phrase, 4 to 25 words, copied from the words given under those scenes, that shows the time is different.
people: every character from the AGES list who is physically in those scenes. years: the age they look there, as one number, worked out from the text and from their usual age plus or minus the gap. text: 4 to 14 plain words for the artist, such as `about 8, a small boy`. Someone who doesn't age keeps their usual age. Leave out anyone whose age there can't be worked out.
Use only this material."""
WHEN_S = obj(spans=arr(obj(first=S, last=S, what=S, quote=S, people=arr(obj(id=S, years=N, text=S)))))
GAP = re.compile(rf"\b(?:(?:{NUM}|two|three|four|five|six|seven|eight|nine|several|many|some|a few|hundreds? of|[0-9]+) (?:long )?(?:years?|summers|winters|decades?|centuries) (?:ago|earlier|later|before|after|since|past|old)|years (?:ago|earlier|later|before|after|had passed|passed)|(?:as|was|been) (?:a|only a|just a|still a) (?:child|little|young|small|boy|girl|baby)|when (?:he|she|they|I) (?:was|were) (?:{NUM}|two|three|four|five|six|seven|eight|nine|young|little|small|a )|flashback|prologue|long ago)\b", re.I)
def time_moves(j, pid, items, full, p):
    """Scenes set in a flashback or after a jump of years, and how old everyone is there. Sets scene["ages"] and books[n]["drawn"]["then"]."""
    J = [n for n in range(1, len(p["books"]) + 1) if any(str(s["book"]) == str(n) for s in full)]; j.step("when", len(J)); S0 = library.load(f"{j.dir}/starts.json", {})
    for s in full: s.pop("ages", None)
    for x in items.values():
        if x["type"] == "character": [b["drawn"].pop("then", None) for b in x["books"].values() if b.get("drawn")]
    def one(n):
        T = library.text(pid, n) or {}; ss = sorted((s for s in full if str(s["book"]) == str(n)), key=lambda s: (s["chapter"], s["id"])); A = {i: x["books"][str(n)]["drawn"] for i, x in items.items() if x["type"] == "character" and (x["books"].get(str(n)) or {}).get("drawn")}; out = []; by = collections.defaultdict(list); [by[s["chapter"]].append(s) for s in ss]
        if not ss or not A: return
        for c, L in by.items():
            P = (T.get(c) or {}).get("paragraphs") or {}; ps = list(P); st = S0.get(hashlib.sha256("".join(P.values()).encode()).hexdigest()[:20]) or []; out.append(f"CHAPTER {c}: {(T.get(c) or {}).get('label') or c}")
            for k, s in enumerate(L):
                m = re.search(r"s(\d+)$", s["id"]); h = int(m[1]) - 1 if m else k; a = ps.index(st[h]) if h < len(st) and st[h] in P else 0 if k == 0 else None; z = ps.index(st[h + 1]) if a is not None and h + 1 < len(st) and st[h + 1] in P else len(ps)
                who = [i for i in dict.fromkeys([*s["looks"], *s["cast"]]) if i in A]; out.append(f"{s['id']} [{', '.join(who)}] {s['place']}: {s['summary']}")
                if a is None: continue
                q = ps[a:z] if st else ps; out.append("   opens: " + " ".join(" ".join(P[x] for x in q[:4]).split()[:55])); hit = [(x, m) for x in q for m in GAP.finditer(P[x])][:5 if st else 14]; out += [f"   ...{P[x][max(0, m.start() - 110):m.end() + 90]}...".replace("\n", " ") for x, m in hit]
        u = f"BOOK: {p['books'][n - 1]}\n\nAGES FOR MOST OF THE BOOK\n" + "\n".join(f"{i}: {items[i]['name']}, {d['text']}" for i, d in A.items()) + "\n\nSCENES\n" + "\n".join(out)
        try: R = j.ask(WRITER, WHEN, u[:400000], WHEN_S, "medium")["spans"]
        except RuntimeError: j.bad["when"] += 1; return
        ix = {s["id"]: k for k, s in enumerate(ss)}
        for r in R:
            if r["first"] not in ix or r["last"] not in ix or ix[r["last"]] < ix[r["first"]]: continue
            span = ss[ix[r["first"]]:ix[r["last"]] + 1]; q = norm(r["quote"]).strip(" .\"'"); near = {s["chapter"] for s in span} | {ss[max(0, ix[r["first"]] - 1)]["chapter"]}
            if len(q.split()) < 3 or not any(q in norm(" ".join((T.get(c) or {}).get("paragraphs", {}).values())) for c in near): print("when", pid, n, "no proof", r["what"], r["quote"][:80], flush=True); continue
            for a in r["people"]:
                d = A.get(a["id"]); y = a["years"]
                if not d or not y > 0 or not a["text"].strip() or abs(y - d["years"]) < (2 if min(y, d["years"]) < 22 else 6): continue
                at = [s for s in span if a["id"] in s["looks"] or a["id"] in s["cast"]]
                for s in at: s.setdefault("ages", {})[a["id"]] = {"years": y, "text": a["text"].strip(), "why": r["what"].strip(), "young": y < 18 or d["young"]}
                if at: d.setdefault("then", []).append({"text": a["text"].strip(), "why": r["what"].strip(), "from": at[0]["chapter"], "to": at[-1]["chapter"], "scenes": [s["id"] for s in at], "quote": r["quote"].strip()})
    j.each(one, J)
FORMS = """You follow ONE character of a book series through the story and find the lasting changes to their BODY, so an illustrator always draws the right one. You get numbered facts about how they look, each with the first and last scene it holds for and how many scenes, in story order, and the scene list in short.
A form is a stretch of the story in which their body stays visibly the same. A new form starts only when something changes that anyone would see and that stays: a limb, hand or eye lost, replaced, grown or added; a prosthetic; a large scar or mark that never goes; skin, eyes or hair turned a different colour for good; a body transformed into something else.
These are NOT new forms: wounds, blood, bandages, swelling or anything that heals; dirt, tiredness, tears; powers that come and go, such as eyes that turn black for a moment; hair growing or cut a little; getting older, taller or more muscular; clothes, armor, weapons and things carried; the same feature described again in other words, repaired or slightly altered; dying, or anything done to a dead body; and anything that ordinary everyday clothes cover, such as a mark on the chest, back or hip. When unsure, it is the same form. Most people have exactly one form: then return just that one.
For each form, in story order: name: 2 to 6 plain words on what is different, such as `Right arm missing` or `Before losing his arm`. first: the id of the first scene it holds in; the first form starts at the character's first scene. from: the numbers of the facts that show it. body: 12 to 60 plain words on the whole body as it is during this form, naming every lasting difference from an ordinary person of their kind, with side, material, colour and shape, and saying what is whole again or still natural where that matters, such as `both arms natural and whole`. Only from the facts, and only what shows when the person is dressed: head, neck, arms, hands, legs, or a whole body of another kind. Never mention breasts, chest, hips or private parts. No clothes, age, build or passing injuries.
family: one or two words shared by forms that are versions of the same state, so they can be counted together: a prosthetic that is later improved is the same family, `whole` and `missing` are two others."""
FORMS_S = obj(forms=arr(obj(name=S, first=S, body=S, family=S, **{"from": arr(N)})))
def body_forms(j, items, full, was):
    """Lasting changes to someone's body: a lost arm, a prosthetic, new eyes. Sets x["forms"] when there is more than one, and x["main"], the book whose look stands for them.
    The one shown by default is what they are in most of the books, the same rule as for age; `was` keeps ids from the build before."""
    at = collections.defaultdict(list); order = lambda s: (int(s["book"]), s["chapter"], s["id"])
    for s in sorted(full, key=order):
        for i in s["looks"]: at[i].append(s)
    C = [x for x in items.values() if x["type"] == "character" and not x.get("group") and at[x["id"]]]; j.step("forms", len(C)); LAST = ("body", "marks", "eyes", "hair", "skin", "face", "build", "other")
    def one(x):
        i = x["id"]; ss = at[i]; n_ = {s["id"]: k for k, s in enumerate(ss)}; F = {}; old = (was.get(i) or {}).get("forms") or []; x.pop("forms", None)
        for s in ss:
            for k, v in (s["looks"][i].get("look") or {}).items():
                for t in v:
                    if k in LAST or k == "condition" and "(this scene only)" not in t: F.setdefault((k, t), []).append(s["id"])
        L = [(k, t, v) for (k, t), v in F.items() if k != "condition" or len(v) >= 6]; forms = []
        if len(ss) >= 3 and sum(k in ("body", "marks", "eyes", "skin", "hair") for k, _, _ in L) >= 2:
            q = f"CHARACTER: {x['name']}\n\nFACTS\n" + "\n".join(f"{n}. {k}: {t} [{v[0]} to {v[-1]}, {len(v)} scenes]" for n, (k, t, v) in enumerate(L)) + "\n\nSCENES\n" + "\n".join(f"{s['id']}: {s['summary']}" for s in ss)[:60000]
            try: R = j.ask(JUDGE, FORMS, q, FORMS_S, "medium", "\n\nNAMES USED LAST TIME, keep them for the same forms\n" + "\n".join(f"{o['name']}, from {o['first']}" for o in old) if old else "")["forms"]
            except RuntimeError: j.bad["forms"] += 1; R = []
            for r in R:
                ev = [L[k] for k in r["from"] if 0 <= k < len(L)]
                if r["first"] in n_ and r["body"].strip() and (not forms or ev and n_[r["first"]] > n_[forms[-1]["first"]]): forms.append({"name": r["name"].strip(), "body": r["body"].strip(), "family": norm(r["family"]), "first": r["first"] if forms else ss[0]["id"]})
        if len(forms) > 1:
            cut = [n_[o["first"]] for o in forms] + [len(ss)]
            for k, o in enumerate(forms): o["scenes"] = [s["id"] for s in ss[cut[k]:cut[k + 1]]]
            for s in ss:   # a flashback shows the body they had then
                a = (s.get("ages") or {}).get(i); d = (x["books"].get(str(s["book"])) or {}).get("drawn")
                if a and d and a["years"] < d["years"]: [o["scenes"].remove(s["id"]) for o in forms if s["id"] in o["scenes"]]; forms[0]["scenes"].append(s["id"])
            forms = [o for o in forms if o["scenes"]]
        vote = collections.defaultdict(lambda: collections.Counter())
        if len(forms) > 1:
            ids = set(); names = {norm(o["name"]): o["id"] for o in old}; where = {s["id"]: s for s in ss}
            for o in forms:
                for s in o["scenes"]: vote[int(where[s]["book"])][o["name"]] += 1
                k = names.get(norm(o["name"])) or next((p["id"] for p in old if p["first"] == o["first"]), "") or f"bf-{i}-{slug(o['name'])[:30]}"
                while k in ids: k += "x"
                ids.add(k); o["id"] = k; o["books"] = sorted({int(where[s]["book"]) for s in o["scenes"]}); o["from"] = where[o["first"]]["chapter"]; o["at"] = where[o["first"]].get("label") or ""
            fam = {o["name"]: o["family"] for o in forms}; B = collections.Counter(); W = collections.Counter(); N1 = collections.Counter(); W1 = collections.Counter()
            for b, c in vote.items():
                g = collections.Counter()
                for nm, k in c.items(): g[fam[nm]] += k; W[fam[nm]] += k; W1[nm] += k
                B[g.most_common(1)[0][0]] += 1; N1[c.most_common(1)[0][0]] += 1
            best = max(B, key=lambda g: (B[g], W[g])); m = max((o for o in forms if o["family"] == best), key=lambda o: (N1[o["name"]], W1[o["name"]])); m["main"] = True; x["forms"] = forms
            x["main"] = str(max(vote, key=lambda b: vote[b][m["name"]]))
        else:   # one body throughout: the book whose age is the age they are in most books
            D = {n: (b.get("drawn") or {}).get("years") for n, b in x["books"].items()}; x["main"] = max(x["books"], key=lambda n: (sum(1 for v in D.values() if v is not None and D[n] is not None and abs(v - D[n]) <= 1), x["books"][n].get("scenes", 0))) if x["books"] else ""
    j.each(one, C)
def polish(pid):
    """Settles ages and hair for a project whose tabs are already built, without touching anything else."""
    p = library.find(pid); j = Job(pid); j.save = lambda: None; rd = lambda r, n: library.load(path(r), n); L = rd(f"data/{pid}.json", []); I = {x["id"]: x for x in L}; full = rd(f"prompts/{pid}-scenes.json", []); OF = rd(f"data/{pid}-outfits.json", {}) or {}
    told = rd(f"data/{pid}-about.json", {}) or {}; how_old(j, pid, I, full, p); family(j, I, told); hair_for(j, I, full, OF); time_moves(j, pid, I, full, p); body_forms(j, I, full, json.loads(json.dumps(I))); d = f"{OUT}/{pid}"; os.makedirs(d, exist_ok=True); pg = rd(f"data/{pid}-scenes.json", {}); by = {s["id"]: s.get("ages") for s in full}
    for s in pg.get("scenes", []): s.pop("ages", None); s.update({"ages": by[s["id"]]} if by.get(s["id"]) else {})
    library.dump(d + "/full.json", full); library.dump(d + "/scenes.json", pg); library.dump(d + "/items.json", L); library.dump(d + "/outfits.json", OF); return dict(j.bad), j.usd
def describe(pid):
    """Writes the notes for a project whose tabs are already built, without touching anything else."""
    p = library.find(pid); j = Job(pid); j.save = lambda: None; rd = lambda r, n: library.load(path(r), n); r = about(j, pid, {x["id"]: x for x in rd(f"data/{pid}.json", [])}, rd(f"prompts/{pid}-scenes.json", []), p, rd(f"data/{pid}-about.json", {}) or {}); os.makedirs(f"{OUT}/{pid}", exist_ok=True); library.dump(f"{OUT}/{pid}/about.json", r); return r, dict(j.bad), j.usd
GEN = set("elder first second third the of clan lady lord young old miss mr mrs ms dr sir madam master mistress patriarch matriarch grand captain king queen prince princess duke father mother uncle aunt brother sister professor doctor general colonel major lieutenant sergeant count baron saint great little big and".split())
EXTRA = re.compile(r"\b(disciple|member|guard|servant|miner|healer|woman|girl|boy|soldier|villager|clerk|driver|waiter)\b$|^(the|a|an|unnamed|strange|young) |\(", re.I)
def build(j):
    pid = j.pid; p = library.find(pid); frozen = [n for n in range(1, len(p["books"]) + 1) if n not in p["added"]] if p.get("static") else []
    old = {x["id"]: x for x in library.load(path(f"data/{pid}.json"), [])}; base = {x["id"]: x for x in (library.load(f"{library.SITE}/data/{pid}.json", []) if frozen else [])}
    # what has been read, by book and chapter
    BK = {}; missing = {}
    for n in range(1, len(p["books"]) + 1):
        if n in frozen: continue
        T = library.text(pid, n) or {}; got = {}
        for c in T:
            r = reader.LAST.get((pid, str(n), c), {}).get("run"); run = r and reader.get(r)
            if run: got[c] = [f for f in run["facts"] if f.get("verdict") == "good"]
        if got: BK[n] = {"text": {c: T[c] for c in T if c in got}, "facts": got}
        if len(got) < len(T): missing[n] = len(T) - len(got)
    if not BK: raise ValueError("Nothing has been read yet. Read some chapters first.")
    # 1. who is who, book by book, so ids stay the same across a series
    j.step("cast", len(BK)); reg = {i: {"name": x["name"], "aliases": [], "age": x["age"]} for i, x in base.items() if x["type"] == "character"}; people = {}; hints = {i: x["name"] for i, x in old.items() if x["type"] == "character"}
    for n, b in BK.items():
        F = [dict(f) for c in b["facts"].values() for f in c]; F.sort(key=lambda f: f["p"]); names = collections.Counter(f["who"] for f in F); ages = collections.defaultdict(list)
        if not names: people[n] = {}; j.tick(); continue
        for f in F:
            if f["cat"] == "age" and f["value"] not in ages[f["who"]]: ages[f["who"]].append(f["value"])
        q = "KNOWN CAST\n" + json.dumps({k: {"name": v["name"], "aliases": v["aliases"]} for k, v in reg.items()}, ensure_ascii=False) + "\n\nNAMES\n" + json.dumps([{"name": w, "statements": c, "ages": ages[w][:8], "chapters": sorted({f["p"].split(".")[0] for f in F if f["who"] == w})[:6]} for w, c in sorted(names.items(), key=lambda x: (-x[1], x[0]))], ensure_ascii=False)
        r = j.ask(WRITER, CAST, q, CAST_S, "medium", "\n\nIDS USED LAST TIME, keep them for the same people\n" + json.dumps(hints, ensure_ascii=False) if hints else "")["people"]; al = {}; C = {}
        for x in r: x["id"] = x["id"] if x["id"] in reg else slug(x["id"]); [al.setdefault(a, x) for a in x["aliases"]]
        for w in names:   # a name the model skipped still counts, as itself
            if w not in al: al[w] = {"id": slug(w), "name": w, "sort": "person", "age_class": "unknown"}
        for f in F:
            x = al[f["who"]]
            many = sum(names[a] for a in names if al[a] is x)
            if x["id"] not in reg and (x["sort"] == "none" or (x["sort"] == "kind" and many < 6) or (x["sort"] == "person" and many < 5 and EXTRA.search(x["name"]))): continue
            c = C.setdefault(x["id"], {"name": re.sub(r"^the ", "The ", reg.get(x["id"], x)["name"]), "group": x["sort"] == "kind", "aliases": set(), "age": x["age_class"], "facts": []}); c["aliases"].add(f["who"]); c["facts"].append(f)
        for i, c in C.items():
            k = reg.setdefault(i, {"name": c["name"], "aliases": [], "age": "unknown"})
            if c["age"] == "unknown": c["age"] = k["age"]
            k["age"] = c["age"]; c["aliases"] = sorted(c["aliases"] - {c["name"]}); k["aliases"] = sorted(set(k["aliases"]) | set(c["aliases"]))
        # tiers by rule: primary = named in 30% of chapters or top five by mentions
        full = {c: " ".join(t["paragraphs"].values()) for c, t in b["text"].items()}; W = lambda c: {w for a in [c["name"], *c["aliases"]] for w in re.findall(r"[A-Z][\w'’-]+", a) if w.lower() not in GEN and len(w) > 2}; tok = collections.Counter(w for c in C.values() for w in W(c))
        for c in C.values():
            rx = re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, {x for x in (c["name"], *c["aliases"]) if len(x) > 2 or x == c["name"]} | {w for w in W(c) if tok[w] == 1}), key=len, reverse=True)) + r")\b"); per = [len(rx.findall(t)) for t in full.values()]; c["mentions"] = sum(per); c["in"] = sum(x > 0 for x in per); c["traits"] = sum(f["cat"] == "appearance" for f in c["facts"])
        for k, (i, c) in enumerate(sorted(C.items(), key=lambda x: (-x[1]["mentions"], x[0]))): c["tier"] = "major" if c["in"] >= .3 * len(full) or k < 5 else "minor" if c["traits"] >= 3 and c["in"] >= 3 else "background"
        people[n] = C; j.tick()
    # 2. scenes and who is on the page in each
    J = [(n, c) for n, b in BK.items() for c in b["text"]]; j.step("scenes", len(J))
    def split(a):
        n, c = a; P = BK[n]["text"][c]["paragraphs"]; C = people[n]; ps = [k for k, t in P.items() if "[[scene-break]]" not in t]; heads = set(); fresh = True
        for k, t in P.items():
            if "[[scene-break]]" in t: fresh = True
            elif fresh: heads.add(k); fresh = False
        if not ps: return []
        roster = "\n".join(f"{i}: {d['name']}" + (f" (also {', '.join(d['aliases'])})" if d["aliases"] else "") for i, d in sorted(C.items())); q = f"CAST\n{roster}\n\nCHAPTER {c}" + "".join(("\n=== BLOCK ===\n" if k in heads else "\n") + f"[{k}] {P[k]}" for k in ps)
        was = library.load(f"{j.dir}/starts.json", {}).get(hashlib.sha256("".join(P.values()).encode()).hexdigest()[:20])
        r = {x["first"].strip("[]"): x for x in j.ask(WRITER, SCENES, q, SCENES_S, "low", f"\n\nLast time the scenes started at {', '.join(was)}. Use the same starts." if was else "")["scenes"]}; r = {k: x for k, x in r.items() if k in P}
        for h in heads: r.setdefault(h, {"present": [], "others": [], "era": "present", "location": "", "summary": " ".join(P[h].split()[:18])})
        S0 = [k for k in ps if k in r]; out = []
        for k, s in enumerate(S0): seg = ps[ps.index(s):(ps.index(S0[k + 1]) if k + 1 < len(S0) else len(ps))]; x = r[s]; out.append({"id": f"{c}.s{k + 1:02d}", "chapter": c, "ps": seg, "present": sorted({i for i in x["present"] if i in C}), "others": x["others"], "era": x["era"], "location": x["location"], "summary": x["summary"]})
        return out
    R = j.each(split, J); SC = {n: [s for (m, c), L in zip(J, R) if m == n for s in L] for n in BK}
    library.dump(f"{j.dir}/starts.json", {**library.load(f"{j.dir}/starts.json", {}), **{hashlib.sha256("".join(BK[n]["text"][c]["paragraphs"].values()).encode()).hexdigest()[:20]: [s["ps"][0] for s in L] for (n, c), L in zip(J, R)}})
    # 3. looks through time, carried from book to book
    carry = {}
    if frozen:
        for i, x in base.items():
            if x["type"] == "character" and x["books"]: b = x["books"][max(x["books"], key=int)]; carry[i] = [{"slot": l.get("slot") or "other", "text": l["text"], "kind": "standing"} for l in b["looks"] + b["changes"]][:50]
    j.step("looks", sum(len(C) for C in people.values())); LK = {}
    for n in BK:
        sc = SC[n]; idx = {s["id"]: k for k, s in enumerate(sc)}; at = {q: s["id"] for s in sc for q in s["ps"]}; pos = {q: k for k, q in enumerate(at)}; C = people[n]
        def looks(i):
            d = C[i]; st = [{"cat": f["cat"], "value": f["value"], "cite": f["p"], "quote": f["quote"], "scene": at[f["p"]]} for f in sorted(d["facts"], key=lambda f: pos.get(f["p"], 0)) if f["p"] in at]; st = [{"cat": "carried", "value": l["text"], "cite": "", "quote": "", "scene": sc[0]["id"], "slot": l["slot"]} for l in carry.get(i, []) if l["slot"] != "age" and l["kind"] != "temporary"] + st
            if not st: return i, []
            has = {e["scene"] for e in st}; mine = [s for s in sc if i in s["present"] or s["id"] in has]
            q = f"CHARACTER {d['name']}\nSCENES\n" + "\n".join(f"{s['id']} era={s['era']} {'present' if i in s['present'] else 'mentioned only'}: {s['summary']}" for s in mine) + f"\nLAST SCENE OF THE BOOK: {sc[-1]['id']}\nSTATEMENTS\n" + "\n".join(f"{k}. [{e['scene']} {e['cite']}] {e['cat']}{'/' + e['slot'] if e.get('slot') else ''}: {e['value']}" + (f" | \"{e['quote']}\"" if e["quote"] else " | (true at the end of the previous book)") for k, e in enumerate(st, 1))
            try: L = j.ask(WRITER, LOOKS, q, LOOKS_S, "medium")["looks"]
            except RuntimeError: L = []; j.bad["looks"] += 1
            seen = set(); out = []; keys = set()   # repair by rule: first use wins, anything unplaced holds for its own scene
            for l in L:
                l["from"] = [k for k in l["from"] if 1 <= k <= len(st) and not (k in seen or seen.add(k))]
                if not l["from"] or l["start"] not in idx or l["key"] in keys: seen -= set(l["from"]); continue
                keys.add(l["key"]); first = min(idx[st[k - 1]["scene"]] for k in l["from"])
                if l["kind"] in ("standing", "temporary"): l["start"] = sc[min(first, idx[l["start"]])]["id"]
                if l["end"] not in idx or idx[l["end"]] < idx[l["start"]]: l["end"] = sc[max(idx[st[k - 1]["scene"]] for k in l["from"])]["id"] if l["kind"] == "temporary" else ""
                out.append(l)
            for k, e in enumerate(st, 1):
                if k not in seen: out.append({"key": f"unplaced-{k}", "slot": e.get("slot") or {"wardrobe": "clothing", "condition": "condition", "age": "age", "demeanor": "demeanor"}.get(e["cat"], "other"), "text": e["value"], "kind": "standing" if e["cat"] in ("carried", "appearance", "age") else "temporary", "start": e["scene"], "start_basis": "first_mentioned", "end": "" if e["cat"] in ("carried", "appearance", "age") else e["scene"], "replaces": [], "from": [k]})
            K = {l["key"] for l in out}
            for l in out: l["replaces"] = [x for x in l["replaces"] if x in K and x != l["key"]]; l["cites"] = [c for c in (st[k - 1]["cite"] for k in l.pop("from")) if c]
            return i, out
        LK[n] = dict(j.each(looks, sorted(C)))
        def active(i, s):
            k = idx[s["id"]]; L = LK[n].get(i, []); here = lambda l: any(at.get(c) == s["id"] for c in l["cites"]); on = lambda l: idx[l["start"]] <= k <= (idx[l["end"]] if l["end"] else 10**6)
            A = [l for l in L if l["kind"] == "permanent" or here(l)] if s["era"] == "past" else [l for l in L if l["kind"] == "permanent" or (l["kind"] == "vision" and here(l)) or (l["kind"] == "standing" and on(l))] if s["era"] == "vision" else [l for l in L if l["kind"] == "permanent" or (l["kind"] in ("standing", "temporary") and on(l))]
            hid = {r for l in A for r in l["replaces"]}; return [l for l in A if l["key"] not in hid]
        for s in sc:
            s["looks"] = {}
            for i in s["present"]:
                g = {}
                for l in active(i, s): g.setdefault(l["slot"], []).append(l["text"])
                s["looks"][i] = {"name": reg[i]["name"], "age": C[i]["age"], "look": g}
        if sc: end = dict(sc[-1], era="present"); carry = {**carry, **{i: [{"slot": l["slot"], "text": l["text"], "kind": l["kind"]} for l in active(i, end)] for i in C}}
    # 4. places and key objects
    J2 = [(n, c, m) for n, b in BK.items() for c in b["text"] for m in FIND]; j.step("places", len(J2) + 2)
    def spots(a):
        n, c, m = a; P = BK[n]["text"][c]["paragraphs"]; out = []
        try: L = j.ask((m, WRITER[0]), PLACES, "\n".join(f"[{k}] {v}" for k, v in P.items()), PLACES_S)["items"]
        except RuntimeError: j.bad["places"] += 1; return out
        for i in L:
            q = norm(i["quote"]).strip(' "'); k = i["paragraph"].strip("[]")
            if q and (k not in P or q not in norm(P[k])): k = next((x for x, v in P.items() if q in norm(v)), None)
            if q and k in P: out.append({**i, "paragraph": k, "book": n, "ch": c})
        return out
    raw = [x for r in j.each(spots, J2) for x in r]; short = lambda s: re.sub(r"^(the|a|an) ", "", norm(s)); items = {}; names = {}
    for kind in ("location", "object"):
        g = collections.defaultdict(list); [g[short(r["name"])].append(r) for r in raw if r["kind"] == kind]; known = {i: x for i, x in base.items() if x["type"] == kind}; count = lambda k: len({(r["book"], r["ch"]) for r in g[k]}); ks = sorted(g, key=lambda k: (-count(k), k))[:260]; ents = []
        if ks:
            hint = {i[4:]: x["name"] for i, x in old.items() if x["type"] == kind and i not in known}
            q = ("KNOWN\n" + "\n".join(f"- {i[4:]}: {x['name']}" for i, x in known.items()) + "\n\n" if known else "") + "LISTED\n" + "\n".join(f"- {k} | chapters {count(k)} | " + " / ".join(dict.fromkeys(r["look"] for r in g[k] if r["look"]))[:420] for k in ks)
            ents = j.ask(WRITER, MERGE.format(k=kind), q, MERGE_S, "medium", "\n\nIDS USED LAST TIME, keep them for the same things\n" + json.dumps(hint, ensure_ascii=False) if hint else "")["entities"]
        E = {}
        for e in ents:
            i = kind[:3] + "-" + slug(e["id"]); m = [x for a in e["members"] for x in g.get(short(a), [])]
            if not m or (e["drop"] != "no" and i not in known): continue
            x = E.setdefault(i, {"name": known[i]["name"] if i in known else e["name"], "look": e["look"], "m": []}); x["m"] += [y for y in m if y not in x["m"]]
        for i, x in E.items(): b = collections.defaultdict(set); [b[y["book"]].add(y["ch"]) for y in x["m"]]; x["books"] = b; x["chapters"] = sum(map(len, b.values()))
        top = {i for n in BK for i, x in sorted(((i, x) for i, x in E.items() if n in x["books"] and x["look"]), key=lambda t: (-len(t[1]["books"][n]), t[0]))[:3] if len(x["books"][n]) >= 2 or len(BK[n]["text"]) < 4}
        for i, x in E.items():
            prim = i in top or any(len(c) >= .3 * len(BK[n]["text"]) and len(c) > 1 for n, c in x["books"].items()); b = {str(n): {"chapters": len(c), "first": min(c)} for n, c in sorted(x["books"].items())}; cites = list({(y["book"], y["paragraph"]): 0 for y in x["m"] if y["look"]})[:4]
            if i in known: k = json.loads(json.dumps(known[i])); k["books"].update(b); k["mentions"] += x["chapters"]; k["tier"] = "primary" if prim else k["tier"]; items[i] = k
            elif x["look"] and (prim or x["chapters"] >= (3 if len(J) > 12 else 2)): items[i] = {"id": i, "type": kind, "name": x["name"], "tier": "primary" if prim else "minor", "look": x["look"], "mentions": x["chapters"], "books": b, "cites": [{"book": n, "p": q} for n, q in cites]}
        for i, x in known.items(): items.setdefault(i, x)
        j.tick()
    # characters as the page shows them
    cast = {i: json.loads(json.dumps(x)) for i, x in base.items() if x["type"] == "character"}; line = lambda l, **k: {**k, "text": l["text"], "cite": (l["cites"] or [""])[0]}
    for n, C in people.items():
        for i, c in C.items():
            if c["tier"] == "background" and i not in cast: continue
            x = cast.setdefault(i, {"id": i, "type": "character", "name": reg[i]["name"], "tier": "minor", "age": c["age"], "books": {}, "mentions": 0, **({"group": True} if c.get("group") else {})}); x["tier"] = "primary" if c["tier"] == "major" else x["tier"]; x["mentions"] += c["mentions"]; x["age"] = reg[i]["age"]
            ss = [s for s in SC[n] if i in s["present"]]; keep = [l for l in LK[n].get(i, []) if l["kind"] in ("standing", "permanent")]
            x["books"][str(n)] = {"scenes": len(ss), "first": ss[0]["chapter"] if ss else "", "looks": [line(l, slot=l["slot"]) for l in keep if l["start_basis"] != "happens"][:40], "changes": [line(l, **{"from": l["start"].split(".")[0], "at": BK[n]["text"][l["start"].split(".")[0]]["label"]}) for l in keep if l["start_basis"] == "happens"][:40]}
    items = {**cast, **items}
    # 5. the moment to draw in every scene
    J3 = [(n, s) for n in BK for s in SC[n] if s["ps"]]; j.step("moments", len(J3))
    def moment(a):
        n, s = a; T = BK[n]["text"][s["chapter"]]; txt = "\n".join(T["paragraphs"][k] for k in s["ps"])[:24000]; li = lambda t: "\n".join(f"{x['id']}: {x['name']}" for x in items.values() if x["type"] == t and str(n) in x["books"])
        if len(txt.split()) < 25: return None
        try: r = j.ask(WRITER, MOMENT, f"SUMMARY: {s['summary']}\nPLACE: {s['location']}\nCHARACTERS PRESENT: {', '.join(s['present']) or 'none named'}\nOTHERS: {', '.join(s['others'])}\n\nLOCATION LIST\n{li('location')}\n\nOBJECT LIST\n{li('object')}\n\nSCENE TEXT\n{txt}", MOMENT_S)
        except RuntimeError: j.bad["moments"] += 1; return None
        ok = lambda i, t: i in items and items[i]["type"] == t
        return {"id": f"sc-{n}-{s['id'].replace('.', '-')}", "book": n, "chapter": s["chapter"], "label": T["label"], "place": s["location"], "summary": s["summary"], "title": r["title"], "moment": r["moment"], "extras": r["extras"], "cast": [i for i in r["cast"] if i in s["present"]][:5], "location": r["location"] if ok(r["location"], "location") else "", "objects": [i for i in r["objects"] if ok(i, "object")][:3], "looks": s["looks"]}
    new = [x for x in j.each(moment, J3) if x]
    # 6. outfits, from what people wear in each scene
    known = library.load(f"{library.SITE}/data/{pid}-outfits.json", {}) if frozen else {}; who = [x for x in items.values() if x["type"] == "character" and any(x["id"] in s["looks"] for s in new)]; j.step("outfits", len(who))
    def outfits(x):
        i = x["id"]; sig = {}; have = known.get(i, [])
        for s in new:
            l = (s["looks"].get(i) or {}).get("look", {}); k = tuple(l.get("clothing") or []) + tuple("badge/armor: " + t for t in l.get("accessories") or [] if re.search(r"\b(badge|armou?r|sash|cloak|hat|hood|mask|gauntlets?|gloves|belt|helmet|crown)\b", t, re.I) and not re.search(r"pack|carried|pocket", t, re.I))
            if k: sig.setdefault(k, []).append(s["id"])
        if not sig: return i, have
        K = list(sig); q = f"CHARACTER: {x['name']}\n\n" + ("KNOWN OUTFITS\n" + "\n".join(f"{o['id']}: {o['name']}. {o['look']}" for o in have) + "\n\n" if have else "") + "\n".join(f"{n}. ({len(sig[k])} scenes, book {sig[k][0].split('-')[1]}) " + " | ".join(k) for n, k in enumerate(K))
        try: r = j.ask(WRITER, OUTFITS, q, OUTFITS_S, "medium")["outfits"]
        except RuntimeError: j.bad["outfits"] += 1; return i, have
        out = [json.loads(json.dumps(o)) for o in have]; used = set(); add = []; order = lambda s: (int(s.split("-")[1]), s)
        for o in r:
            st = [n for n in o["states"] if 0 <= n < len(K) and n not in used]; used |= set(st); sc = [s for n in st for s in sig[K[n]]]; same = next((h for h in out if h["id"] == o["same_as"]), None)
            if same: same["scenes"] = sorted(set(same["scenes"]) | set(sc), key=order); same["books"] = sorted({int(s.split("-")[1]) for s in same["scenes"]})
            elif len(sc) > (1 if len(new) > 40 else 0): add.append({"name": o["name"], "look": o["look"], "scenes": sorted(sc, key=order), "books": sorted({int(s.split("-")[1]) for s in sc})})
        add.sort(key=lambda o: order(o["scenes"][0])); was = {norm(o["name"]): o["id"] for o in (library.load(path(f"data/{pid}-outfits.json"), {}) or {}).get(i, [])}; ids = {o["id"] for o in out}; c = len(out)
        for o in add:
            k = was.get(norm(o["name"]), "")
            while not k or k in ids: c += 1; k = f"of-{i}-{c}"
            o["id"] = k; ids.add(k)
        return i, out + add
    OF = {**known, **{i: L for i, L in j.each(outfits, who) if L}}
    L = [x for x in items.values() if x["type"] == "location"]; j.step("parts", len(L)); PL = {**(library.load(f"{library.SITE}/data/{pid}-places.json", {}) if frozen else {})}
    PL.update(parts(j, L, new, raw, PL, library.load(path(f"data/{pid}-places.json"), {}) or {}))
    # every cited description of those places and objects, listed by book like a character's
    things = {n: [(x["id"], x["name"], x["type"]) for x in items.values() if x["type"] != "character" and str(n) in x["books"]] + [(o["id"], f"{o['name']}, inside {items[i]['name']}", "place") for i, L in PL.items() if i in items for o in L if n in o["books"]] for n in BK}
    F = says(j, things, [(n, c, T) for n, b in BK.items() for c, T in b["text"].items()])
    for (i, n), f in F.items():
        if i in items: items[i]["books"].setdefault(str(n), {}).update(f)
    for L in PL.values():
        for o in L: o["says"] = {**o.get("says", {}), **{str(n): F[(o["id"], n)] for n in BK if (o["id"], n) in F}}
    # 7. the twelve scenes that matter most in each book
    j.step("keys", len(BK))
    def keys(n):
        L = [s for s in new if s["book"] == n]
        if not L: return
        try: r = j.ask(JUDGE, KEYS, "\n".join(f"{s['id']} | {s['title']} | {s['summary']} | {s['moment'][:160]}" for s in L), obj(picks=arr(obj(id=S, why=S))), "medium")["picks"]
        except RuntimeError: j.bad["keys"] += 1; return
        ok = {s["id"]: s for s in L}; k = 0
        for x in r[:12]:
            if x["id"] in ok and "key" not in ok[x["id"]]: k += 1; ok[x["id"]].update(key=k, why=x["why"])
    j.each(keys, list(BK))
    # 8. tone and a suggested style from the library
    j.step("style", 1); st = {}
    if not frozen:
        sm = []
        for n, b in BK.items():
            T = list(b["text"].items()); m = len(T)
            for k in sorted({0, m // 5, 2 * m // 5, 3 * m // 5, 4 * m // 5, m - 1})[:6 if len(BK) > 3 else 9]: q = list(T[k][1]["paragraphs"].values()); a = 2 if k % 2 == 0 and len(q) > 12 else len(q) // 2; sm.append(f"[book {n} {T[k][0]}] " + " ".join(" ".join(q[a:a + 9]).split()[:260]))
        import styles; lib = [x for x in styles.lay("data/styles.json", library.load(f"{library.SITE}/data/styles.json", [])) if not x.get("hidden") and x.get("state", "ready") == "ready"]
        try: st = j.ask(TONE, STYLE, "SAMPLES\n" + "\n\n".join(sm) + "\n\nSCENES\n" + "\n".join(f"{s['title']}: {s['summary']} ({s['place']})" for s in new if s.get("key"))[:9000] + "\n\nLIBRARY\n" + "\n".join(f"{x['key']} | {x['name']} | {x['line']}" for x in lib), STYLE_S, "medium")
        except RuntimeError: j.bad["style"] += 1
        if st.get("recommended") not in {x["key"] for x in lib}: st.pop("recommended", None)
    j.tick(); told = library.load(path(f"data/{pid}-about.json"), {}) or {}
    # keep anything that already has pictures or a decision, even if this build didn't find it again
    with library.LOCK: S0 = library.STORE; held = {x["item"] for x in S0["pics"].values() if x["project"] == pid} | {k.split("~")[2] for k in S0["decisions"] if k.startswith(pid + "~")}
    for i, x in old.items():
        if i in held and i not in items: items[i] = x
    full0 = library.load(f"{library.SITE}/prompts/{pid}-scenes.json", []) if frozen else []; page0 = library.load(f"{library.SITE}/data/{pid}-scenes.json", {}) if frozen else {}; ids = {s["id"] for s in new} | {s["id"] for s in full0}
    lost = [s for s in library.load(path(f"prompts/{pid}-scenes.json"), []) if s["id"] in held and s["id"] not in ids]
    order = lambda s: (s["book"], s["id"]); full = sorted(full0 + new + lost, key=order); names = {**{i: x["name"] for i, x in items.items() if x["type"] == "character"}, **(page0.get("names") or {})}
    for s in full: [names.setdefault(i, d["name"]) for i, d in s["looks"].items()]
    page = sorted((page0.get("scenes") or []) + [{k: v for k, v in s.items() if k != "looks"} for s in new + lost], key=order); d = f"{OUT}/{pid}"; os.makedirs(d, exist_ok=True)
    told = about(j, pid, items, full, p, told); how_old(j, pid, items, full, p); family(j, items, told); hair_for(j, items, full, OF); time_moves(j, pid, items, full, p); body_forms(j, items, full, old); by = {s["id"]: s.get("ages") for s in full}
    for s in page: s.pop("ages", None); s.update({"ages": by[s["id"]]} if by.get(s["id"]) else {})
    if j.stop: raise Stopped()
    L = sorted(items.values(), key=lambda x: (("character", "location", "object").index(x["type"]), -x["mentions"], x["id"])); c = collections.Counter(x["type"] for x in L)
    library.dump(d + "/full.json", full); library.dump(d + "/scenes.json", {"names": names, "scenes": page}); library.dump(d + "/outfits.json", OF); library.dump(d + "/places.json", PL); library.dump(d + "/about.json", told); library.dump(d + "/items.json", L)
    m = {**meta(pid), "at": time.time(), "books": {str(n): sig(pid, n) for n in BK}, "titles": p["books"], "counts": {"character": c["character"], "location": c["location"], "object": c["object"], "scene": len(page), "part": sum(map(len, PL.values()))}}
    if st.get("scene"): m["scene"] = st["scene"]
    if st.get("recommended"): m["recommended"] = st["recommended"]; m["why"] = st["why"]
    library.dump(d + "/meta.json", m); lack = sum(j.bad.values()); j.st["notes"] = ([f"{sum(missing.values())} chapters haven't been read, so they aren't in the tabs yet."] if missing else []) + ([f"{lack} small part{'s' if lack > 1 else ''} got no answer from a model and {'were' if lack > 1 else 'was'} skipped. Build again to fill {'them' if lack > 1 else 'it'} in."] if lack else [])
def sig(pid, n): return hashlib.sha256(json.dumps(sorted((c, v["run"]) for (p, b, c), v in dict(reader.LAST).items() if p == pid and b == str(n) and v.get("run"))).encode()).hexdigest()[:12]
def stale(pid):
    """Whether anything was read, added or moved since the tabs were built."""
    m = meta(pid); p = library.find(pid)
    if not p: return False
    now = {str(n): sig(pid, n) for n in range(1, len(p["books"]) + 1) if any(k[0] == pid and k[1] == str(n) and v.get("run") for k, v in list(reader.LAST.items())) and (not p.get("static") or n in p["added"])}
    return bool(m) and (m["books"] != now or m["titles"] != p["books"]) or not m and bool(now) and bool(p.get("static"))
def active(pid): return pid in RUN and RUN[pid].st["state"] in ("waiting", "working")
def start(pid, more=False):
    """`more`: something new was read, so if a build is already going, run another one after it."""
    if not KEY: return 503, "Building isn't set up here."
    p = library.find(pid)
    if not p: return 404, "That project isn't here."
    with CV:
        if active(pid): RUN[pid].more = more or getattr(RUN[pid], "more", False); return 202, {"ok": 1}
        if not any(k[0] == pid and v.get("run") and (not p.get("static") or int(k[1]) in p["added"]) for k, v in list(reader.LAST.items())): return 400, "Read some chapters first, then build the tabs."
        RUN[pid] = Job(pid); RUN[pid].save(); threading.Thread(target=work, args=(pid, RUN[pid]), daemon=True).start()
    return 202, {"ok": 1}
def stop(pid):
    with CV:
        if active(pid): RUN[pid].stop = True; RUN[pid].st["stopping"] = True
    return 200, {"ok": 1}
def status(pid):
    st = RUN[pid].st if pid in RUN else library.load(f"{WORK}/{pid}/status.json", {}); m = meta(pid); return {**st, "names": STEPS, "built": m.get("at"), "counts": m.get("counts"), "stale": stale(pid) if not active(pid) else False}
def forget(pid):
    import extra; extra.forget(pid)
    RUN.pop(pid, None); shutil.rmtree(f"{OUT}/{pid}", True); shutil.rmtree(f"{WORK}/{pid}", True)
def work(pid, j):
    """Builds one project. Each has its own thread, so projects build side by side."""
    t0 = time.time(); j.st.update(state="working", at=t0); j.save()
    try: build(j); j.st.update(state="done", error=""); import extra; extra.rebuilt(pid)
    except Stopped: j.st.update(state="stopped", error="")
    except ValueError as x: j.st.update(state="failed", error=str(x)[:200])
    except RuntimeError as x: j.st.update(state="failed", error=f"The model didn't answer: {x}. What's finished is kept, so trying again picks up from here.")
    except Exception as x:
        import traceback; traceback.print_exc(); j.st.update(state="failed", error="Something went wrong while putting it together. What's finished is kept, so trying again picks up from here.")
    j.st.update(secs=round(time.time() - t0), usd=round(j.usd, 3), end=time.time()); j.st.pop("stopping", None); j.save(); j.pool.shutdown(wait=False, cancel_futures=True); print("build", pid, j.st["state"], j.st["secs"], "s", round(j.usd, 2), dict(j.bad), flush=True)
    if getattr(j, "more", False) and j.st["state"] != "stopped": start(pid)
def begin():
    for pid in os.listdir(WORK):   # a restart carries on where it stopped
        if library.load(f"{WORK}/{pid}/status.json", {}).get("state") in ("waiting", "working") and library.find(pid): RUN[pid] = Job(pid); threading.Thread(target=work, args=(pid, RUN[pid]), daemon=True).start()
