"""The long jobs: reading chapters, building the tabs, and searching the books for things added by hand.
Runs apart from the page's server (server.py), so either can be updated without the other stopping. The two share
the volume: this one only reads db.json. When it is told to stop, it finishes the chapters being read first; builds
keep every answer on disk, so the next one carries on from there. Only server.py talks to it."""
import hashlib, hmac, json, os, re, signal, threading, time
import builder, extra, library, reader
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
DB = library.D + "/db.json"; TOKEN = hmac.new(os.environ["APPROVALS_KEY"].encode(), b"runner", hashlib.sha256).hexdigest()
class Store:
    """The page server's records as they are on disk now. Never written from here."""
    def __init__(self): self.at = None; self.d = {}
    def __getitem__(self, k):
        try:
            t = os.stat(DB).st_mtime_ns
            if t != self.at: self.d = json.load(open(DB, encoding="utf-8")); self.at = t
        except FileNotFoundError: pass
        return self.d.get(k, {})
library.STORE = Store(); library.LOCK = threading.Lock()
def renumber(r):
    B = r["books"]; C = r.get("chapters") or {}; reader.renumber(r["project"], lambda b, c: C[b].get(c, b) if b in C else B.get(b, b))
def forget(r): builder.forget(r["project"]); reader.forget(r["project"])
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"; timeout = 60
    def send(self, code, out):
        b = (json.dumps(out, ensure_ascii=False) if not isinstance(out, str) else out).encode(); self.send_response(code); self.send_header("Content-Type", "text/plain; charset=utf-8" if isinstance(out, str) else "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def go(self):
        if self.path == "/healthz": return self.send(200, "ok")
        n = int(self.headers.get("Content-Length") or 0); b = self.rfile.read(n) if n else b"{}"
        if not hmac.compare_digest(self.headers.get("X-Runner", "").encode(), TOKEN.encode()): return self.send(401, "Not allowed")
        for m, rx, fn in ROUTES:
            x = m == self.command and re.fullmatch(rx, self.path)
            if x:
                try: code, out = fn(json.loads(b or b"{}"), *x.groups())
                except (ValueError, KeyError, TypeError): code, out = 400, "That didn't make sense. Reload and try again."
                except Exception as e: print("runner", self.path, repr(e)[:200], flush=True); code, out = 502, "That didn't load. Try again."
                return self.send(code, out)
        self.send(404, "Not found")
    do_GET = do_POST = do_DELETE = go
    def log_message(self, *a): pass
def one(i): j = reader.get(i); return (200, j) if j else (404, "Not found")
P = "([a-z0-9-]{1,60})"
def queued(r):
    try: return reader.add(r)
    except (ValueError, KeyError, TypeError): return 400, "Pick at least one chapter and one model."
def models():
    try: return 200, reader.models()
    except Exception: return 502, "OpenRouter's model list didn't load."
ROUTES = [("GET", "/api/models", lambda r: models()), ("GET", f"/api/reads/{P}", lambda r, p: (200, reader.recent(p))), ("GET", f"/api/queue/{P}", lambda r, p: (200, reader.queue(p))), ("GET", "/api/read/([0-9a-f]{12})", lambda r, i: one(i)), ("GET", f"/api/build/{P}", lambda r, p: (200, builder.status(p))),
    ("POST", "/api/queue", queued), ("POST", f"/api/queue/{P}/stop", lambda r, p: reader.stop(p)), ("POST", f"/api/queue/{P}/go", lambda r, p: reader.resume(p)), ("POST", f"/api/build/{P}", lambda r, p: builder.start(p)), ("POST", f"/api/build/{P}/stop", lambda r, p: builder.stop(p)),
    ("POST", "/api/extra", lambda r: extra.add(r)), ("POST", f"/api/extra/{P}/([a-z0-9-]{{1,120}})", lambda r, p, i: extra.again(p, i)), ("DELETE", f"/api/extra/{P}/([a-z0-9-]{{1,120}})", lambda r, p, i: extra.remove(p, i)),
    ("POST", "/in/busy", lambda r: (200, {"busy": reader.active(r["project"]) or builder.active(r["project"])})), ("POST", "/in/renumber", lambda r: (renumber(r), (200, {"ok": 1}))[1]), ("POST", "/in/forget", lambda r: (forget(r), (200, {"ok": 1}))[1])]
def leave(*_):
    """Told to stop: no new chapters, let the ones under way finish, then go."""
    if reader.CLOSING.is_set(): return
    reader.CLOSING.set()
    def wait():
        t = time.time(); print("stopping after", reader.under_way(), "chapters", flush=True)
        while reader.under_way() and time.time() - t < 1500: time.sleep(1)
        print("stopped", flush=True); os._exit(0)
    threading.Thread(target=wait, daemon=True).start()
if __name__ == "__main__":
    signal.signal(signal.SIGTERM, leave); reader.begin(); builder.begin(); extra.begin(); print("runner up", flush=True)
    ThreadingHTTPServer(("", int(os.environ.get("PORT", "8081"))), H).serve_forever()
