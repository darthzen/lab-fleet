"""Tapestry approvals: one page for every project, with its choices kept on a volume.
Standard library only. The page, book data and pictures live in /data/site and are
copied in out of band (this repo is public; the books are not). See templates/approvals.yaml."""
import base64, hashlib, hmac, json, os, re, secrets, threading, time, urllib.parse, urllib.request
import signal
import builder, extra, styles, library
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
D = os.environ.get("DATA_DIR", "/data"); SITE = os.path.realpath(D + "/site"); UP = D + "/uploads"; DB = D + "/db.json"
PIN = os.environ.get("APPROVALS_PIN", "").strip()  # unset: no sign-in
KEY = os.environ["APPROVALS_KEY"].encode()
if len(KEY) < 32: raise SystemExit("APPROVALS_KEY (32+ chars) is required")
OR_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip(); MODEL = os.environ.get("RENDER_MODEL", "google/gemini-nano-banana-3"); DAILY = int(os.environ.get("RENDER_DAILY_MAX", "150"))
TOKEN = hmac.new(KEY, b"session:" + PIN.encode(), hashlib.sha256).hexdigest()
COLL = ("state", "decisions", "pics", "requests", "scenes"); LOCK = threading.Lock(); FAILS = {}
MIME = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".json": "application/json"}
os.makedirs(UP, exist_ok=True)
try: STORE = json.load(open(DB))
except FileNotFoundError: STORE = {"rev": 1, **{c: {} for c in COLL}}
for c in (*COLL, "projects"): STORE.setdefault(c, {})
for v in STORE["requests"].values():
    if v.get("status") == "drawing" and not v.get("ask"): v.update(status="failed", error="The page restarted while this was being drawn. Try again.")
