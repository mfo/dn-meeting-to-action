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
COMPLETE_SECONDS = 45  # « complète avec ce que je viens de dire » : how far back that reaches


@dataclass
class Deps:
    journal: Journal
    setting: object
    glossary: str
    effects: bool
    entry: Callable
    lookup: Callable | None = None
    draft: Callable | None = None
    publish: Callable | None = None
    is_private: Callable | None = None
    clipboard: Callable | None = None
    capture: Callable | None = None


def entry_thread(entry_id):
    return {"configurable": {"thread_id": f"entree-{entry_id}"}}


class Run:
    def __init__(self, directory, setting, effects=False, chat=None, strict=False, drafts_dir=None, **actions):
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.drafts_dir = drafts_dir or directory / "propositions"
        journal = Journal(directory / "journal.sqlite", strict=strict, **({"chat": chat} if chat else {}))
        glossary = config.GLOSSARY.read_text() if config.GLOSSARY.is_file() else ""
        self.deps = Deps(journal=journal, setting=setting, glossary=glossary, effects=effects, entry=self.content, **actions)
        self.db = sqlite3.connect(directory / "graph.sqlite", check_same_thread=False)
        checkpointer = SqliteSaver(self.db)
        self.meeting = graphs.build_meeting_graph(self.deps, checkpointer)
        self.entries = graphs.build_entry_graph(self.deps, checkpointer)
        self.turns_path = directory / "turns.jsonl"
        self.steps_path = directory / "steps.jsonl"
        self.edits_path = directory / "corrections.json"
        self.lock = threading.RLock()  # one writer at a time on the meeting thread
        self.busy = set()  # entries whose graph is running: a second click must not resume them twice
        self.busy_lock = threading.Lock()
        self.redraft_in_background = False  # live and on-screen replays let a draft follow its entry
        self.info = {}  # what the source reports for the dashboard: audio levels, progress, errors
        self.open_entries()

    # --- the meeting graph

    def values(self):
        return self.meeting.get_state(MEETING_THREAD).values

    @property
    def turns_done(self):
        return self.values().get("turns_done", 0)

    def content(self, entry_id):
        """The live entry, as the meeting graph and the hand edits left it."""
        return next(entry for entry in self.values().get("entries", []) if entry["id"] == entry_id)

    def turns(self):
        """Turns heard so far, each with its index, with the corrections typed in the dashboard applied."""
        if not self.turns_path.exists():
            return []
        edits = json.loads(self.edits_path.read_text()) if self.edits_path.exists() else {}
        turns = [json.loads(line) for line in self.turns_path.read_text().splitlines()]
        return [{**turn, "index": i, "text": edits.get(str(i), turn["text"]), "edited": str(i) in edits} for i, turn in enumerate(turns)]

    def heard(self, turn):
        """A turn reached the transcript; it is shown at once, whenever its chunk gets analysed."""
        with self.turns_path.open("a") as output:
            output.write(json.dumps(turn, ensure_ascii=False) + "\n")

    def feed(self, chunk):
        """Run the meeting graph over a chunk, then open a thread for each entry it raised."""
        with self.lock:
            values = self.meeting.invoke({"chunk": chunk}, MEETING_THREAD)
            step = {
                "through": chunk["through"], "last_end": chunk["turns"][-1]["end"], "seconds": values["seconds"],
                "touched": values["touched"], "operations": [operation["op"] for operation in values["operations"]],
            }  # fmt: skip
            with self.steps_path.open("a") as output:
                output.write(json.dumps(step) + "\n")
        self.open_entries()
        if self.redraft_in_background:
            for entry_id in set(step["touched"]):
                threading.Thread(target=self.follow_draft, args=(entry_id,), daemon=True).start()
        return step

    def open_entries(self):
        """Start the thread of every entry that has none: also repairs a run stopped between the two graphs."""
        for entry in self.values().get("entries", []):
            thread = entry_thread(entry["id"])
            if not self.entries.get_state(thread).values:
                self.entries.invoke({"entry_id": entry["id"], "status": "en_attente"}, thread)

    def change(self, edit):
        """Apply edit(entries, chapters) to the meeting state. Every hand edit goes through here."""
        with self.lock:
            values = self.values()
            entries = [dict(entry) for entry in values.get("entries", [])]
            chapters = [dict(chapter) for chapter in values.get("chapters", [])]
            result = edit(entries, chapters)
            # written as the graph's last node, so that the edit schedules nothing
            self.meeting.update_state(MEETING_THREAD, {"entries": entries, "chapters": chapters}, as_node="chercher_references")
        return result

    def change_entry(self, entry_id, edit):
        def apply(entries, chapters):
            return edit(next(entry for entry in entries if entry["id"] == entry_id))

        return self.change(apply)

    # --- what a person does to an entry, from the page or by voice

    def freeze(self, entry_id, text=None, security=None):
        """A human took this entry: from now on the model may only suggest changes to it."""

        def edit(entry):
            entry["frozen"] = True
            if security is not None:
                entry["security"] = bool(security)
            if text and text.strip() and text.strip() != entry["text"]:
                entry["text"] = text.strip()
                entry["versions"] = entry["versions"] + [{"text": entry["text"], "at": entry["at"], "by": "moi", "why": "corrigé à la main"}]

        self.change_entry(entry_id, edit)

    def resume(self, entry_id, payload):
        thread = entry_thread(entry_id)
        with self.busy_lock:
            if entry_id in self.busy or not self.entries.get_state(thread).next:
                raise ValueError(f"Entry {entry_id} is not waiting for anything.")
            self.busy.add(entry_id)
        try:
            if payload["action"] in ("valider", "ecarter"):
                self.freeze(entry_id, payload.get("text"), payload.get("security"))
            values = self.entries.invoke(Command(resume=payload), thread)
            if values.get("draft"):  # the state is the truth; the file is its readable copy
                self.drafts_dir.mkdir(parents=True, exist_ok=True)
                (self.drafts_dir / f"{entry_id}.md").write_text(values["draft"])
        finally:
            self.busy.discard(entry_id)
        return self.entry(entry_id)

    def follow_draft(self, entry_id):
        """The entry gained context: its draft is written again, unless a person already edited it."""
        state = self.entries.get_state(entry_thread(entry_id))
        waiting = [interruption.value["attend"] for interruption in state.interrupts]
        if state.values.get("draft") and not state.values.get("draft_edited") and waiting == ["demande"]:
            try:
                self.resume(entry_id, {"action": "reprendre", "instruction": "Intègre le contexte ajouté à l'entrée depuis ce brouillon."})
            except ValueError:
                pass  # someone clicked first

    def edit(self, kind, entry_id=None, **params):
        """The hand edits of the dashboard. Raises KeyError or ValueError on a target that does not exist."""
        result = self.apply_edit(kind, entry_id, **params)
        if self.redraft_in_background and kind in ("rattacher", "note", "lien"):
            threading.Thread(target=self.follow_draft, args=(entry_id,), daemon=True).start()
        return result

    def apply_edit(self, kind, entry_id=None, **params):
        turns = self.turns()

        def passage(index):
            turn = turns[int(index)]
            return {"at": turn["start"], "speaker": turn["speaker"], "text": turn["text"][:400], "found": True, "by": "moi"}

        if kind == "corriger_tour":
            edits = json.loads(self.edits_path.read_text()) if self.edits_path.exists() else {}
            before = turns[int(params["index"])]["text"]
            edits[str(int(params["index"]))] = params["text"]
            self.edits_path.write_text(json.dumps(edits, ensure_ascii=False))
            return {"before": before, "after": params["text"]}
        if kind == "rattacher":
            return self.change_entry(entry_id, lambda e: e.update(passages=e["passages"] + [passage(params["index"])]))
        if kind == "detacher":
            return self.change_entry(entry_id, lambda e: e.update(passages=[p for i, p in enumerate(e["passages"]) if i != int(params["passage"])]))
        if kind in ("note", "lien", "capture"):
            value = params.get("value") or (self.deps.clipboard() if kind == "lien" else self.deps.capture(entry_id) if kind == "capture" else "")
            if not value:
                raise ValueError("Nothing to attach.")
            return self.change_entry(entry_id, lambda e: e.update(attachments=e["attachments"] + [{"kind": kind, "value": value}]))
        if kind == "securite":
            return self.change_entry(entry_id, lambda e: e.update(security=bool(params["value"])))
        if kind == "proposition":
            def settle(entry):
                proposal = entry.pop("proposal")
                if params["accept"]:
                    entry["text"] = proposal["text"]
                    entry["versions"] = entry["versions"] + [{"text": proposal["text"], "at": proposal["passage"]["at"], "by": "analyse", "why": proposal["why"]}]
                    entry["passages"] = entry["passages"] + [proposal["passage"]]

            return self.change_entry(entry_id, settle)
        if kind == "renommer_chapitre":
            return self.change(lambda entries, chapters: next(c for c in chapters if c["id"] == params["chapter"]).update(title=params["title"].strip()))
        if kind == "couper_chapitre":
            return self.change(lambda entries, chapters: split_chapter(entries, chapters, float(params["at"]), params.get("title", "")))
        if kind == "fusionner_chapitre":
            return self.change(lambda entries, chapters: merge_chapter(entries, chapters, params["chapter"]))
        raise KeyError(kind)

    # --- spoken orders

    def command(self, text, at):
        """Have the graph interpret a spoken order, then do what a click would have done."""
        with self.lock:
            done = self.turns_done
            understood = self.meeting.invoke({"chunk": {"command": text, "at": at, "turns": [], "through": done}}, MEETING_THREAD)["understood"]
        entry_id = f"e{understood['entree']}" if understood["entree"] else None
        self.info["voice"] = {**understood, "done": "Compris, en cours…"}  # shown before anything is done
        try:
            understood["done"] = self.execute(understood["commande"], entry_id, understood["texte"], at)
        except (ValueError, KeyError, StopIteration) as error:
            understood["done"] = f"Impossible : {error}"
        self.info["voice"] = understood
        with (self.directory / "commands.jsonl").open("a") as output:
            output.write(json.dumps(understood, ensure_ascii=False) + "\n")
        return understood

    def execute(self, command, entry_id, text, at):
        if command == "nouveau_sujet":
            self.edit("couper_chapitre", at=at, title=text)
            return "Nouveau sujet ouvert."
        if command == "inconnue" or not entry_id:
            return "Ordre non compris : rien n'a été fait."
        number = entry_id[1:]
        if command in ("valider", "ecarter"):
            self.resume(entry_id, {"action": command})
            return f"Entrée {number} {'validée' if command == 'valider' else 'écartée'}."
        if command == "preparer_issue":
            if self.entry(entry_id)["waiting"] == "decision":
                self.resume(entry_id, {"action": "valider"})
            threading.Thread(target=self.resume, args=(entry_id, {"action": "preparer"}), daemon=True).start()
            return f"Brouillon d'issue demandé pour l'entrée {number}."
        if command == "completer":
            recent = [turn for turn in self.turns() if at - COMPLETE_SECONDS <= turn["start"] < at]
            for turn in recent:
                self.edit("rattacher", entry_id, index=turn["index"])
            if text:
                self.edit("note", entry_id, value=text)
            return f"Entrée {number} complétée avec {len(recent)} phrases."
        if command == "ajouter_lien":
            self.edit("lien", entry_id)
            return f"Lien du presse-papiers ajouté à l'entrée {number}."
        if command == "capturer_ecran":
            self.edit("capture", entry_id)
            return f"Capture d'écran ajoutée à l'entrée {number}."
        raise KeyError(command)

    # --- reading

    def entry(self, entry_id):
        state = self.entries.get_state(entry_thread(entry_id))
        waiting = [interruption.value["attend"] for interruption in state.interrupts]
        return {**state.values, "entry": self.content(entry_id), "waiting": waiting[0] if waiting else None, "busy": entry_id in self.busy}

    def snapshot(self):
        """Everything the dashboard and the reports show."""
        values = self.values()
        steps = [json.loads(line) for line in self.steps_path.read_text().splitlines()] if self.steps_path.exists() else []
        return {
            "summary": values.get("summary", ""),
            "chapters": values.get("chapters", []),
            "entries": [self.entry(entry["id"]) for entry in values.get("entries", [])],
            "references": values.get("references", []),
            "turns": self.turns(),
            "steps": steps,
            "info": self.info,
        }

    def close(self):
        self.db.close()
        self.deps.journal.db.close()


def split_chapter(entries, chapters, at, title):
    """Start a new chapter at `at`: the entries raised from there on follow it."""
    index = max((i for i, chapter in enumerate(chapters) if chapter["start"] <= at), default=None)
    if index is None or at - chapters[index]["start"] < 1:
        raise ValueError("No chapter to cut there.")
    old = chapters[index]
    new = {"id": graphs.next_chapter_id(chapters), "title": title.strip() or "Nouveau sujet", "start": at, "end": old["end"]}
    old["end"] = at
    chapters.insert(index + 1, new)
    for entry in entries:
        if entry["chapter"] == old["id"] and entry["at"] >= at:
            entry["chapter"] = new["id"]


def merge_chapter(entries, chapters, chapter_id):
    """Fold a chapter into the one before it."""
    index = next(i for i, chapter in enumerate(chapters) if chapter["id"] == chapter_id)
    if index == 0:
        raise ValueError("The first chapter has nothing before it.")
    gone = chapters.pop(index)
    chapters[index - 1]["end"] = gone["end"]
    for entry in entries:
        if entry["chapter"] == gone["id"]:
            entry["chapter"] = chapters[index - 1]["id"]
