"""The dashboard: a local page over one run, and the few requests that resume its graphs."""
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import config

PAGE = Path(__file__).with_name("dashboard.html")
DECISIONS = ("valider", "ecarter")
REQUESTS = ("preparer", "reprendre", "editer", "creer")
SLOW = ("preparer", "reprendre")  # pi writes for tens of seconds: answer at once, the page polls
PAYLOAD = ("action", "text", "instruction", "draft", "repo", "security", "force")
CAPTURE_NAME = re.compile(r"[\w-]+\.png")


def glossary_line(before, after):
    """A glossary line out of a correction typed in the transcript: the right words, then what was heard."""
    old, new = before.split(), after.split()
    start = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
    end = next((i for i, (a, b) in enumerate(zip(reversed(old), reversed(new))) if a != b), 0)
    heard, meant = " ".join(old[start : len(old) - end]), " ".join(new[start : len(new) - end])
    strip = " .,;:!?"
    return f"- {meant.strip(strip)} — « {heard.strip(strip)} »" if heard.strip(strip) and meant.strip(strip) else None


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
        snapshot["turn_count"] = len(snapshot["turns"])
        snapshot["turns"] = snapshot["turns"][turns_from:]  # the page asks only for what it has not shown yet
        del snapshot["steps"]
        for entry in snapshot["entries"]:
            entry["error"] = self.errors.get(entry["entry"]["id"]) or entry.get("error")
        since = snapshot["info"].get("working_since")
        behind = time.time() - since if since else 0.0
        return {**snapshot, "behind": behind, "title": self.title, "mode": self.mode, "repo": config.GH_REPO,
                "effects": self.run.deps.effects, "wake_word": config.WAKE_WORD}  # fmt: skip

    def act(self, entry_id, body):
        """Resume the entry's graph with what was clicked. Raises ValueError when it is not waiting for that."""
        action = body.get("action")
        waiting = self.run.entry(entry_id).get("waiting")
        expected = DECISIONS if waiting == "decision" else REQUESTS if waiting == "demande" else ()
        if action not in expected:
            raise ValueError(f"Entry {entry_id} does not accept {action} now.")
        payload = {key: body[key] for key in PAYLOAD if body.get(key) is not None and body.get(key) != ""}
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

    def edit(self, body):
        params = {key: value for key, value in body.items() if key not in ("kind", "entry")}
        result = self.run.edit(body["kind"], body.get("entry"), **params)
        if body["kind"] == "corriger_tour":
            return {"suggestion": glossary_line(result["before"], result["after"])}
        return {"done": True}

    def post(self, path, body):
        if path == ["api", "edit"]:
            return self.edit(body)
        if path == ["api", "glossary"]:
            line = body["line"].strip().splitlines()[0]
            with config.GLOSSARY.open("a") as output:
                output.write(f"{line}\n")
            return {"done": True}
        if path == ["api", "replay"]:
            self.run.info.update({key: body[key] for key in ("speed", "paused") if key in body})
            return {"done": True}
        if path == ["api", "order"]:  # an order typed instead of spoken: same path as the voice
            return self.run.command(body["text"], self.run.info.get("position", 0.0))
        if len(path) == 3 and path[:2] == ["api", "entries"]:
            return self.act(path[2], body)
        raise LookupError(path)


class Handler(BaseHTTPRequestHandler):
    dashboard: Dashboard

    def log_message(self, *args):
        pass

    def reply(self, status, body, content_type="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        # the page loads nothing from elsewhere and may not be framed by another site
        self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self, url):
        """Only this machine's own page: the Host check stops DNS rebinding, the token stops other sites' requests."""
        port = self.server.server_address[1]
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        token = self.headers.get("X-Meeting-Token") or parse_qs(url.query).get("token", [""])[0]
        return url.path == "/" or secrets.compare_digest(token, self.dashboard.token)

    def do_GET(self):
        url = urlparse(self.path)
        if not self.allowed(url):
            return self.reply(403, {"error": "forbidden"})
        if url.path == "/":
            page = PAGE.read_text().replace("__TOKEN__", self.dashboard.token)
            return self.reply(200, page.encode(), "text/html; charset=utf-8")
        name = url.path.removeprefix("/files/captures/")
        if name != url.path and CAPTURE_NAME.fullmatch(name):
            path = getattr(self.dashboard.run, "captures_dir", self.dashboard.run.directory / "captures") / name
            return self.reply(200, path.read_bytes(), "image/png") if path.is_file() else self.reply(404, {"error": "not found"})
        if url.path != "/api/state":
            return self.reply(404, {"error": "not found"})
        try:
            self.reply(200, self.dashboard.state(int(parse_qs(url.query).get("from", ["0"])[0])))
        except Exception as error:  # the page shows it instead of silently losing its connection
            self.reply(500, {"error": str(error)})

    def do_POST(self):
        url = urlparse(self.path)
        if not self.allowed(url):
            return self.reply(403, {"error": "forbidden"})
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            self.reply(200, self.dashboard.post(url.path.strip("/").split("/"), body))
        except LookupError as error:
            self.reply(404 if not isinstance(error, (KeyError, IndexError)) else 409, {"error": str(error)})
        except (ValueError, StopIteration) as error:
            self.reply(409, {"error": str(error)})
        except Exception as error:
            self.reply(500, {"error": str(error)})