HEAD = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="robots" content="noindex"><meta name="theme-color" content="#121214"><meta name="apple-mobile-web-app-title" content="Tapestry"><link rel="icon" href="/icon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="/icon.png"><style>body{margin:0}img{max-width:100%}[hidden]{display:none!important}</style></head><body>'
# Gives the page the same small storage interface it uses on claude.ai, backed by this server.
SHIM = """<script>window.TAPESTRY_HOSTED=true;{
const C=['state','decisions','pics','requests','scenes'],L={};let last=null,rev=0,t;
const j=async(m,u,b)=>{const r=await fetch(u,{method:m,headers:{'content-type':'application/json'},body:b&&JSON.stringify(b)});if(r.status===401)location.reload();if(!r.ok)throw{code:'unavailable',message:await r.text()};return r.json()};
const emit=()=>C.forEach(c=>L[c]?.({docs:Object.entries(last[c]).map(([id,d])=>({id,data:()=>d})),metadata:{fromCache:false}}));
const pull=async()=>{clearTimeout(t);try{const r=await j('GET','/api/all?rev='+rev);if(r.state){last=r;rev=r.rev;emit()}}catch{t=setTimeout(pull,1500);return}t=setTimeout(pull,document.hidden?30000:Object.values(last?.requests||{}).some(x=>x.status==='drawing')?1500:5000)};window.TAPESTRY_PULL=()=>{if(last)pull()};
const id=p=>'/api/'+p.split('/').map(encodeURIComponent).join('/');
const db={collection:c=>({onSnapshot:f=>{L[c]=f;if(last)emit();else if(Object.keys(L).length===C.length)pull()}}),doc:p=>({set:async d=>{await j('PUT',id(p),d);await pull()},delete:async()=>{await j('DELETE',id(p));await pull()}})};
const assets={upload:async b=>{const r=await fetch('/api/upload',{method:'POST',headers:{'content-type':'application/octet-stream'},body:b});if(!r.ok)throw{code:r.status===413?'too_large':r.status===415?'unsupported_type':'upstream_error',message:await r.text()};return r.json()}};
document.addEventListener('visibilitychange',()=>document.hidden||!last||pull());
window.TAPESTRY_RENDER=__RENDER__&&(async b=>{const r=await fetch('/api/render',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(b)});if(!r.ok)throw new Error(await r.text());await pull()});
window.claude={use:async n=>n==='db'?db:n==='assets'?assets:null};
navigator.serviceWorker?.getRegistrations().then(r=>r.forEach(x=>x.unregister())).catch(()=>{});
}</script>"""
LOGIN = HEAD + """<title>Tapestry</title><style>body{min-height:100vh;display:grid;place-items:center;background:#121214;color:#fff;font:18px/1.5 system-ui,sans-serif}form{display:grid;gap:16px;width:min(340px,88vw)}h1{margin:0;font-size:32px;line-height:1.1}input,button{font:inherit;min-height:60px;border:0;border-radius:10px;padding:8px 16px;width:100%;box-sizing:border-box}input{font-size:30px;letter-spacing:.3em;text-align:center}button{background:#ffc53d;color:#24102e;font-weight:700}p{margin:0;min-height:1.5em}</style>
<form><img src="/icon.svg" alt="" width="84" height="84"><h1>Tapestry</h1><label for="p">Enter your PIN</label><input id="p" type="password" inputmode="numeric" autocomplete="current-password" autofocus><button>Open</button><p role="status"></p></form>
<script>navigator.serviceWorker?.getRegistrations().then(r=>r.forEach(x=>x.unregister())).catch(()=>{});document.querySelector('form').onsubmit=async e=>{e.preventDefault();const r=await fetch('/login',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({pin:p.value})}).catch(()=>null);if(r?.ok)location.reload();else{document.querySelector('[role=status]').textContent=r?.status===429?'Too many tries. Wait 15 minutes.':r?"That PIN isn't right.":"Couldn't connect. Try again.";p.value='';p.focus()}}</script>"""
ICON = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><rect width="128" height="128" rx="28" fill="#17151a"/><rect x="16" y="22" width="96" height="13" rx="6.5" fill="#d9583f"/><rect x="16" y="40" width="96" height="13" rx="6.5" fill="#e0a13a"/><rect x="16" y="58" width="96" height="13" rx="6.5" fill="#3f8f8a"/><path d="M39.5 73.75h13V105.5a6.5 6.5 0 0 1 -13 0z" fill="#efe3c4"/><rect x="36.75" y="19.25" width="18.5" height="18.5" fill="#17151a"/><rect x="36.75" y="55.25" width="18.5" height="18.5" fill="#17151a"/><rect x="39.5" y="22" width="13" height="16.35" fill="#efe3c4"/><rect x="39.5" y="55.5" width="13" height="18.85" fill="#efe3c4"/><path d="M57.5 73.75h13V105.5a6.5 6.5 0 0 1 -13 0z" fill="#efe3c4"/><rect x="54.75" y="37.25" width="18.5" height="18.5" fill="#17151a"/><rect x="57.5" y="37.5" width="13" height="18.85" fill="#efe3c4"/><path d="M75.5 73.75h13V105.5a6.5 6.5 0 0 1 -13 0z" fill="#efe3c4"/><rect x="72.75" y="19.25" width="18.5" height="18.5" fill="#17151a"/><rect x="72.75" y="55.25" width="18.5" height="18.5" fill="#17151a"/><rect x="75.5" y="22" width="13" height="16.35" fill="#efe3c4"/><rect x="75.5" y="55.5" width="13" height="18.85" fill="#efe3c4"/></svg>"""   # a T woven from threads
SW = "self.addEventListener('install',()=>self.skipWaiting());self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(k=>Promise.all(k.map(x=>caches.delete(x)))).then(()=>self.registration.unregister())));"
def kind(b):
    if b[:8] == b"\x89PNG\r\n\x1a\n": return ".png"
    if b[:3] == b"\xff\xd8\xff": return ".jpg"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP": return ".webp"
def write():
    STORE["rev"] += 1; tmp = DB + ".tmp"
    with open(tmp, "w") as f: json.dump(STORE, f); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, DB)
CACHE = {}
def data(path):
    f = builder.path(path); m = re.match(r"(?:data|prompts)/([a-z0-9-]+?)(?:-scenes|-places)?\.json$", path); x = m and extra.file(m.group(1)); own = bool(x) and os.path.exists(x)
    t = (os.path.exists(f) and os.path.getmtime(f), own and os.stat(x).st_mtime_ns)
    if not t[0] and not (own and path.endswith("-places.json")): raise FileNotFoundError(f)
    if path.endswith("/styles.json"): t = (*t, os.path.exists(styles.F) and os.stat(styles.F).st_mtime_ns)
    if CACHE.get(path, (0,))[0] != t and path.endswith("/styles.json"): CACHE[path] = (t, styles.lay(path, json.load(open(f, encoding="utf-8"))))
    if CACHE.get(path, (0,))[0] != t: b = json.load(open(f, encoding="utf-8")) if t[0] else {}; CACHE[path] = (t, extra.lay(path, b) if own else b)
    return CACHE[path][1]
class Refs(list):
    """The pictures a drawing was made from, and which picture of which thing each one was."""
    size = ""
    def __init__(self, files=(), used=None): super().__init__(files); self.used = used or {}
def chosen(project, style, it, book):
    """Which picture stands for this thing in this style: the approved one, else its newest, best from the same book. The page has the same rule."""
    d = STORE["decisions"].get(f"{project}~{style}~{it['id']}", {}); ref = d.get("picture") if d.get("status") == "approved" else None
    if not ref:
        P = sorted((p for p in STORE["pics"].values() if p["project"] == project and p["style"] == style and p["item"] == it["id"]), key=lambda p: (str(p.get("book")) == str(book), p["at"]))
        ref = P[-1]["asset"] if P else ((it.get("art") or {}).get(style) or [None])[0]
    return ref or ""
def picture(project, style, it, book):
    ref = chosen(project, style, it, book)
    return shot(ref)
def shot(ref):
    if not ref: return None
    if re.fullmatch(r"[0-9a-f]{32}", ref): f = next((f"{UP}/{ref}{e}" for e in (".png", ".jpg", ".webp") if os.path.exists(f"{UP}/{ref}{e}")), None)
    else: f = os.path.realpath(f"{SITE}/{ref}"); f = f if f.startswith(SITE + os.sep) and os.path.exists(f) else None
    return f
def outfits(project):
    try: return data(f"data/{project}-outfits.json")
    except FileNotFoundError: return {}
def places(project):
    try: return data(f"data/{project}-places.json")
    except FileNotFoundError: return {}
def said(books, first="", cap=26):
    """The lasting, cited facts about a place or object, from the asked-for book first."""
    out = []
    for n in sorted(books, key=lambda n: (n != first, int(n))): out += [l["text"] for l in books[n].get("looks", []) if not l.get("moment") and l["text"] not in out]
    return ("\n\nFacts from the text, follow every one:\n- " + "\n- ".join(out[:cap])) if out else ""
def inner(project, item, style, note):
    """A place inside a larger one, matching the larger one's picture when there is one."""
    i, o = next((i, o) for i, L in places(project).items() for o in L if o["id"] == item); it = next(x for x in data(f"data/{project}.json") if x["id"] == i); f = picture(project, style, it, o["books"][0]); own = data("prompts/locked.json").get(project, {}).get(style) or data("prompts/styles.json")[style]
    t = f"Create one finished book illustration.\n\nART STYLE: {own}\n\nPLACE: {o['look']}{said(o.get('says') or {})}\n\nThis place is inside a larger one, {it['name']}: {it['look'][:400]}" + ("\n\nReference image 1 shows the larger place from outside or as a whole. Use it only so that materials, colours and the feel of the world match. Do not repeat its view: draw the smaller place described above, seen from within it." if f else "\n\nDraw the smaller place, seen from within it, not the larger one.")
    return t + "\n\nShow only the place itself: no people, no creatures. Keep anything not described plain." + (f"\n\nCHANGES ASKED FOR: {note}" if note else "") + "\n\nNo text, lettering, signature or seal.", "3:2", Refs([f], {i: chosen(project, style, it, o["books"][0])}) if f else []
def look_of(project, style, plain=False):
    """The style's wording. A glamorous style also has a plain version, used whenever anyone in the picture is young or of unknown age."""
    T = data("prompts/styles.json"); return (plain and T.get(style + "~plain")) or data("prompts/locked.json").get(project, {}).get(style) or T[style]
