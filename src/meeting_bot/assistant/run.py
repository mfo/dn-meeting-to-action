"""One run of the graphs over one meeting: its folder holds the checkpoints, the journal and the turns."""
import json
import sqlite3
import threading
from dataclasses import dataclass
from typing import Callable

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from .. import config
from . import graphs
from .journal import Journal

MEETING_THREAD = {"configurable": {"thread_id": "reunion"}}


@dataclass
class Deps:
    journal: Journal
    setting: object
    glossary: str
    effects: bool
    lookup: Callable | None = None
    draft: Callable | None = None
    publish: Callable | None = None
    is_private: Callable | None = None


def entry_thread(entry_id):
    return {"configurable": {"thread_id": f"entree-{entry_id}"}}


class Run:
    def __init__(self, directory, setting, effects=False, chat=None, strict=False, drafts_dir=None, **actions):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.drafts_dir = drafts_dir or directory / "propositions"
        self.busy = set()  # entries whose graph is running: a second click must not resume them twice
        self.busy_lock = threading.Lock()
        journal = Journal(directory / "journal.sqlite", strict=strict, **({"chat": chat} if chat else {}))
        glossary = config.GLOSSARY.read_text() if config.GLOSSARY.is_file() else ""
        self.deps = Deps(journal=journal, setting=setting, glossary=glossary, effects=effects, **actions)
        self.db = sqlite3.connect(directory / "graph.sqlite", check_same_thread=False)
        checkpointer = SqliteSaver(self.db)
        self.meeting = graphs.build_meeting_graph(self.deps, checkpointer)
        self.entries = graphs.build_entry_graph(self.deps, checkpointer)
        self.turns_path = directory / "turns.jsonl"
        self.steps_path = directory / "steps.jsonl"
        self.lock = threading.Lock()  # one writer at a time on the meeting thread
        self.info = {}  # what the source reports for the dashboard: audio levels, lag, finished
        self.open_entries()

    # --- the meeting graph

    def values(self):
        return self.meeting.get_state(MEETING_THREAD).values

    @property
    def turns_done(self):
        return self.values().get("turns_done", 0)

    def heard(self, turn):
        """A turn reached the transcript; it is shown at once, whenever its chunk gets analysed."""
        with self.turns_path.open("a") as output:
            output.write(json.dumps(turn, ensure_ascii=False) + "\n")

    def feed(self, chunk):
        """Run the meeting graph over a chunk, then open a thread for each entry it raised."""
        with self.lock:
            before = len(self.values().get("entries", []))
            values = self.meeting.invoke({"chunk": chunk}, MEETING_THREAD)
            step = {
                "through": chunk["through"], "last_end": chunk["turns"][-1]["end"], "seconds": values["seconds"],
                "entries": [entry["id"] for entry in values["entries"][before:]],
            }  # fmt: skip
            with self.steps_path.open("a") as output:
                output.write(json.dumps(step) + "\n")
        self.open_entries()
        return step

    def open_entries(self):
        """Start the thread of every entry that has none: also repairs a run stopped between the two graphs."""
        for entry in self.values().get("entries", []):
            thread = entry_thread(entry["id"])
            if not self.entries.get_state(thread).values:
                self.entries.invoke({"entry": entry, "status": "en_attente", "text": entry["text"]}, thread)

    # --- the entry graphs

    def resume(self, entry_id, payload):
        thread = entry_thread(entry_id)
        with self.busy_lock:
            if entry_id in self.busy or not self.entries.get_state(thread).next:
                raise ValueError(f"Entry {entry_id} is not waiting for anything.")
            self.busy.add(entry_id)
        try:
            values = self.entries.invoke(Command(resume=payload), thread)
            if values.get("draft"):  # the state is the truth; the file is its readable copy
                self.drafts_dir.mkdir(parents=True, exist_ok=True)
                (self.drafts_dir / f"{entry_id}.md").write_text(values["draft"])
        finally:
            self.busy.discard(entry_id)
        return self.entry(entry_id)

    def entry(self, entry_id):
        state = self.entries.get_state(entry_thread(entry_id))
        waiting = [interruption.value["attend"] for interruption in state.interrupts]
        return {**state.values, "waiting": waiting[0] if waiting else None, "busy": entry_id in self.busy}

    def snapshot(self):
        """Everything the dashboard and the reports show."""
        values = self.values()
        turns = [json.loads(line) for line in self.turns_path.read_text().splitlines()] if self.turns_path.exists() else []
        steps = [json.loads(line) for line in self.steps_path.read_text().splitlines()] if self.steps_path.exists() else []
        return {
            "summary": values.get("summary", ""),
            "entries": [self.entry(entry["id"]) for entry in values.get("entries", [])],
            "references": values.get("references", []),
            "turns": turns,
            "steps": steps,
            "info": self.info,
        }

    def close(self):
        self.db.close()
        self.deps.journal.db.close()
