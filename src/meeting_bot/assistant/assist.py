"""The live assistant: transcribes the running capture, feeds the graph and serves the dashboard."""
import json
import os
import queue
import signal
import threading
import time
from datetime import datetime
from pathlib import Path

from .. import capture, config, live
from . import actions, events, graphs, process, settings
from .run import Run
from .server import Dashboard

STATE = config.HOME / ".assistant.json"
RUN_DIR = "assistant"
SILENT_DB = -80.0
CHECK_SECONDS = 30
LABELS = {"decision": "Décision", "action": "Action", "question": "Question", "ticket": "Sujet de ticket"}


def wire(run, parent):
    """Give a run what its port may reach. Drafts go under parent/propositions, screenshots under parent/captures."""
    run.drafts_dir, run.captures_dir = parent / "propositions", parent / "captures"
    run.actions.update(
        lookup=actions.lookup, publish=actions.publish, is_private=actions.is_private,
        clipboard=actions.clipboard, capture=actions.screen_capture(run.captures_dir), draft=actions.drafter(run, run.drafts_dir),
    )  # fmt: skip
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
    STATE.write_text(json.dumps({"pid": os.getpid(), "url": url, "dir": str(meeting_dir or run.directory.parent)}))
    return url


def work_forever(run, items):
    """Feed the graph from the queue, in order. Chunks waiting together are merged: the analysis catches up."""
    carried = []  # chunks whose analysis failed: tried again with the next one rather than lost
    while True:
        batch = [items.get()]
        while batch[0][0] == "chunk" and not items.empty() and items.queue[0][0] == "chunk":
            batch.append(items.get())
        run.info["working_since"] = batch[0][-1]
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
        if items.empty():
            run.info["working_since"] = None
        for _ in batch:
            items.task_done()


def follow_capture(state):
    """Run until the capture stops and everything said has been analysed; the dashboard stays up after that."""
    meeting_dir, started_at = Path(state["dir"]), datetime.fromisoformat(state["started_at"])
    run = open_run(meeting_dir)
    run.clock = lambda: (datetime.now() - started_at).total_seconds()
    serve(run, state["name"], "direct", meeting_dir)
    items = queue.Queue()
    threading.Thread(target=work_forever, args=(run, items), daemon=True).start()
    pipeline = process.Pipeline(run, lambda chunk: items.put(("chunk", chunk, time.time())), lambda order, at, speaker: items.put(("order", order, at, speaker, time.time())))
    seen = {"check": 0.0, "segments": {}, "alerts": None}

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
            if alerts != seen["alerts"]:
                run.emit("capture", alerts=alerts, audio=run.info["audio"])
            run.info["alerts"] = seen["alerts"] = alerts

    def running():
        now = capture.current()
        return bool(now) and now["dir"] == state["dir"] and capture.alive(now["pid"])

    live.run(meeting_dir, state["name"], started_at, running, heard=pipeline.utterance, tick=tick)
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
    """entrees.md for the notes agent: what the dashboard holds, by review status. None without a run."""
    if not process.source_log(meeting_dir).is_file():
        return None
    snapshot = Run(meeting_dir / RUN_DIR, settings.load(config.GRAPH_SETTING)).snapshot()
    if not snapshot["steps"]:
        return None  # a log rebuilt from the transcript holds turns only: nothing was reviewed
    titles = {chapter["id"]: chapter["title"] for chapter in snapshot["chapters"]}
    kept = [item for item in snapshot["entries"] if item["entry"]["state"] in ("ouverte", "fermee")]
    groups = (
        ("Validées", lambda item: item["status"] not in ("en_attente", "ecartee")),
        ("Non relues", lambda item: item["status"] == "en_attente"),
        ("Écartées", lambda item: item["status"] == "ecartee"),
    )

    def line(item):
        entry = item["entry"]
        answer = f" Réponse donnée en réunion : {entry['answer']}" if entry.get("answer") else ""
        notes = "".join(f" Note : {a['value']}." for a in entry["attachments"] if a["kind"] in ("note", "lien"))
        return f"- {LABELS[entry['type']]} [{graphs.stamp(entry['at'])}] ({titles.get(entry['chapter'], '')}) : {entry['text']}{answer}{notes}"

    lines = ["# Entrées relevées pendant la réunion", "", "Sujets abordés : " + " ; ".join(titles.values()) + "."]
    for title, keep in groups:
        lines += ["", f"## {title}", ""]
        lines += [line(item) for item in kept if keep(item)] or ["Rien."]
    path = meeting_dir / "entrees.md"
    path.write_text("\n".join(lines) + "\n")
    return path