def outfit(project, item, style, note):
    """The same person as in their main picture, wearing one of their outfits."""
    c, o = next((c, o) for c, L in outfits(project).items() for o in L if o["id"] == item)
    it = next(x for x in data(f"data/{project}.json") if x["id"] == c); f = picture(project, style, it, o["books"][0])
    if not f: raise ValueError("no main picture")
    n = str(o["books"][0]); now = body_in(project, it, o["scenes"]); _, usual = forms(project, it); alt = now if now and now is not usual else None; f2 = alt and picture(project, style, alt, n); f = f2 or f; age, young = drawn(project, it, n); own = look_of(project, style, young); h = (o.get("hair") or {}).get("text")
    fin = o.get("finish") or ""; sh = (o.get("shoes") or {}).get("text")
    t = f"Create one finished book illustration.\n\nART STYLE: {own}\n\nReference image 1 shows a character in different clothes. Use it ONLY for who they are: the same face, {'hair colour and length' if h else 'hair'}, skin, build, marks{'' if now else ' and any unusual body parts'}, in the same art style. Nothing else carries over. Every piece of clothing, the belt, anything hanging from it, the footwear{', the hairstyle' if h else ''} and the background in the reference belong to another outfit and must not appear.\n\n" + (f"THEIR BODY WHILE THEY WEAR THIS, MOST IMPORTANT: {now['body']} Follow this wherever the reference shows something else, and keep the difference in plain view: no sleeve or glove hides it.\n\n" if now else "") + (f"AGE: {age}\n\n" if age else "") + f"OUTFIT, from the book: {o['look']}\n\n" + (f"HOW IT IS MADE: {fin}\n\n" if fin else "") + (f"HAIR, done for this outfit: {h} Draw this hairstyle clearly, in place of the one in the reference, as the style's own version of it. If it is put up, no loose strands hang over the face or shoulders.\n\n" if h else "") + (f"ON THE FEET: {sh} Show them: let the hem clear the toes.\n\n" if sh else "") + "The clothes must look exactly as rich or as poor as described, even where the art style is grim: a fine gown is spotless, sumptuous and regal. Where the description leaves a gap, fill it at the same level of finery, and keep them fully dressed. One full-length figure from head to feet, three-quarter front view, standing the way someone dressed like this would, on a quiet plain ground."
    if young: t += " This may be a young person: draw them at the age shown, fully covered by the clothes described, with a neutral natural pose and no glamour styling."
    return t + (f"\n\nCHANGES ASKED FOR: {note}" if note else "") + "\n\nNo text, lettering, signature or seal.", "3:4", Refs([f], {alt["id"]: chosen(project, style, alt, n)} if f2 else {c: chosen(project, style, it, o["books"][0]), **({alt["id"]: ""} if alt else {})})
def then(project, it, scene):
    """The age someone is in one scene when that differs from the rest of the book: typed on the scene, else found in the text. -> (text, years or 0) or None"""
    if not it or not scene: return None
    said = str((STORE["state"].get(project, {}).get("ages") or {}).get(f"{it['id']}~{scene['id']}") or "").strip()[:80]; a = (scene.get("ages") or {}).get(it["id"]); m = re.search(r"\d+", said)
    return (said, int(m[0]) if m else 0) if said else (a["text"], a["years"]) if a else None
def drawn(project, it, book, scene=None):
    """The age to draw someone at: in this scene if it has its own, else what was typed on the card for the book, else what the build settled. -> text, whether they may be young"""
    t = then(project, it, scene)
    if t: return t[0], drawn(project, it, book)[1] or 0 < t[1] < 18
    d = ((it or {}).get("books", {}).get(str(book)) or {}).get("drawn") or {}; said = str((STORE["state"].get(project, {}).get("ages") or {}).get(f"{it['id']}~{book}") or "").strip()[:80] if it else ""
    young = d["young"] if d else (it or {}).get("age") != "adult"; m = re.search(r"\d+", said)
    return said or d.get("text", ""), young or bool(m and int(m[0]) < 18)   # typing an older age changes the drawing, never the rules for someone the book says is young
def aged(project, it, book, look, scene=None):
    """Someone's look in one scene, with the age they are for most of the book in place of every stray remark about it."""
    d = ((it or {}).get("books", {}).get(str(book)) or {}).get("drawn") or {}; text, _ = drawn(project, it, book, scene)
    if not text: return look
    was = look.get("age") or []; old = [t for t in was if t in d.get("other", [])]; drop = set(d.get("drop", []))
    return {**{k: [t for t in v if t not in drop] for k, v in look.items()}, "age": old if was and len(old) == len(was) and not then(project, it, scene) else [text]}
def forms(project, it):
    """Someone's bodies through the story, when there is more than one, and the one shown by default."""
    F = (it or {}).get("forms") or []; k = (STORE["state"].get(project, {}).get("main") or {}).get((it or {}).get("id")); return F, next((o for o in F if o["id"] == k), None) or next((o for o in F if o.get("main")), None)
def body_in(project, it, scenes=(), book=""):
    """Their body in these scenes, or for most of a book: the form that fits most of them."""
    F, m = forms(project, it)
    if not F: return None
    n = {o["id"]: len(set(scenes) & set(o["scenes"])) if scenes else sum(s.split("-")[1] == str(book) for s in o["scenes"]) for o in F}; best = max(F, key=lambda o: (n[o["id"]], o is m)); return best if n[best["id"]] else m
def changed(project, item, style, note):
    """The same person as in their main picture, in the same clothes, with the body they have at another time."""
    it = next(x for x in data(f"data/{project}.json") if x["type"] == "character" and any(o["id"] == item for o in x.get("forms") or [])); o = next(o for o in it["forms"] if o["id"] == item); _, m = forms(project, it); b = str(o["books"][0]); f = picture(project, style, it, b)
    if not f: raise ValueError("no main picture")
    age, young = drawn(project, it, b); own = look_of(project, style, young)
    t = f"Create one finished book illustration.\n\nART STYLE: {own}\n\nReference image 1 shows a character. Draw the SAME person at another time in the story, in the same art style and much the same clothes: identical face, hair and skin.\n\nWHAT IS DIFFERENT NOW, MOST IMPORTANT, their body: {o['body']}\n\n" + (f"In the reference their body may be drawn as it is at another time ({m['body']}). Do not copy that part. " if m and m is not o else "") + "Draw every part of the body exactly as described above and make the difference plain to see: cut, roll or pin a sleeve, glove or collar out of the way if it would hide it.\n\n" + (f"AGE: {age}\n\n" if age else "") + "One full-length figure from head to feet, three-quarter front view, turned so the changed part faces us, standing naturally, on a quiet plain ground."
    if young: t += " This may be a young person: draw them at the age shown, in ordinary, fully covering clothes, with a neutral natural pose and no glamour styling."
    return t + (f"\n\nCHANGES ASKED FOR: {note}" if note else "") + "\n\nNo text, lettering, signature or seal.", "3:4", Refs([f], {it["id"]: chosen(project, style, it, b)})
def main_hair(project, it, book):
    """How the hair and shoes go with the clothes of the main picture, which are the ones first worn in that book."""
    L = [(min(s for s in o["scenes"] if s.split("-")[1] == str(book)), o) for o in outfits(project).get(it["id"], []) if any(s.split("-")[1] == str(book) for s in o["scenes"])]
    o = min(L, key=lambda x: x[0])[1] if L else {}; return "".join(f"\n- {k}, unless a fact above says otherwise: {(o.get(f) or {}).get('text')}" for k, f in (("Hair", "hair"), ("Footwear", "shoes")) if (o.get(f) or {}).get("text"))
