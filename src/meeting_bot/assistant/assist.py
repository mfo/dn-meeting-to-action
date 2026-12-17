"""The live assistant: transcribes the running capture, feeds the graph and serves the dashboard."""
import json
import os
import queue
import signal
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from .. import capture, config, diarize, live, speakers
from . import actions, drafts, events, graphs, process, requete, settings
from .run import Run
from .server import Dashboard

STATE = config.HOME / ".assistant.json"
RUN_DIR = "assistant"
SILENT_DB = -80.0
CHECK_SECONDS = 30


def wire(run, parent):
    """Give a run what its port may reach. Drafts go under parent/propositions."""
    run.drafts_dir = parent / "propositions"
    run.actions.update(lookup=actions.lookup, publish=actions.publish, clipboard=actions.clipboard, draft=actions.drafter(run, run.drafts_dir))
    if config.DB_URL:  # without it, a question to the base gets a card that says no base is reachable
        run.actions["base"] = requete.Database(config.DB_URL, config.DB_TIMEOUT_S, config.DB_MAX_COST)
    run.deps.lookup = run.lookup
    run.follow_drafts = True
    return run


def open_run(meeting_dir, effects=True):
    """The run of a meeting recorded with the assistant, rebuilt from its log. Only a live one may create an issue."""
    run = Run(meeting_dir / RUN_DIR, settings.load(config.GRAPH_SETTING), effects=effects, header={"name": meeting_dir.name})
    return wire(run, meeting_dir)


def stop_previous():
    """One dashboard at a time: the previous meeting's assistant gives up its port."""
    if STATE.exists():
        pid = json.loads(STATE.read_text())["pid"]
        if pid != os.getpid() and capture.alive(pid, "meeting"):
            os.kill(pid, signal.SIGTERM)
            time.sleep(1)
        STATE.unlink(missing_ok=True)


def serve(run, title, mode, meeting_dir=None):
    stop_previous()
    dashboard = Dashboard(run, title, mode, meeting_dir=meeting_dir)
    url = dashboard.start()
    STATE.write_text(json.dumps({"pid": os.getpid(), "url": url, "dir": str(meeting_dir or run.directory.parent), "guest": dashboard.guest_token}))
    return url


def share_link(public_url=None):
    """The read-only link to the running dashboard, through a tunnel to its port: ngrok's, unless another is named."""
    if not STATE.exists() or not capture.alive(json.loads(STATE.read_text())["pid"], "meeting"):
        raise SystemExit("Aucun tableau de bord ne tourne : `meeting start` d'abord.")
    state = json.loads(STATE.read_text())
    port = state["url"].rstrip("/").rsplit(":", 1)[1]
    if not public_url:
        try:  # the ngrok agent lists its tunnels on this machine only
            with urllib.request.urlopen("http://127.0.0.1:4040/api/tunnels", timeout=3) as response:
                tunnels = json.loads(response.read())["tunnels"]
        except OSError:
            tunnels = []
        public_url = next((t["public_url"] for t in tunnels if t["public_url"].startswith("https") and t["config"]["addr"].endswith(f":{port}")), None)
    if not public_url:
        raise SystemExit(f"Aucun tunnel vers le port {port}. Lancez `ngrok http {port}` dans un autre terminal, puis relancez `meeting share`.")
    return f"{public_url.rstrip('/')}/?invite={state['guest']}"


def work_forever(run, items):
    """Feed the graph from the queue, in order. Chunks waiting together are merged: the analysis catches up."""
    carried = []  # chunks whose analysis failed: tried again with the next one rather than lost
    while True:
        batch = [items.get()]
        while batch[0][0] == "chunk" and not items.empty() and items.queue[0][0] == "chunk":
            batch.append(items.get())
        try:
            if batch[0][0] == "order":
                run.command(*batch[0][1:4])
            else:
                run.feed(events.merge(carried + [item[1] for item in batch]))
                carried = []
            run.info.pop("error", None)
        except Exception as error:  # a failed call must not stop the meeting: say so in the dashboard and go on
            run.info["error"] = f"L'analyse a échoué : {error}"
            if batch[0][0] == "chunk":
                carried += [item[1] for item in batch]
        for _ in batch:
            items.task_done()


def start_analysis(run, items):
    """The live analysis, fed from `items`. A draft or a summary waits until no chunk waits in it either."""
    run.waiting = items.qsize
    threading.Thread(target=work_forever, args=(run, items), daemon=True).start()
    return items


