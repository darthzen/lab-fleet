"""Tapestry approvals: one page for every project, with its choices kept on a volume.
Standard library only. The page, book data and pictures live in /data/site and are
copied in out of band (this repo is public; the books are not). See templates/approvals.yaml."""
import base64, hashlib, hmac, json, os, re, secrets, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
D = os.environ.get("DATA_DIR", "/data"); SITE = os.path.realpath(D + "/site"); UP = D + "/uploads"; DB = D + "/db.json"
PIN = os.environ.get("APPROVALS_PIN", "").strip()  # unset: no sign-in
KEY = os.environ["APPROVALS_KEY"].encode()
if len(KEY) < 32: raise SystemExit("APPROVALS_KEY (32+ chars) is required")
OR_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip(); MODEL = os.environ.get("RENDER_MODEL", "google/gemini-nano-banana-3"); DAILY = int(os.environ.get("RENDER_DAILY_MAX", "150"))
TOKEN = hmac.new(KEY, b"session:" + PIN.encode(), hashlib.sha256).hexdigest()
COLL = ("state", "decisions", "pics", "requests"); LOCK = threading.Lock(); FAILS = {}
MIME = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".json": "application/json"}
os.makedirs(UP, exist_ok=True)
try: STORE = json.load(open(DB))
except FileNotFoundError: STORE = {"rev": 1, **{c: {} for c in COLL}}
for v in STORE["requests"].values():
    if v.get("status") == "drawing": v.update(status="failed", error="The page restarted while this was being drawn. Try again.")
HEAD = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="robots" content="noindex"><style>body{margin:0}img{max-width:100%}[hidden]{display:none!important}</style></head><body>'
# Gives the page the same small storage interface it uses on claude.ai, backed by this server.
SHIM = """<script>window.TAPESTRY_HOSTED=true;{
const C=['state','decisions','pics','requests'],L={};let last=null,rev=0,t;
const j=async(m,u,b)=>{const r=await fetch(u,{method:m,headers:{'content-type':'application/json'},body:b&&JSON.stringify(b)});if(r.status===401)location.reload();if(!r.ok)throw{code:'unavailable',message:await r.text()};return r.json()};
const emit=()=>C.forEach(c=>L[c]?.({docs:Object.entries(last[c]).map(([id,d])=>({id,data:()=>d})),metadata:{fromCache:false}}));
const pull=async()=>{clearTimeout(t);try{const r=await j('GET','/api/all?rev='+rev);if(r.state){last=r;rev=r.rev;emit()}}catch{}t=setTimeout(pull,document.hidden?30000:5000)};
const id=p=>'/api/'+p.split('/').map(encodeURIComponent).join('/');
const db={collection:c=>({onSnapshot:f=>{L[c]=f;if(last)emit();else if(Object.keys(L).length===C.length)pull()}}),doc:p=>({set:async d=>{await j('PUT',id(p),d);await pull()},delete:async()=>{await j('DELETE',id(p));await pull()}})};
const assets={upload:async b=>{const r=await fetch('/api/upload',{method:'POST',headers:{'content-type':'application/octet-stream'},body:b});if(!r.ok)throw{code:r.status===413?'too_large':r.status===415?'unsupported_type':'upstream_error',message:await r.text()};return r.json()}};
document.addEventListener('visibilitychange',()=>document.hidden||!last||pull());
window.TAPESTRY_RENDER=__RENDER__&&(async b=>{const r=await fetch('/api/render',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(b)});if(!r.ok)throw new Error(await r.text());await pull()});
window.claude={use:async n=>n==='db'?db:n==='assets'?assets:null};
navigator.serviceWorker?.getRegistrations().then(r=>r.forEach(x=>x.unregister())).catch(()=>{});
}</script>"""
LOGIN = HEAD + """<title>Tapestry Approvals</title><style>body{min-height:100vh;display:grid;place-items:center;background:#3a1149;color:#fff;font:18px/1.5 system-ui,sans-serif}form{display:grid;gap:16px;width:min(340px,88vw)}h1{margin:0;font-size:32px;line-height:1.1}input,button{font:inherit;min-height:60px;border:0;border-radius:10px;padding:8px 16px;width:100%;box-sizing:border-box}input{font-size:30px;letter-spacing:.3em;text-align:center}button{background:#ffc53d;color:#24102e;font-weight:700}p{margin:0;min-height:1.5em}</style>
<form><h1>Tapestry Approvals</h1><label for="p">Enter your PIN</label><input id="p" type="password" inputmode="numeric" autocomplete="current-password" autofocus><button>Open</button><p role="status"></p></form>
<script>navigator.serviceWorker?.getRegistrations().then(r=>r.forEach(x=>x.unregister())).catch(()=>{});document.querySelector('form').onsubmit=async e=>{e.preventDefault();const r=await fetch('/login',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({pin:p.value})}).catch(()=>null);if(r?.ok)location.reload();else{document.querySelector('[role=status]').textContent=r?.status===429?'Too many tries. Wait 15 minutes.':r?"That PIN isn't right.":"Couldn't connect. Try again.";p.value='';p.focus()}}</script>"""
SW = "self.addEventListener('install',()=>self.skipWaiting());self.addEventListener('activate',e=>e.waitUntil(caches.keys().then(k=>Promise.all(k.map(x=>caches.delete(x)))).then(()=>self.registration.unregister())));"
def kind(b):
    if b[:8] == b"\x89PNG\r\n\x1a\n": return ".png"
    if b[:3] == b"\xff\xd8\xff": return ".jpg"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP": return ".webp"
