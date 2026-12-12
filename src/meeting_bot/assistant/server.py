"""The dashboard: a local page over one run, the few requests that resume its graphs, its sound and its events."""
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import audio, config, speakers
from . import drafts
from .log import Blocked

PAGE = Path(__file__).with_name("dashboard.html")
SLOW = ("preparer", "reprendre")  # pi writes for tens of seconds: answer at once, the page polls
PAYLOAD = ("text", "instruction", "draft", "repo", "security", "force")
CAPTURE_NAME = re.compile(r"[\w-]+\.png")
HEAVY = ("input", "output", "chunk")  # left out of the event list, shown when one event is opened


def glossary_line(before, after):
    """A glossary line out of a correction typed in the transcript: the right words, then what was heard."""
    old, new = before.split(), after.split()
    start = next((i for i, (a, b) in enumerate(zip(old, new)) if a != b), min(len(old), len(new)))
    end = next((i for i, (a, b) in enumerate(zip(reversed(old), reversed(new))) if a != b), 0)
    heard, meant = " ".join(old[start : len(old) - end]), " ".join(new[start : len(new) - end])
    strip = " .,;:!?"
    return f"- {meant.strip(strip)} — « {heard.strip(strip)} »" if heard.strip(strip) and meant.strip(strip) else None


class Dashboard:
    """mode: « direct » (the meeting is on), « rejeu » (a reprocessing being explored), « film » (the original log, read only)."""

    def __init__(self, run, title, mode, port=None, meeting_dir=None):
        self.run, self.title, self.mode, self.meeting_dir = run, title, mode, meeting_dir
        self.token = secrets.token_urlsafe(24)
        self.errors, self.cursor_lock = {}, threading.Lock()
        handler = type("Handler", (Handler,), {"dashboard": self})
        self.server = ThreadingHTTPServer(("127.0.0.1", config.DASHBOARD_PORT if port is None else port), handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self.url

    def sound(self):
        return audio.listening_file(self.meeting_dir) if self.meeting_dir else None

    def state(self, turns_from=0):
        snapshot = self.run.snapshot()
        info = snapshot["info"]
        snapshot["turn_count"] = len(snapshot["turns"])
        last = snapshot["turns"][-1]["end"] if snapshot["turns"] else 0.0
        snapshot["turns"] = snapshot["turns"][turns_from:]  # the page asks only for what it has not shown yet
        snapshot["steps"] = [
            {**{key: step[key] for key in ("first_start", "last_end", "ready", "seconds", "call", "topic")},
             "applied": sum(o["applied"] for o in step["outcomes"]), "refused": sum(not o["applied"] for o in step["outcomes"]),
             "outcomes": [{key: o[key] for key in ("op", "entry", "applied", "reason")} for o in step["outcomes"]]}
            for step in snapshot["steps"]
        ]  # fmt: skip
        for entry in snapshot["entries"]:
            entry["error"] = self.errors.get(entry["entry"]["id"]) or entry.get("error")
            entry["fields"] = drafts.fields(entry["kind"], entry.get("draft") or "")
        # a spoken order shows where it was said: only the live meeting has a « last one heard »
        snapshot["orders"] = [{key: e.get(key) for key in ("pos", "heard", "commande", "entree", "done")} for e in self.run.log.of("understood")]
        if self.mode != "direct":
            info = snapshot["info"] = {key: value for key, value in info.items() if key != "voice"}
        snapshot["labels"] = {turn["speaker"]: speakers.label(turn["speaker"], snapshot["speakers"]) for turn in self.run.turns()}
        # names given during the meeting: the film shows each one from the moment it was given
        snapshot["voices"] = [{key: e.get(key) for key in ("pos", "type", "speaker", "name", "from", "into")} for e in self.run.log.of("speaker_named", "speakers_merged")]
        since = info.get("working_since")
        return {
            **snapshot, "behind": time.time() - since if since else 0.0, "title": self.title, "mode": self.mode,
            "repo": config.GH_REPO, "effects": self.run.deps.effects, "wake_word": config.WAKE_WORD,
            "duration": max(last, info.get("transcribed_until", 0.0), info.get("position", 0.0)),
            "has_sound": self.mode != "direct" and bool(self.sound()), "events": len(self.run.log.events),
        }  # fmt: skip

    def events(self, query):
        """The log, lightest first: one line per event, without the heavy fields."""
        kinds, entry = query.get("type", [""])[0], query.get("entry", [""])[0]
        chosen = []
        for event in self.run.log.events:
            if kinds and event["type"] not in kinds.split(","):
                continue
            about = (event.get("entry"), f"e{event.get('entree')}", *map(str, event.get("key") if isinstance(event.get("key"), list) else [event.get("key")]))
            if entry and entry not in about:
                continue
            chosen.append({key: value for key, value in event.items() if key not in HEAVY})
        return chosen

    def write(self, body, work):
        """Run a change at the moment the viewer is looking at. The film is read only."""
        if self.mode == "film":
            raise ValueError("Le film se regarde : rien ne s'y modifie.")
        if self.mode == "direct":
            return work()
        with self.cursor_lock:
            self.run.cursor = float(body.get("at") or 0.0)
            try:
                return work()
            finally:
                self.run.cursor = None

    def act(self, entry_id, body):
        """Resume the card's graph with the gesture made. Raises ValueError when it does not accept it now."""
        action = body.get("action")
        if action not in self.run.allowed(entry_id) and not (action == "creer" and body.get("draft")):
            raise ValueError(f"Entry {entry_id} does not accept {action} now.")
        payload = {"action": action, **{key: body[key] for key in PAYLOAD if body.get(key) is not None and body.get(key) != ""}}
        self.errors.pop(entry_id, None)
        if action not in SLOW:
            return self.write(body, lambda: self.run.resume(entry_id, payload))

        def work():
            try:
                self.write(body, lambda: self.run.resume(entry_id, payload))
            except Exception as error:  # shown on the entry's card: the page has no other way to learn it
                self.errors[entry_id] = str(error)

        threading.Thread(target=work, daemon=True).start()
        return {"started": True}

    def post(self, path, body):
        if path == ["api", "edit"]:
            params = {key: value for key, value in body.items() if key not in ("kind", "entry", "at")}
            if body.get("kind") == "champs":  # a card's fields, joined back into the one draft the log keeps
                return self.act(body["entry"], {"action": "editer", "draft": drafts.draft_of(body["card"], body["fields"]), "at": body.get("at")})
            result = self.write(body, lambda: self.run.edit(body["kind"], body.get("entry"), **params))
            return {"suggestion": glossary_line(result["before"], result["after"])} if body["kind"] == "corriger_tour" else {"done": True}
        if path == ["api", "glossary"]:
            with config.GLOSSARY.open("a") as output:
                output.write(body["line"].strip().splitlines()[0] + "\n")
            return {"done": True}
        if path == ["api", "summary"]:  # waits for the analysis: a summary never delays an entry
            if self.mode == "film":
                raise ValueError("Le film se regarde : rien ne s'y modifie.")
            self.run.info["summarizing"] = True
            self.run.in_background(lambda: self.write(body, self.run.summarize))
            return {"started": True}
        if path == ["api", "speaker"]:
            if body.get("action") == "nommer":
                self.write(body, lambda: self.run.name_speaker(body["speaker"], body.get("name", "")))
            elif body.get("action") == "fondre":
                self.write(body, lambda: self.run.merge_speakers(body["speaker"], body["into"]))
            else:
                raise ValueError("Unknown voice gesture.")
            return {"done": True}
        if path == ["api", "order"]:  # an order typed instead of spoken: same path as the voice
            at = body.get("at") or self.run.position()
            return self.write(body, lambda: self.run.command(body["text"], float(at), body.get("speaker")))
        if len(path) == 3 and path[:2] == ["api", "entries"]:
            return self.act(path[2], body)
        raise LookupError(path)


class Handler(BaseHTTPRequestHandler):
    dashboard: Dashboard

    def log_message(self, *args):
        pass

    def reply(self, status, body, content_type="application/json; charset=utf-8", headers=()):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        # the page loads nothing from elsewhere and may not be framed by another site
        self.send_header("Content-Security-Policy", "default-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def allowed(self, url):
        """Only this machine's own page: the Host check stops DNS rebinding, the token stops other sites' requests."""
        port = self.server.server_address[1]
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        token = self.headers.get("X-Meeting-Token") or parse_qs(url.query).get("token", [""])[0]
        return url.path == "/" or secrets.compare_digest(token, self.dashboard.token)

    def send_sound(self):
        """The meeting's sound, with byte ranges: a player cannot seek without them."""
        path = self.dashboard.sound()
        if not path:
            return self.reply(404, {"error": "no sound"})
        size = path.stat().st_size
        match = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        start, end = 0, size - 1
        if match and (match.group(1) or match.group(2)):
            start = int(match.group(1)) if match.group(1) else size - int(match.group(2))
            end = min(int(match.group(2)), size - 1) if match.group(1) and match.group(2) else size - 1
        with path.open("rb") as source:
            source.seek(start)
            data = source.read(end - start + 1)
        headers = [("Accept-Ranges", "bytes")] + ([("Content-Range", f"bytes {start}-{end}/{size}")] if match else [])
        self.reply(206 if match else 200, data, "audio/mp4", headers)

    def do_GET(self):
        url = urlparse(self.path)
        if not self.allowed(url):
            return self.reply(403, {"error": "forbidden"})
        query = parse_qs(url.query)
        try:
            if url.path == "/":
                return self.reply(200, PAGE.read_text().replace("__TOKEN__", self.dashboard.token).encode(), "text/html; charset=utf-8")
            if url.path == "/audio":
                return self.send_sound()
            name = url.path.removeprefix("/files/captures/")
            if name != url.path and CAPTURE_NAME.fullmatch(name):
                path = getattr(self.dashboard.run, "captures_dir", self.dashboard.run.directory / "captures") / name
                return self.reply(200, path.read_bytes(), "image/png") if path.is_file() else self.reply(404, {"error": "not found"})
            if url.path == "/api/state":
                return self.reply(200, self.dashboard.state(int(query.get("from", ["0"])[0])))
            if url.path == "/api/events":
                return self.reply(200, self.dashboard.events(query))
            if url.path.startswith("/api/events/"):
                return self.reply(200, self.dashboard.run.log.events[int(url.path.rsplit("/", 1)[1])])
            self.reply(404, {"error": "not found"})
        except (IndexError, ValueError):
            self.reply(404, {"error": "not found"})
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
        except (ValueError, StopIteration, Blocked) as error:
            self.reply(409, {"error": str(error)})
        except Exception as error:
            self.reply(500, {"error": str(error)})
