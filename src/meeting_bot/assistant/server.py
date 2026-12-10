"""The dashboard: a local page over one run, and the few requests that resume its graphs."""
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import config

PAGE = Path(__file__).with_name("dashboard.html")
DECISIONS = ("valider", "ecarter")
REQUESTS = ("preparer", "reprendre", "editer", "creer")
SLOW = ("preparer", "reprendre")  # pi writes for tens of seconds: answer at once, the page polls


class Dashboard:
    def __init__(self, run, title, mode, port=None):
        self.run, self.title, self.mode = run, title, mode
        self.token = secrets.token_urlsafe(24)
        self.errors = {}
        handler = type("Handler", (Handler,), {"dashboard": self})
        self.server = ThreadingHTTPServer(("127.0.0.1", config.DASHBOARD_PORT if port is None else port), handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self.url

    def state(self, turns_from=0):
        snapshot = self.run.snapshot()
        snapshot["turns"] = snapshot["turns"][turns_from:]  # the page asks only for what it has not shown yet
        for entry in snapshot["entries"]:
            entry["error"] = self.errors.get(entry["entry"]["id"])
        return {**snapshot, "title": self.title, "mode": self.mode, "repo": config.GH_REPO, "effects": self.run.deps.effects}

    def act(self, entry_id, body):
        """Resume the entry's graph with what was clicked. Raises ValueError when it is not waiting for that."""
        action = body.get("action")
        waiting = self.run.entry(entry_id).get("waiting")
        expected = DECISIONS if waiting == "decision" else REQUESTS if waiting == "demande" else ()
        if action not in expected:
            raise ValueError(f"Entry {entry_id} does not accept {action} now.")
        payload = {key: body[key] for key in ("action", "text", "instruction", "draft", "repo") if body.get(key)}
        self.errors.pop(entry_id, None)
        if action not in SLOW:
            return self.run.resume(entry_id, payload)

        def work():
            try:
                self.run.resume(entry_id, payload)
            except Exception as error:  # shown on the entry's card: the page has no other way to learn it
                self.errors[entry_id] = str(error)

        threading.Thread(target=work, daemon=True).start()
        return {"started": True}


class Handler(BaseHTTPRequestHandler):
    dashboard: Dashboard

    def log_message(self, *args):
        pass

    def reply(self, status, body, content_type="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        """Only this machine's own page: the Host check stops DNS rebinding, the token stops other sites' requests."""
        port = self.server.server_address[1]
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        return self.path == "/" or secrets.compare_digest(self.headers.get("X-Meeting-Token", ""), self.dashboard.token)

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, {"error": "forbidden"})
        if self.path == "/":
            page = PAGE.read_text().replace("__TOKEN__", self.dashboard.token)
            return self.reply(200, page.encode(), "text/html")
        url = urlparse(self.path)
        if url.path != "/api/state":
            return self.reply(404, {"error": "not found"})
        try:
            self.reply(200, self.dashboard.state(int(parse_qs(url.query).get("from", ["0"])[0])))
        except Exception as error:  # the page shows it instead of silently losing its connection
            self.reply(500, {"error": str(error)})

    def do_POST(self):
        if not self.allowed():
            return self.reply(403, {"error": "forbidden"})
        parts = self.path.strip("/").split("/")
        if len(parts) != 3 or parts[:2] != ["api", "entries"]:
            return self.reply(404, {"error": "not found"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            self.reply(200, self.dashboard.act(parts[2], body))
        except (ValueError, KeyError) as error:
            self.reply(409, {"error": str(error)})
        except Exception as error:
            self.reply(500, {"error": str(error)})