def revise(project, item, style, book, note, ref):
    """The picture someone asked to change, drawn again with their note built in. -> what prompt() gives, with that picture as the last reference"""
    p = next((p for p in STORE["pics"].values() if p["asset"] == ref and p["project"] == project and p["item"] == item), None); known = p or any(ref in (x.get("art") or {}).get(style, []) for x in data(f"data/{project}.json") if x["id"] == item); f = shot(ref) if known and note else None
    text, ar, *r = prompt(project, item, style, book, "" if f else note)
    if not f: return (text, ar, *r)
    refs = r[0] if r else Refs(); refs = refs if isinstance(refs, Refs) else Refs(refs); refs.append(f)
    return text + f"\n\nTHIS IS A REDRAW. Reference image {len(refs)} is the last version of this same picture. Draw it again with these changes fully and clearly made:\n\nCHANGES ASKED FOR, MOST IMPORTANT: {note}\n\nWhere a change disagrees with the description above, the change wins, except that anything said above about young people always holds. Everything the changes don't touch stays as it is in reference image {len(refs)}: the same face, pose, framing, background, colours and art style.", ar, refs
ORDER = ("age", "body", "height", "build", "skin", "face", "hair", "eyes", "marks", "clothing", "condition", "other", "accessories")
def moment(project, item, style, note):
    """One picture of a moment: its people, place and things come from the pictures already made of them."""
    items = {x["id"]: x for x in data(f"data/{project}.json")}; full = {x["id"]: x for x in data(f"prompts/{project}-scenes.json")}
    base = full.get(item, {}); s = {**base, **STORE["scenes"].get(f"{project}~{item}", {}), "id": item}; book = str(s.get("book") or "")
    if not str(s.get("moment") or "").strip(): raise ValueError("nothing described")
    refs = Refs(); lines = []; young = False
    def ref(it, what):
        f = picture(project, style, it, book) if len(refs) < 8 else None
        if f or len(refs) < 8: refs.used[it["id"]] = chosen(project, style, it, book)
        if f: refs.append(f); return f"Reference image {len(refs)} shows {what} {it['name']}."
        return f"There is no reference image of {what} {it['name']}."
    for c in list(s.get("cast") or [])[:6]:
        it = items.get(c); here = (base.get("looks") or {}).get(c)
        if not it and not here: continue
        L = outfits(project).get(c, []); w = (s.get("wear") or {}).get(c); o = next((o for o in L if o["id"] == w), None) or (None if w == "none" else next((o for o in L if item in o["scenes"]), None))
        worn = o if o and picture(project, style, o, book) else None
        if o and not worn: refs.used[o["id"]] = ""
        name = it["name"] if it else here["name"]; young |= drawn(project, it, book, s)[1] if it else here.get("age") != "adult"; now = then(project, it, s); bod = body_in(project, it, [item], book) if it else None; _, usual = forms(project, it); alt = bod if bod and bod is not usual else None
        if here: L1 = aged(project, it, book, here["look"], s); look = [t for k in ORDER for t in (L1.get(k) or [])[:6 if k == "accessories" else 5]]
        else: b = it["books"].get(book) or next(iter(it["books"].values())); d = b.get("drawn") or {}; age = drawn(project, it, book, s)[0]; look = ([age] if age else []) + [l["text"] for l in b["looks"] if not (age and (l.get("slot") == "age" or l["text"] in d.get("drop", []) + d.get("other", [])))][:16]
        if o and not here: look = [t for t in look] + ["wearing: " + o["look"]]
        if o and not now and (o.get("hair") or {}).get("text"): look.insert(1, "hair, unless something here says otherwise: " + o["hair"]["text"])
        af = alt and not worn and picture(project, style, alt, book)
        if alt and not af: refs.used[alt["id"]] = chosen(project, style, alt, book)
        if bod: look.insert(1 if look else 0, "THEIR BODY HERE, over anything a reference shows: " + bod["body"])
        lines.append((ref({**worn, "name": name}, "the character, in the outfit they wear here,") if worn else ref({**alt, "name": name}, "the character, with the body they have here,") if af else ref(it, "the character") if it else f"There is no reference image of {name}.") + (f" This moment happens at another time in their life. Here they are {now[0]}. Draw them clearly at that age, as the same person: the same eyes, skin, natural hair colour and features as the reference, with the face, height and build of that age. Leave out scars, size or anything else that belongs to another age. In this moment: " if now else " Keep the same face, hair, build and age as the reference where there is one. In this moment: ") + "; ".join(look)[:1900])
    L = items.get(s.get("location") or "")
    if L:
        Q = places(project).get(L["id"], []); w = s.get("spot"); o = next((o for o in Q if o["id"] == w), None) or (None if w == "none" else next((o for o in Q if item in o["scenes"]), None))
        if o and picture(project, style, o, book): lines.append(ref({**o, "name": f"{o['name']}, inside {L['name']}"}, "the place where this happens,") + " " + o["look"][:500])
        elif o: refs.used[o["id"]] = ""; lines.append(ref(L, "the larger place") + f" The moment happens in one part of it, {o['name']}: {o['look'][:500]} Show that part, and use the reference only to match materials and colours.")
        else: lines.append(ref(L, "the place") + " " + L["look"][:500])
    for o in list(s.get("objects") or [])[:4]:
        if o in items: lines.append(ref(items[o], "the object") + " " + items[o]["look"][:400])
    own = look_of(project, style, young)
    t = f"Create one finished book illustration of a single moment in a story.\n\nART STYLE: {own}\n\nTHE MOMENT: {s['moment']}" + (f"\nAlso visible: {s['extras']}" if s.get("extras") else "") + "\n\nWHO AND WHAT IS IN IT:\n- " + "\n- ".join(lines or ["only what the moment describes"])
    t += "\n\nThe reference images show how people, places and things look. Do not copy their poses, plain backgrounds or framing: compose a new, dynamic scene with everyone acting as described, sharing one light and one space. Where a reference and the description of this moment differ in clothing or condition, follow the description. Draw each named person once."
    if young: t += " Some of these may be young people: draw them at the age described, fully dressed in ordinary covering clothes, with no glamour styling."
    return t + " Show danger without gore." + (f"\n\nCHANGES ASKED FOR: {note}" if note else "") + "\n\nNo text, lettering, signature or seal. Landscape 3:2.", "3:2", refs