def follow_capture(state):
    """Run until the capture stops and everything said has been analysed; the dashboard stays up after that."""
    meeting_dir, started_at = Path(state["dir"]), datetime.fromisoformat(state["started_at"])
    run = open_run(meeting_dir)
    run.clock = lambda: (datetime.now() - started_at).total_seconds()
    serve(run, state["name"], "direct", meeting_dir)
    items = start_analysis(run, queue.Queue())
    pipeline = process.Pipeline(run, lambda chunk: items.put(("chunk", chunk, time.time())), lambda order, at, speaker: items.put(("order", order, at, speaker, time.time())))
    seen = {"check": 0.0, "segments": {}, "alerts": None}
    diarizer = diarize.Diarizer()

    def tick(tracks):
        for track in tracks:  # each segment of sound received is a fact of the log
            for index in range(seen["segments"].get(track.speaker, len([e for e in run.log.of("segment") if e["track"] == track.speaker])), track.consumed):
                run.emit("segment", track=track.speaker, index=index)
            seen["segments"][track.speaker] = track.consumed
        run.info["audio"] = {
            track.speaker: {"db": float(track.level), "silent": bool(track.level < SILENT_DB)}
            for track in tracks if track.level is not None
        }  # fmt: skip
        pipeline.frontier(process.track_frontier(tracks))
        if time.monotonic() - seen["check"] > CHECK_SECONDS:
            seen["check"] = time.monotonic()
            current = capture.current()
            alerts = capture.problems(current) if current and current["dir"] == state["dir"] else []
            alerts += [diarizer.degraded] if diarizer.degraded else []
            if alerts != seen["alerts"]:
                run.emit("capture", alerts=alerts, audio=run.info["audio"])
            run.info["alerts"] = seen["alerts"] = alerts

    def running():
        now = capture.current()
        return bool(now) and now["dir"] == state["dir"] and capture.alive(now["pid"])

    live.run(meeting_dir, state["name"], started_at, running, heard=pipeline.utterance, tick=tick, diarizer=diarizer)
    pipeline.finish()
    items.join()
    try:
        run.summarize(by="fin")
    except Exception as error:  # the notes do not depend on it: say so and finish the meeting
        run.info["error"] = f"Le résumé a échoué : {error}"
    run.emit("meeting", done=True)  # `meeting stop` waits for this line before writing the notes
    run.info.update(finished=True, alerts=[])
    return run


def wait_finished(meeting_dir, timeout=600):
    """Called by `meeting stop`: let the assistant analyse the end of the meeting before the notes are written."""
    state = json.loads(STATE.read_text()) if STATE.exists() else None
    if not state or state["dir"] != str(meeting_dir):
        return False

    def done():
        return any(event["type"] == "meeting" and event.get("done") for event in process.read_events(process.source_log(meeting_dir))[-5:])

    deadline = time.time() + timeout
    while not done() and capture.alive(state["pid"], "meeting") and time.time() < deadline:
        time.sleep(1)
    return done()


def write_entries(meeting_dir):
    """entrees.md for the notes agent: what the meeting left to do and what became of it. None without a run."""
    if not process.source_log(meeting_dir).is_file():
        return None
    snapshot = Run(meeting_dir / RUN_DIR, settings.load(config.GRAPH_SETTING)).snapshot()
    if not snapshot["steps"]:
        return None  # a log rebuilt from the transcript holds turns only: nothing was handled
    path = meeting_dir / "entrees.md"
    path.write_text(entries_text(snapshot))
    return path


DONE = {"issue_creee": "faites", "mail_ouvert": "faites", "garde": "gardés", "pas_utile": "pas utiles"}


LABELS = {"issue": "Issue", "mail": "Mail", "chiffre": "Chiffre"}


def entries_text(snapshot):
    """Done cards by chapter, with their issue or « mail ouvert »; then the cards not useful, then those left untouched."""
    titles = {chapter["id"]: chapter["title"] for chapter in snapshot["chapters"]}
    cards = [item for item in snapshot["entries"] if item["kind"] and item["entry"]["state"] == "ouverte"]

    def line(item, done=False):
        entry, kind = item["entry"], item["kind"]
        shown = drafts.fields(kind, item.get("draft") or "")
        what = shown.get("title") or shown.get("subject") or entry["text"]
        who = speakers.label(entry["passages"][0]["speaker"], snapshot.get("speakers")) if entry["passages"] else "à préciser"
        due = f" — {entry['due']}" if entry.get("due") else ""
        result = ""
        if done and item["status"] == "issue_creee":
            result = f" — issue créée : {item['issue']['url']}"
        elif done and item["status"] == "mail_ouvert":
            result = f" — mail ouvert, à : {shown.get('to') or 'à préciser'}"
        return f"- {LABELS[kind]} : {what} — {who}{due}{result} [{graphs.stamp(entry['at'])}]"

    def number(item):
        """A kept number with what makes it checkable: the question, the copy it comes from, the query."""
        answer = item["entry"].get("reponse") or {}
        copy = f" — copie de la base au {answer['copie']}" if answer.get("copie") else ""
        copy += f" — {answer['avertissement']}" if answer.get("avertissement") else ""
        lines = [f"- {requete.sentence(answer)} — question : {answer.get('question') or item['entry']['text']}{copy} [{graphs.stamp(item['entry']['at'])}]"]
        if answer.get("sql"):
            lines += ["", "  ```sql", *[f"  {row}" for row in answer["sql"].splitlines()], "  ```", ""]
        return "\n".join(lines)

    lines = ["# Ce que la réunion laisse à faire", "", "Chapitres : " + " ; ".join(titles.values()) + "."]
    if snapshot.get("recap"):
        lines += ["", "## Résumé écrit pendant la réunion", "", snapshot["recap"]["text"]]
    lines += ["", "## Faites"]
    done = [item for item in cards if DONE.get(item["status"]) == "faites"]
    kept = [item for item in cards if item["status"] == "garde"]
    for chapter_id, title in titles.items():
        inside = [item for item in done if item["entry"]["chapter"] == chapter_id]
        if inside:
            lines += ["", f"### {title}", "", *[line(item, done=True) for item in inside]]
    if not done:
        lines += ["", "Rien."]
    for heading, keep in (("Pas utiles", lambda item: item["status"] == "pas_utile"), ("Non traitées", lambda item: item["status"] not in DONE)):
        lines += ["", f"## {heading}", ""]
        lines += [line(item) for item in cards if keep(item)] or ["Rien."]
    lines += ["", "## Chiffres cités", "", *([number(item) for item in kept] or ["Rien."])]
    return "\n".join(lines) + "\n"