def write():
    STORE["rev"] += 1; tmp = DB + ".tmp"
    with open(tmp, "w") as f: json.dump(STORE, f); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, DB)
def prompt(project, item, style, book, note):
    """The picture is asked for from the book's own description, never by name."""
    if item == "_style":
        scene = next(p for p in json.load(open(f"{SITE}/data/projects.json", encoding="utf-8")) if p["id"] == project)["scene"]
        return f"Create one finished book illustration.\n\nART STYLE, MOST IMPORTANT: {json.load(open(f'{SITE}/prompts/styles.json', encoding='utf-8'))[style]}\n\nSCENE: {scene}\n\nIf the style limits colour or detail, the style wins. No text, lettering, signature or seal.", "3:2"
    it = next(x for x in json.load(open(f"{SITE}/data/{project}.json", encoding="utf-8")) if x["id"] == item)
    st = json.load(open(f"{SITE}/prompts/styles.json", encoding="utf-8"))[style]; own = json.load(open(f"{SITE}/prompts/locked.json", encoding="utf-8")).get(project, {}).get(style)
    if it["type"] == "character":
        b = it["books"].get(book) or next(iter(it["books"].values())); seen = b["looks"] + [c for c in b["changes"]]
        look = "\n".join("- " + l["text"] for l in b["looks"][:30]) or "\n".join("- " + l["text"] for l in seen[:10])
        if not look: raise ValueError("no description")
        what = "CHARACTER, described only by these facts from the book:\n" + look + "\n\nOne full-length figure, three-quarter front view, standing naturally, on a quiet plain ground in the same art style. Follow every fact. Where two outfits or states conflict, use the first listed. Keep anything not described plain."
        if it.get("age") != "adult": what += " This may be a young person: draw them at the age described, in ordinary, fully covering clothes as described, with a neutral natural pose and no glamour styling."
        ar = "3:4"
    elif it["type"] == "location": what = "PLACE: " + it["look"] + "\n\nShow only the place itself: no people, no creatures. Keep anything not described plain."; ar = "3:2"
    else: what = "OBJECT: " + it["look"] + "\n\nShow this one object alone, whole and clear, on a quiet plain ground in the same art style. No people."; ar = "1:1"
    return f"Create one finished book illustration.\n\nART STYLE: {own or st}\n\n{what}" + (f"\n\nCHANGES ASKED FOR: {note}" if note else "") + "\n\nNo text, lettering, signature or seal.", ar