def touch(project, style, f, note):
    """A finished scene with only some of its people or objects brought up to date, everything else left as it is."""
    item = str(f["item"]); old = next(p for p in STORE["pics"].values() if p["asset"] == f["from"] and p["project"] == project and p["style"] == style and p["item"] == item); src = shot(old["asset"])
    items = {x["id"]: x for x in data(f"data/{project}.json")}; full = {x["id"]: x for x in data(f"prompts/{project}-scenes.json")}; base = full.get(item, {}); s = {**base, **STORE["scenes"].get(f"{project}~{item}", {})}; book = str(s.get("book") or "")
    was = old.get("used") or {str(k): str(v) for k, v in (f.get("was") or {}).items()}; refs = Refs([src], dict(was)); refs.size = old.get("size") or "1K"; lines = []; young = False; W = {**{o["id"]: (c, o) for c, L in outfits(project).items() for o in L}, **{o["id"]: (x["id"], o) for x in items.values() for o in x.get("forms") or []}}
    if not src: raise ValueError("no picture")
    for i in dict.fromkeys(str(x) for x in f["swap"]):
        c, o = W.get(i, (i, None)); it = items.get(c); now = chosen(project, style, o or it, book) if it and it["type"] != "location" else ""; new = shot(now)
        if not new: raise ValueError("needs a whole redraw")
        before = shot(was.get(i) or was.get(c)); see = ""
        if before: refs.append(before); see = f" In image 1 it is the one that looks like reference image {len(refs)}."
        refs.append(new); refs.used[i] = now
        if it["type"] == "object": lines.append(f"The object {it['name']}.{see} Make it match reference image {len(refs)}: shape, materials, colours and markings, at the same size, angle and place.")
        else:
            here = (base.get("looks") or {}).get(c) or {}; s0 = {**s, "id": item}; young |= drawn(project, it, book, s0)[1]; now = then(project, it, s0); bod = body_in(project, it, [item], book); wear = "; ".join(here.get("look", {}).get("clothing") or [])
            lines.append(f"The character {it['name']}.{see} Make them match reference image {len(refs)}: " + (f"eyes, skin, natural hair colour and features, but at the age they are in this moment, {now[0]}, with the face, height and build of that age" if now else "face, hair, skin, build, age and marks") + (", and the outfit too" if o and not i.startswith("bf-") else f". Their clothes in this moment: {wear[:400]}" if wear else ". Keep the clothes they wear in image 1") + ". " + (f"Their body in this moment: {bod['body']} " if bod else "") + "Keep their pose, position, size, expression, what they hold and the light on them.")
    if not lines or len(refs) > 13: raise ValueError("needs a whole redraw")
    t = f"Reference image 1 is a finished illustration of this moment: {s.get('moment', '')}\n\nReturn image 1 again with ONLY this changed:\n- " + "\n- ".join(lines) + "\n\nEverything else stays exactly as it is in image 1: same framing, every other person, creature and object, the place, colours, lines and art style. Do not redraw, move, add or remove anything else."
    if young: t += " Some of these may be young people: keep them at the age shown, fully dressed in ordinary covering clothes, with no glamour styling."
    return item, book, t + (f"\n\nALSO ASKED FOR: {note}" if note else "") + "\n\nNo text, lettering, signature or seal.", "3:2", refs
library.begin(STORE, lambda: write(), LOCK)
def prompt(project, item, style, book, note):
    """The picture is asked for from the book's own description, never by name."""
    if item.startswith(("sc-", "my-")): return moment(project, item, style, note)
    if item.startswith("of-"): return outfit(project, item, style, note)
    if item.startswith("bf-"): return changed(project, item, style, note)
    if item.startswith("pl-"): return inner(project, item, style, note)
    if item == "_style":
        scene = library.find(project)["scene"]
        return f"Create one finished book illustration.\n\nART STYLE, MOST IMPORTANT: {data('prompts/styles.json')[style]}\n\nSCENE: {scene}\n\nIf the style limits colour or detail, the style wins. No text, lettering, signature or seal.", "3:2"
    it = next(x for x in data(f"data/{project}.json") if x["id"] == item)
    st = data("prompts/styles.json")[style]; own = json.load(open(f"{SITE}/prompts/locked.json", encoding="utf-8")).get(project, {}).get(style)
    if it["type"] == "character":
        n = book if book in it["books"] else it.get("main") if it.get("main") in it["books"] else next(iter(it["books"])); F, usual = forms(project, it); bod = (body_in(project, it, book=n) if book in it["books"] else usual) if F else None; b = it["books"][n]; age, young = drawn(project, it, n); d = b.get("drawn") or {}; ok = lambda l: not (bod and l.get("slot") == "body") and not (age and (l.get("slot") == "age" or l["text"] in d.get("drop", []) + d.get("other", []))); seen = [l for l in b["looks"] + b["changes"] if ok(l)]; h = main_hair(project, it, n)
        look = "\n".join("- " + l["text"] for l in [l for l in b["looks"] if ok(l)][:30]) or "\n".join("- " + l["text"] for l in seen[:10])
        if not look: raise ValueError("no description")
        what = "CHARACTER, described only by these facts from the book:\n" + (f"- Age: {age}\n" if age else "") + (f"- THEIR BODY, MOST IMPORTANT, in plain view and not hidden by a sleeve or glove: {bod['body']}\n" if bod else "") + look + h + ("\n\nThese facts are about a whole people or kind of creature: draw ONE typical member." if it.get("group") else "") + "\n\nOne full-length figure, three-quarter front view, standing naturally, on a quiet plain ground in the same art style. Follow every fact. Where two outfits or states conflict, use the first listed. Keep anything not described plain."
        pose = data("prompts/styles.json").get(style + "~pose")
        if pose and not young: what = what.replace("One full-length figure, three-quarter front view, standing naturally, on a quiet plain ground in the same art style.", pose).replace(" Keep anything not described plain.", "")
        if young: st = look_of(project, style, True); own = None
        if young: what += " This may be a young person: draw them at the age described, in ordinary, fully covering clothes as described, with a neutral natural pose and no glamour styling."
        ar = "3:4"
    elif it["type"] == "location": what = "PLACE: " + it["look"] + said(it["books"], book) + "\n\nShow only the place itself: no people, no creatures. Keep anything not described plain."; ar = "3:2"
    else: what = "OBJECT: " + it["look"] + said(it["books"], book) + "\n\nShow this one object alone, whole and clear, on a quiet plain ground in the same art style. No people."; ar = "1:1"
    return f"Create one finished book illustration.\n\nART STYLE: {own or st}\n\n{what}" + (f"\n\nCHANGES ASKED FOR: {note}" if note else "") + "\n\nNo text, lettering, signature or seal.", ar
