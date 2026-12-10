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
from . import actions, events, graphs, settings
from .run import Run
from .server import Dashboard

STATE = config.HOME / ".assistant.json"
RUN_DIR = "assistant"
SILENT_DB = -80.0
MAX_WAIT_SECONDS = 60  # a chunk is analysed after this long even if it is still small
LABELS = {"decision": "Décisions", "action": "Actions", "question": "Questions ouvertes", "ticket": "Sujets de ticket"}


def wire(run, drafts_parent):
    """Give a run its actions. Drafts go under drafts_parent/propositions."""
    run.drafts_dir = drafts_parent / "propositions"
    run.deps.lookup, run.deps.publish, run.deps.is_private = actions.lookup, actions.publish, actions.is_private
    run.deps.draft = actions.drafter(drafts_parent, lambda: run.snapshot()["turns"], run.deps.glossary)
    return run


def open_run(meeting_dir):
    """The run of a meeting recorded with the assistant: the only kind allowed to create an issue."""
    return wire(Run(meeting_dir / RUN_DIR, settings.load(config.GRAPH_SETTING), effects=True), meeting_dir)


def stop_previous():
    """One dashboard at a time: the previous meeting's assistant gives up its port."""
    if STATE.exists():
        pid = json.loads(STATE.read_text())["pid"]
        if pid != os.getpid() and capture.alive(pid):
            os.kill(pid, signal.SIGTERM)
            time.sleep(1)
        STATE.unlink(missing_ok=True)


def serve(run, title, mode):
    stop_previous()
    dashboard = Dashboard(run, title, mode)
    url = dashboard.start()
    STATE.write_text(json.dumps({"pid": os.getpid(), "url": url, "dir": str(run.directory.parent)}))
    return url


def analyse_forever(run, chunks, started_at):
    """Feed the graph from the queue. When several chunks wait, they are merged: the analysis catches up."""
    while True:
        waiting = [chunks.get()]
        while not chunks.empty():
            waiting.append(chunks.get())
        chunk = events.merge(waiting)
        try:
            run.feed(chunk)
            run.info["lag"] = (datetime.now() - started_at).total_seconds() - chunk["turns"][-1]["end"]
        except Exception as error:  # a failed chunk must not stop the meeting: say so and go on
            run.info["error"] = str(error)
        for _ in waiting:
            chunks.task_done()


def follow_capture(state):
    """Run until the capture stops and everything said has been analysed; the dashboard stays up after that."""
    meeting_dir, started_at = Path(state["dir"]), datetime.fromisoformat(state["started_at"])
    run = open_run(meeting_dir)
    serve(run, state["name"], "direct")
    chunks = queue.Queue()
    threading.Thread(target=analyse_forever, args=(run, chunks, started_at), daemon=True).start()

    chunker = events.Chunker(run.deps.setting)
    done, already_heard = run.turns_done, len(run.snapshot()["turns"])
    seen, last_chunk = 0, time.monotonic()

    def put(chunk):
        nonlocal last_chunk
        last_chunk = time.monotonic()
        if chunk and chunk["through"] > done:  # after a restart the capture is read again from its start
            chunks.put(chunk)

    def heard(line):
        nonlocal seen
        turn = events.Turn(line.start, line.end, line.speaker, line.text)
        if seen >= already_heard:
            run.heard(vars(turn))
        seen += 1
        for chunk in chunker.add(turn):
            put(chunk)

    def tick(tracks):
        run.info["audio"] = {
            track.speaker: {"db": float(track.level), "silent": bool(track.level < SILENT_DB)}
            for track in tracks if track.level is not None
        }  # fmt: skip
        if chunker.pending and time.monotonic() - last_chunk > MAX_WAIT_SECONDS:
            put(chunker.flush())

    def running():
        now = capture.current()
        return bool(now) and now["dir"] == state["dir"] and capture.alive(now["pid"])

    live.run(meeting_dir, state["name"], started_at, running, heard=heard, tick=tick)
    put(chunker.flush())
    chunks.join()
    run.info["finished"] = True
    (run.directory / "finished").write_text("")
    return run


def wait_finished(meeting_dir, timeout=600):
    """Called by `meeting stop`: let the assistant analyse the end of the meeting before the notes are written."""
    marker = meeting_dir / RUN_DIR / "finished"
    state = json.loads(STATE.read_text()) if STATE.exists() else None
    if not state or state["dir"] != str(meeting_dir):
        return False
    deadline = time.time() + timeout
    while not marker.exists() and capture.alive(state["pid"]) and time.time() < deadline:
        time.sleep(1)
    return marker.exists()


def write_entries(meeting_dir):
    """entrees.md for the notes agent: what the dashboard holds, by review status. None without a run."""
    if not (meeting_dir / RUN_DIR / "graph.sqlite").is_file():
        return None
    run = open_run(meeting_dir)
    entries = run.snapshot()["entries"]
    run.close()
    groups = (
        ("Validées", lambda e: e["status"] not in ("en_attente", "ecartee")),
        ("Non relues", lambda e: e["status"] == "en_attente"),
        ("Écartées", lambda e: e["status"] == "ecartee"),
    )
    lines = ["# Entrées relevées pendant la réunion"]
    for title, keep in groups:
        lines += ["", f"## {title}", ""]
        kept = [e for e in entries if keep(e)]
        lines += [f"- {LABELS[e['entry']['type']]} [{graphs.stamp(e['entry']['at'])}] : {e['text']}" for e in kept] or ["Rien."]
    path = meeting_dir / "entrees.md"
    path.write_text("\n".join(lines) + "\n")
    return path