SLOTS = threading.Semaphore(6); MADE = []
def render(k, project, item, style, book, text, ar):
    err = "The image model didn't return a picture. Try again."
    with SLOTS:
        for _ in range(3):
            try:
                q = urllib.request.Request("https://openrouter.ai/api/v1/chat/completions", data=json.dumps({"model": MODEL, "messages": [{"role": "user", "content": text}], "modalities": ["image", "text"], "image_config": {"aspect_ratio": ar}}).encode(), headers={"Authorization": "Bearer " + OR_KEY, "Content-Type": "application/json"})
                m = json.load(urllib.request.urlopen(q, timeout=180))["choices"][0]["message"]
                if not m.get("images"): err = "The image model declined: " + (m.get("content") or "no reason given")[:200]; continue
                b = base64.b64decode(m["images"][0]["image_url"]["url"].split(",", 1)[1]); e = kind(b)
                if not e: continue
                i = secrets.token_hex(16)
                with open(f"{UP}/{i}{e}", "wb") as f: f.write(b)
                with LOCK:
                    STORE["pics"][f"{item}-{i}"] = {"project": project, "style": style, "item": item, "asset": i, "book": book, "made": MODEL, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                    STORE["requests"].pop(k, None); write()
                return
            except Exception as x: print("render", k, type(x).__name__, getattr(x, "code", ""), flush=True); time.sleep(5)
    with LOCK: STORE["requests"][k] = {"project": project, "style": style, "item": item, "status": "failed", "error": err}; write()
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
    def body(self, cap):
        try: n = int(self.headers.get("Content-Length", ""))
        except ValueError: n = -1
        if n < 0: self.send(411, "Length required"); return None
        if n > cap: self.send(413, "That file is too large."); return None
        return self.rfile.read(n)
    def file(self, root, rel):
        f = os.path.realpath(os.path.join(root, rel)); t = MIME.get(os.path.splitext(f)[1])
        if not f.startswith(os.path.realpath(root) + os.sep) or not t or not os.path.isfile(f): return self.send(404, "Not found")
        with open(f, "rb") as h: self.send(200, h.read(), t, "no-cache" if t == "application/json" else "private, max-age=3600")
    def do_GET(self):
        path, _, q = self.path.partition("?")
        if path == "/healthz": return self.send(200, "ok")
        if path == "/sw.js": return self.send(200, SW, "text/javascript")
        if not self.ok(): return self.send(200, LOGIN, "text/html; charset=utf-8") if path == "/" else self.send(401, "Sign in first")
        if path == "/": return self.send(200, HEAD + SHIM.replace("__RENDER__", "true" if OR_KEY else "false") + open(SITE + "/index.html", encoding="utf-8").read(), "text/html; charset=utf-8")
        if path == "/api/all":
            with LOCK: return self.js({"rev": STORE["rev"]} if q == f"rev={STORE['rev']}" else STORE)
        m = re.fullmatch(r"/_blob/([0-9a-f]{32})", path)
        if m:
            f = next((m.group(1) + e for e in (".png", ".jpg", ".webp") if os.path.exists(f"{UP}/{m.group(1)}{e}")), None)
            return self.file(UP, f) if f else self.send(404, "Not found")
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
        if not self.ok(): return self.send(401, "Sign in first")
        if self.path == "/api/render":
            b = self.body(65536)
            if b is None: return
            if not OR_KEY: return self.send(503, "Drawing isn't set up here.")
            try:
                r = json.loads(b); project, style, note = (str(r.get(x) or "") for x in ("project", "style", "note"))
                want = [(str(x["item"]), str(x.get("book") or "")) for x in (r["items"] if "items" in r else [r])][:300]
                assert want and re.fullmatch(r"[a-z0-9-]{1,60}", project)
            except Exception: return self.send(400, "That one can't be drawn yet.")
            jobs = []; now = time.time()
            for item, book in want:
                try: jobs.append((f"{project}~{style}~{item}", project, item, style, book, *prompt(project, item, style, book, note[:1500])))
                except Exception: pass
            if not jobs: return self.send(400, "The books don't describe that one, so there's nothing to draw from.")
            with LOCK:
                MADE[:] = [t for t in MADE if t > now - 86400]
                jobs = [x for x in jobs if STORE["requests"].get(x[0], {}).get("status") != "drawing"]
                if not jobs: return self.send(409, "Already being drawn.")
                if DAILY and len(MADE) + len(jobs) > DAILY: return self.send(429, f"That would pass the limit of {DAILY} pictures a day set for this page.")
                for x in jobs: MADE.append(now); STORE["requests"][x[0]] = {"project": project, "style": style, "item": x[2], "status": "drawing", "at": now}
                write()
            for x in jobs: threading.Thread(target=render, args=x, daemon=True).start()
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
    def do_PUT(self): self.change(True)
    def do_DELETE(self): self.change(False)
    def log_message(self, f, *a): print(self.command, self.path.split("?")[0], a[1] if len(a) > 1 else "", flush=True) if self.path != "/healthz" and not self.path.startswith("/api/all") else None
if __name__ == "__main__": ThreadingHTTPServer(("", int(os.environ.get("PORT", "8080"))), H).serve_forever()