SLOTS = threading.Semaphore(6); BIG = threading.Semaphore(3); MADE = []
def render(k, project, item, style, book, text, ar, refs=(), size="1K"):
    err = "The image model didn't return a picture. Try again."
    with BIG if refs else SLOTS:
        say = [{"type": "text", "text": text}] + [{"type": "image_url", "image_url": {"url": f"data:{MIME[os.path.splitext(f)[1]]};base64," + base64.b64encode(open(f, "rb").read()).decode()}} for f in refs] if refs else text
        for _ in range(3):
            try:
                q = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps({"model": MODEL, "messages": [{"role": "user", "content": say}], "modalities": ["image", "text"], "image_config": {"aspect_ratio": ar, "image_size": size}}).encode(), headers={"Authorization": "Bearer " + OR_KEY, "Content-Type": "application/json"})
                m = json.load(urllib.request.urlopen(q, timeout=180))["choices"][0]["message"]
                if not m.get("images"): err = "The image model declined: " + (m.get("content") or "no reason given")[:200]; continue
                b = base64.b64decode(m["images"][0]["image_url"]["url"].split(",", 1)[1]); e = kind(b)
                if not e: continue
                i = secrets.token_hex(16)
                with open(f"{UP}/{i}{e}", "wb") as f: f.write(b)
                with LOCK:
                    STORE["pics"][f"{item}-{i}"] = {"project": project, "style": style, "item": item, "asset": i, "book": book, "made": MODEL, "size": size, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **({"used": refs.used} if isinstance(refs, Refs) else {})}
                    STORE["requests"].pop(k, None); write()
                if len(b) > 2 << 20: library.push({"do": "small", "pic": i})
                return
            except Exception as x: print("render", k, type(x).__name__, getattr(x, "code", ""), flush=True); time.sleep(5)
    with LOCK: STORE["requests"][k] = {"project": project, "style": style, "item": item, "status": "failed", "error": err}; write()
def paint(text, ar):
    """One picture from words alone, kept like an upload. -> its id"""
    err = "no picture"
    with SLOTS:
        for _ in range(3):
            try:
                q = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps({"model": MODEL, "messages": [{"role": "user", "content": text}], "modalities": ["image", "text"], "image_config": {"aspect_ratio": ar, "image_size": "1K"}}).encode(), headers={"Authorization": "Bearer " + OR_KEY, "Content-Type": "application/json"})
                m = json.load(urllib.request.urlopen(q, timeout=180))["choices"][0]["message"]
                if not m.get("images"): err = (m.get("content") or err)[:200]; continue
                b = base64.b64decode(m["images"][0]["image_url"]["url"].split(",", 1)[1]); e = kind(b); i = secrets.token_hex(16)
                if not e: continue
                with open(f"{UP}/{i}{e}", "wb") as f: f.write(b)
                return i
            except Exception as x: err = str(x)[:200]; time.sleep(3)
    raise RuntimeError(err)
def draw(x, size): threading.Thread(target=render, args=x, kwargs={"size": getattr(x[7], "size", "") if len(x) > 7 and getattr(x[7], "size", "") else size if x[2].startswith(("sc-", "my-")) else "1K"}, daemon=True).start()
def redraw():
    """Pictures that were being drawn when the page restarted are asked for again."""
    for k, v in list(STORE["requests"].items()):
        a = v.get("ask")
        if v.get("status") != "drawing" or not a: continue
        try:
            if "fix" in a: item, book, *rest = touch(v["project"], v["style"], a["fix"], a["note"])
            else: item, book = v["item"], a["book"]; rest = revise(v["project"], item, v["style"], book, a["note"], a["from"]) if a.get("from") else prompt(v["project"], item, v["style"], book, a["note"])
            draw((k, v["project"], item, v["style"], book, *rest), a["size"])
        except Exception as x:
            print("redraw", k, repr(x)[:160], flush=True)
            with LOCK: v.update(status="failed", error="The page restarted while this was being drawn. Try again."); write()
JOB = re.compile(r"/api/(models|reads|read|queue|build|extra)(/|$)")
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"; timeout = 60
    def send(self, code, body, ctype="text/plain; charset=utf-8", cache="no-store", extra=()):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(b))), ("Cache-Control", cache), ("X-Content-Type-Options", "nosniff"), ("X-Robots-Tag", "noindex"), ("X-Frame-Options", "DENY"), *extra): self.send_header(k, v)
        if code >= 400: self.send_header("Connection", "close"); self.close_connection = True
        self.end_headers(); self.wfile.write(b)
    def js(self, o, code=200, **k): self.send(code, json.dumps(o, ensure_ascii=False), "application/json", **k)
    def ok(self):
        if not PIN: return True
        m = re.search(r"(?:^|;\s*)tapestry=([0-9a-f]{64})", self.headers.get("Cookie", "")); return bool(m) and hmac.compare_digest(m.group(1), TOKEN)
    def pass_on(self):
        """Reading and building happen in the runner; this only carries the question and the answer."""
        b = b"" if self.command == "GET" or not self.headers.get("Content-Length") else self.body(1 << 20)
        if b is None: return
        try: code, t, out = library.ring(self.command, self.path.split("?")[0], b, 8 if self.command == "GET" else 30)
        except OSError: code, t, out = 503, "text/plain; charset=utf-8", library.AWAY
        self.send(code, out, t or "application/json")
    def body(self, cap):
        try: n = int(self.headers.get("Content-Length", ""))
        except ValueError: n = -1
        if n < 0: self.send(411, "Length required"); return None
        if n > cap: self.send(413, "That file is too large."); return None
        return self.rfile.read(n)
    def file(self, root, rel):
        f = os.path.realpath(os.path.join(root, rel)); t = MIME.get(os.path.splitext(f)[1])
        if not f.startswith(os.path.realpath(root) + os.sep) or not t or not os.path.isfile(f): return self.send(404, "Not found")
        st = os.stat(f); tag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'; keep = "no-cache" if t == "application/json" else "private, max-age=3600" if root == UP else "private, max-age=60"   # drawn pictures never change; the site's own can
        if self.headers.get("If-None-Match") == tag: return self.send(304, b"", t, keep, (("ETag", tag),))
        with open(f, "rb") as h: self.send(200, h.read(), t, keep, (("ETag", tag),))
    def do_GET(self):
        path, _, q = self.path.partition("?")
        if self.headers.get("X-Forwarded-Proto") == "http" and re.fullmatch(r"[a-z0-9.-]+\.ash4d\.com", self.headers.get("Host", "")): return self.send(301, "", extra=(("Location", f"https://{self.headers['Host']}{self.path}"),))   # the sign-in cookie only works over https
        if path == "/healthz": return self.send(200, "ok")
        if path == "/icon.svg": return self.send(200, ICON, "image/svg+xml", "public, max-age=86400")
        if path == "/icon.png": return self.file(SITE, "icon.png")
        if path == "/sw.js": return self.send(200, SW, "text/javascript")
        if path.startswith("/api/worker/"):
            if not self.lab(): return self.send(401, "Not allowed")
            if path == "/api/worker/next": return self.js(library.take())
            m = re.fullmatch(r"/api/worker/pic/([0-9a-f]{32})", path)
            if m: f = next((m.group(1) + e for e in (".png", ".jpg", ".webp") if os.path.exists(f"{UP}/{m.group(1)}{e}")), None); return self.file(UP, f) if f else self.send(404, "Not found")
            m = re.fullmatch(r"/api/worker/src/([0-9a-f]{12})/(\d{1,4})", path); f = m and library.bundle(m.group(1), int(m.group(2)))
            if not f: return self.send(404, "Not found")
            self.send_response(200); self.send_header("Content-Type", "application/x-tar"); self.send_header("Content-Length", str(os.path.getsize(f))); self.end_headers()
            with open(f, "rb") as h:
                while c := h.read(1 << 20): self.wfile.write(c)
            os.remove(f); return
        if not self.ok(): return self.send(200, LOGIN, "text/html; charset=utf-8") if path == "/" else self.send(401, "Sign in first")
        if path == "/": return self.send(200, HEAD + SHIM.replace("__RENDER__", "true" if OR_KEY else "false") + open(SITE + "/index.html", encoding="utf-8").read(), "text/html; charset=utf-8")
        if JOB.match(path): return self.pass_on()
        if path == "/api/all":
            with LOCK: S = {k: v for k, v in STORE.items() if k != "projects"}
            with LOCK: return self.js({"rev": STORE["rev"]} if q == f"rev={STORE['rev']}" else S)
        if path == "/data/projects.json": return self.js(library.projects())
        if path == "/data/styles.json": return self.js(data("data/styles.json"))
        m = re.fullmatch(r"/data/([a-z0-9-]{1,60})-reading\.json", path)
        if m: d = library.reading(m.group(1)); return self.js(d) if d else self.send(404, "Not found")
        if path == "/api/folders": code, out = library.folders(urllib.parse.unquote(urllib.parse.parse_qs(q).get("path", [""])[0])); return self.js(out, code) if isinstance(out, dict) else self.send(code, out)
        m = re.fullmatch(r"/api/imports/([a-z0-9-]{1,60})", path)
        if m: return self.js(library.current(m.group(1)))
        m = re.fullmatch(r"/_blob/([0-9a-f]{32})", path)
        if m:
            if q == "s" and os.path.exists(f"{UP}/{m.group(1)}.s.jpg"): return self.file(UP, m.group(1) + ".s.jpg")
            f = next((m.group(1) + e for e in (".png", ".jpg", ".webp") if os.path.exists(f"{UP}/{m.group(1)}{e}")), None)
            return self.file(UP, f) if f else self.send(404, "Not found")
        m = re.fullmatch(r"/data/([a-z0-9-]{1,60}?)(?:-scenes|-places)?\.json", path)
        if m and os.path.exists(extra.file(m.group(1))): return self.js(data(path[1:]))
        m = re.fullmatch(r"/data/([a-z0-9-]{1,70})\.json", path); f = m and builder.path(path[1:])
        if f and f.startswith(builder.OUT) and os.path.exists(f): return self.file(builder.OUT, os.path.relpath(f, builder.OUT))
        m = re.fullmatch(r"/((?:data|img|art|samples)/[A-Za-z0-9_/.-]+)", path)
        return self.file(SITE, m.group(1)) if m else self.send(404, "Not found")
    def do_POST(self):
        if self.path == "/login":
            ip = self.headers.get("CF-Connecting-IP") or self.client_address[0]; now = time.time()
            with LOCK:
                for k in [k for k, v in FAILS.items() if v[-1] < now - 900]: del FAILS[k]
                if len([x for x in FAILS.get(ip, []) if x > now - 900]) >= 8 or sum(map(len, FAILS.values())) >= 60: return self.send(429, "Too many tries")
            b = self.body(1000)
            if b is None: return
            try: pin = str(json.loads(b)["pin"]).strip()
            except Exception: pin = ""
            if hmac.compare_digest(pin.encode(), PIN.encode()): return self.js({"ok": 1}, extra=(("Set-Cookie", f"tapestry={TOKEN}; Path=/; Max-Age=31536000; HttpOnly; Secure; SameSite=Lax"),))
            with LOCK: FAILS.setdefault(ip, []).append(now)
            return self.send(403, "Wrong PIN")
        if self.path == "/api/worker":
            if not self.lab(): return self.send(401, "Not allowed")
            b = self.body(64 << 20)
            if b is not None:
                r = json.loads(b)
                if r.get("do") == "small" and re.fullmatch(r"[0-9a-f]{32}", str(r.get("id"))): t = base64.b64decode(r["jpg"]); open(f"{UP}/{r['id']}.s.jpg", "wb").write(t) if t[:2] == b"\xff\xd8" else None
                else: library.answer(r)
                self.js({"ok": 1})
            return
        if not self.ok(): return self.send(401, "Sign in first")
        if JOB.match(self.path): return self.pass_on()
        m = re.fullmatch(r"/api/library/([a-z0-9-]{1,60})/order", self.path)
        if m:
            b = self.body(20000)
            if b is None: return
            try: code, out = library.order(m.group(1), [int(x) for x in json.loads(b)["order"]])
            except (ValueError, KeyError, TypeError): code, out = 400, "That order didn't make sense."
            return self.js(out, code) if isinstance(out, dict) else self.send(code, out)
        m = re.fullmatch(r"/api/library/([a-z0-9-]{1,60})/(\d{1,3})/(split|name|guess)", self.path)
        if m:
            b = self.body(200000)
            if b is None: return
            try: r = json.loads(b); code, out = library.guess(m.group(1), int(m.group(2))) if m.group(3) == "guess" else library.split(m.group(1), int(m.group(2)), r["parts"]) if m.group(3) == "split" else library.rename(m.group(1), int(m.group(2)), r["title"])
            except (ValueError, KeyError, TypeError): code, out = 400, "That didn't make sense. Reload and try again."
            return self.js(out, code) if isinstance(out, dict) else self.send(code, out)
        if self.path == "/api/import":
            b = self.body(8 << 20)
            if b is None: return
            try: code, out = library.create(json.loads(b))
            except (ValueError, KeyError, TypeError): code, out = 400, "Those files couldn't be added."
            return self.js(out, code) if isinstance(out, dict) else self.send(code, out)
        m = re.fullmatch(r"/api/import/([0-9a-f]{12})/go", self.path)
        if m:
            if self.body(1000) is None: return
            code, out = library.go(m.group(1)); return self.js(out, code) if isinstance(out, dict) else self.send(code, out)
        m = re.fullmatch(r"/api/styles(?:/([a-z0-9-]{1,60}))?", self.path)
        if m:
            b = self.body(65536)
            if b is None: return
            try: r = json.loads(b); assert isinstance(r, dict)
            except Exception: return self.send(400, "Bad data")
            code, out = styles.change(m.group(1), r) if m.group(1) else styles.add(r); return self.js(out, code) if isinstance(out, dict) else self.send(code, out)
        if self.path == "/api/render":
            b = self.body(65536)
            if b is None: return
            if not OR_KEY: return self.send(503, "Drawing isn't set up here.")
            try:
                r = json.loads(b); project, style, note = (str(r.get(x) or "") for x in ("project", "style", "note"))
                size = r.get("size") if r.get("size") in ("1K", "2K", "4K") else "1K"; want = [(str(x["item"]), str(x.get("book") or ""), str(x.get("from") or "")[:200]) for x in (r["items"] if "items" in r else [r] if "item" in r else [])][:300]; fix = list(r.get("fix") or [])[:300]
                assert (want or fix) and re.fullmatch(r"[a-z0-9-]{1,60}", project)
            except Exception: return self.send(400, "That one can't be drawn yet.")
            jobs = []; asks = {}; now = time.time()
            for item, book, src in want:
                try: jobs.append((f"{project}~{style}~{item}", project, item, style, book, *(revise(project, item, style, book, note[:1500], src) if src else prompt(project, item, style, book, note[:1500])))); asks[jobs[-1][0]] = {"book": book, "note": note[:1500], "size": size, **({"from": src} if src else {})}
                except Exception: pass
            for f in fix:
                try: item, book, *rest = touch(project, style, f, note[:1500])
                except Exception as x: print("touch", project, repr(x)[:120], flush=True); continue
                jobs.append((f"{project}~{style}~{item}", project, item, style, book, *rest)); asks[jobs[-1][0]] = {"fix": f, "note": note[:1500], "size": size}
            if not jobs: return self.send(400, "The books don't describe that one, so there's nothing to draw from.")
            with LOCK:
                MADE[:] = [t for t in MADE if t > now - 86400]
                jobs = [x for x in jobs if STORE["requests"].get(x[0], {}).get("status") != "drawing"]
                if not jobs: return self.send(409, "Already being drawn.")
                if DAILY and len(MADE) + len(jobs) > DAILY: return self.send(429, f"That would pass the limit of {DAILY} pictures a day set for this page.")
                for x in jobs: MADE.append(now); STORE["requests"][x[0]] = {"project": project, "style": style, "item": x[2], "status": "drawing", "at": now, "ask": asks[x[0]]}
                write()
            for x in jobs: draw(x, size)
            return self.js({"ok": len(jobs)}, 202)
        if self.path != "/api/upload": return self.send(404, "Not found")
        b = self.body(32 << 20)
        if b is None: return
        e = kind(b)
        if not e: return self.send(415, "Use a PNG, JPEG or WebP picture.")
        i = secrets.token_hex(16)
        with open(f"{UP}/{i}{e}", "wb") as f: f.write(b)
        self.js({"id": i, "url": "/_blob/" + i, "sizeBytes": len(b), "contentType": MIME[e]})
    def change(self, put):
        if not self.ok(): return self.send(401, "Sign in first")
        m = re.fullmatch(r"/api/(%s)/([A-Za-z0-9_~.:@+-]{1,200})" % "|".join(COLL), self.path.replace("%7E", "~"))
        if not m: return self.send(404, "Not found")
        d = None
        if put:
            b = self.body(65536)
            if b is None: return
            try: d = json.loads(b); assert isinstance(d, dict)
            except Exception: return self.send(400, "Bad data")
        with LOCK:
            if put: STORE[m.group(1)][m.group(2)] = d
            else: STORE[m.group(1)].pop(m.group(2), None)
            write()
        self.js({"ok": 1})
    def lab(self): return hmac.compare_digest(self.headers.get("X-Worker", "").encode(), library.WORKER.encode())
    def do_PUT(self):
        m = re.fullmatch(r"/api/import/([0-9a-f]{12})/(\d{1,5})\?at=(\d{1,11})", self.path)
        if not m: return self.change(True)
        if not self.ok(): return self.send(401, "Sign in first")
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= 24 << 20: return self.send(413, "That piece is too large.")
        code, out = library.part(m.group(1), int(m.group(2)), int(m.group(3)), self.rfile, n); return self.js(out, code) if isinstance(out, dict) else self.send(code, out)
    def do_DELETE(self):
        if JOB.match(self.path): return self.send(401, "Sign in first") if not self.ok() else self.pass_on()
        m = re.fullmatch(r"/api/styles/([a-z0-9-]{1,60})", self.path)
        if m:
            if not self.ok(): return self.send(401, "Sign in first")
            code, out = styles.remove(m.group(1)); return self.js(out, code) if isinstance(out, dict) else self.send(code, out)
        m = re.fullmatch(r"/api/library/([a-z0-9-]{1,60})(?:/(\d{1,3}))?", self.path)
        if not m: return self.change(False)
        if not self.ok(): return self.send(401, "Sign in first")
        code, out = library.remove(m.group(1), m.group(2)); return self.js(out, code) if isinstance(out, dict) else self.send(code, out)
    def log_message(self, f, *a):
        if not getattr(self, "path", None): return   # the connection closed before it asked for anything
        print(self.command, self.path.split("?")[0], a[1] if len(a) > 1 else "", flush=True) if self.path != "/healthz" and not self.path.startswith(("/api/all", "/api/read/", "/api/queue/", "/api/build/", "/api/worker", "/api/imports/")) else None
def leave(*_):
    """Told to stop: every record is already on disk, so finish what is being written and go."""
    def bye(): time.sleep(1); LOCK.acquire(timeout=5); os._exit(0)
    threading.Thread(target=bye, daemon=True).start()
if __name__ == "__main__": signal.signal(signal.SIGTERM, leave); redraw(); styles.begin(paint, shot); ThreadingHTTPServer(("", int(os.environ.get("PORT", "8080"))), H).serve_forever()
