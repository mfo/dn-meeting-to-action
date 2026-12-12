"""One run of the graphs over one meeting, driven by its event log.

Every change goes through an event: it is written to the log, then applied. Opening a run replays its
log through the same code, with the model and the effects answered from the log: nothing else is stored.
"""
import hashlib
import queue
import threading
import time
from dataclasses import dataclass
from typing import Callable

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from .. import config, speakers
from . import events, graphs
from .log import Blocked, EventLog, ModelCalls, Port

MEETING_THREAD = {"configurable": {"thread_id": "reunion"}}
COMPLETE_SECONDS = 45  # « complète avec ce que je viens de dire » : how far back that reaches
LOG_NAME = "journal.jsonl"
GESTURES = graphs.GESTURES
LEGACY = {"ecarter": "pas_utile"}  # what older logs called a gesture of today; « valider » only froze the entry
TAKEN = ("editer", "creer", "mail_ouvert", "pas_utile")  # a person took the card: the model may only suggest from then on
INNER = ("model_call", "effect", "operation", "understood")  # written even inside an event already written
DEFERRED = ("auto", "suivi")  # gestures the code made in the background, never replayed as a person's


@dataclass
class Deps:
    calls: ModelCalls
    setting: object
    glossary: str
    effects: bool
    entry: Callable
    ready: Callable
    names: Callable = dict  # what each voice is called now, for what the model reads
    lookup: Callable | None = None
    draft: Callable | None = None
    publish: Callable | None = None
    is_private: Callable | None = None


def entry_thread(entry_id):
    return {"configurable": {"thread_id": f"entree-{entry_id}"}}


class Run:
    """actions: lookup, draft, publish, is_private, clipboard, capture — what the port may run when live."""

    def __init__(self, directory, setting, effects=False, chat=None, header=None, simulated=False, known_calls=(), **actions):
        self.directory = directory
        self.setting = setting
        self.log = EventLog(directory / LOG_NAME)
        self.actions = actions
        self.drafts_dir = directory / "propositions"
        self.simulated, self.free_at = simulated, 0.0  # a reprocessing computes when each result would have shown
        self.started = time.time()
        self.lock = threading.RLock()  # one writer at a time on the meeting thread and on the log's order
        self.busy, self.busy_lock = set(), threading.Lock()
        self.recording, self.rebuilding, self.local = False, False, threading.local()
        self.clock, self.cursor = None, None  # live: seconds since the meeting started; replay: where the viewer is
        self.follow_drafts = False  # live and on-screen runs draft each card, and let a draft follow its entry
        self.analysing, self.waiting = 0, lambda: 0  # an analysis running, or waiting in the live queue
        self.jobs = None
        self.info, self.turn_list, self.edits, self.steps, self.orders = {}, [], {}, [], []
        self.recap = None  # the summary asked for, or written at the end of the meeting
        self.calls = ModelCalls(self.emit, self.log.of("model_call"), borrowed=known_calls, **({"chat": chat} if chat else {}))
        self.port = Port(self.emit, self.log.of("effect"))
        glossary = config.GLOSSARY.read_text() if config.GLOSSARY.is_file() else ""
        self.deps = Deps(
            calls=self.calls, setting=setting, glossary=glossary, effects=effects, entry=self.content, ready=self.ready,
            lookup=self.lookup if "lookup" in actions else None, draft=self.draft, publish=self.publish, is_private=self.is_private,
            names=lambda: speakers.names(self.log.events),
        )  # fmt: skip
        checkpointer = MemorySaver()  # the graphs' state lives in memory only: the log rebuilds it
        self.meeting = graphs.build_meeting_graph(self.deps, checkpointer)
        self.entries = graphs.build_entry_graph(self.deps, checkpointer)
        if not self.log.events:
            self.recording = True
            # what this log depends on: change one of these and it is another log
            depends = dict(setting=setting.name, prompt=setting.prompt, model=setting.model, asr=config.ASR_MODEL, glossary=hashlib.sha1(glossary.encode()).hexdigest()[:12])
            self.emit("meeting", 0.0, **depends, **(header or {}))
            self.recording = False
        self.rebuild()
        self.recording = True

    # --- the log

    @property
    def depth(self):
        return getattr(self.local, "depth", 0)

    @depth.setter
    def depth(self, value):
        self.local.depth = value  # per thread: a draft being written elsewhere must not hide this thread's events

    def position(self):
        """Where in the meeting an event happens, to the millisecond, as the log will keep it."""
        if self.rebuilding:
            return self.replayed_pos
        if self.cursor is not None:
            return round(self.cursor, 3)
        if self.clock:
            return round(self.clock(), 3)
        return round(self.free_at if self.simulated else time.time() - self.started, 3)

    def ready(self, last_end, seconds):
        """When an analysis result shows up in the meeting: now when live, computed when reprocessing at full speed."""
        if self.simulated and not self.rebuilding:
            self.free_at = round(max(self.free_at, last_end) + seconds, 3)
            return self.free_at
        return self.position()

    def emit(self, kind, pos=None, /, **data):
        """Write an event, unless the log is being replayed or this is the inner step of an event already written."""
        if self.recording and (self.depth == 0 or kind in INNER):
            return self.log.append(kind, self.position() if pos is None else pos, **data)
        return None

    def rebuild(self):
        """Replay the log through the graphs. The model and the effects are answered from the log only."""
        self.calls.strict = self.port.replaying = self.rebuilding = True
        # the graphs take the paths they took live; the port still serves recorded results only, and runs nothing
        allowed, self.deps.effects = self.deps.effects, True
        recorded = list(self.log.events)
        calls = [event for event in recorded if event["type"] == "model_call"]
        for event in recorded:
            self.replayed_pos = event["pos"]
            # a chunk is written after its analysis, an order before its interpretation
            if event["type"] == "chunk":
                self.calls.forced = next((c for c in reversed(calls) if c["n"] < event["n"] and c["node"] == "analyser"), None)
            elif event["type"] == "order":
                self.calls.forced = next((c for c in calls if c["n"] > event["n"] and c["node"] == "interpreter"), None)
            elif event["type"] == "action" and event["kind"] == "resumer":
                self.calls.forced = next((c for c in calls if c["n"] > event["n"] and c["node"] == "resumer"), None)
            try:
                if event["type"] == "turn":
                    self.turn_list.append(vars(events.turn_of(event["turn"])))
                elif event["type"] == "meeting" and event.get("done"):
                    self.info["finished"] = True
                elif event["type"] == "chunk":
                    self.feed({**event["chunk"], "turns": [vars(events.turn_of(t)) for t in event["chunk"]["turns"]]})
                elif event["type"] == "order":
                    self.command(event["text"], event["said_at"], event.get("speaker"))
                elif event["type"] == "action":
                    self.act(event["kind"], event.get("entry"), **event["params"])
            except Exception:
                continue  # what failed when it happened fails the same way again
        self.calls.strict = self.rebuilding = False
        self.deps.effects = allowed
        self.free_at = max([step["ready"] for step in self.steps], default=0.0)
        self.port.replaying = self.simulated or not self.deps.effects

    # --- effects, all through the port

    def effect(self, name, key, *args, failures=()):
        def run():  # a recorded result is served before this is ever reached
            if name not in self.actions:
                raise Blocked(f"« {name} » n'est pas branché sur ce rejeu.")
            return self.actions[name](*args)

        return self.port.call(name, key, run, failures)

    def lookup(self, number):
        try:
            return self.effect("lookup", number, number)
        except Blocked:
            return None

    def is_private(self, repo):
        return self.effect("is_private", repo, repo)

    def publish(self, title, body, repo):
        return self.effect("publish", [repo, title], title, body, repo, failures=(graphs.Uncertain,))

    def draft(self, entry_id, instruction, previous):
        return self.effect("draft", [entry_id, instruction, len(previous)], entry_id, instruction, previous)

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
        return [{**turn, "index": i, "text": self.edits.get(i, turn["text"]), "edited": i in self.edits} for i, turn in enumerate(self.turn_list)]

    def heard(self, turn):
        """A turn reached the transcript; it is shown at once, whenever its chunk gets analysed."""
        self.emit("turn", turn=turn)
        self.turn_list.append(turn)

    def feed(self, chunk):
        """Run the meeting graph over a chunk, then open a thread for each entry it raised."""
        span = [chunk["turns"][0]["start"], chunk["turns"][-1]["end"]]
        with self.lock:
            self.info["working"] = span  # the dashboard's processing track shows it while the model thinks
            self.analysing += 1
            try:
                values = self.meeting.invoke({"chunk": chunk}, MEETING_THREAD)
            except Exception:
                if not self.rebuilding:
                    self.info["failed"] = self.info.get("failed", []) + [span]
                raise
            finally:
                self.info["working"] = None
                self.analysing -= 1
            # written once analysed, at the moment its result shows: replaying it gives the same moment back
            self.emit("chunk", values["ready"], chunk=chunk)
            step = {
                "first_start": chunk["turns"][0]["start"], "last_end": chunk["turns"][-1]["end"], "through": chunk["through"],
                "seconds": values["seconds"], "ready": values["ready"], "call": values.get("call"),
                "touched": values["touched"], "outcomes": values["outcomes"], "topic": subsection(values, chunk),
            }  # fmt: skip
            for outcome in values["outcomes"]:
                self.emit("operation", values["ready"], call=values.get("call"), **outcome)
            self.steps.append(step)
        self.open_entries()
        if self.follow_drafts and self.recording:
            for entry_id in set(step["touched"]):
                threading.Thread(target=self.follow_draft, args=(entry_id,), daemon=True).start()
        return step

    def open_entries(self):
        for entry in self.values().get("entries", []):
            thread = entry_thread(entry["id"])
            if not self.entries.get_state(thread).values:
                self.entries.invoke({"entry_id": entry["id"], "status": "a_traiter"}, thread)
                if self.follow_drafts and self.recording and graphs.card_kind(entry["type"]):
                    self.in_background(lambda entry_id=entry["id"]: self.resume(entry_id, {"action": "preparer", "by": "auto"}))

    def in_background(self, job):
        """Run a job once nothing waits to be analysed: an analysis always goes before a draft or a summary."""
        if self.jobs is None:
            self.jobs = queue.Queue()
            threading.Thread(target=self.work_in_background, daemon=True).start()
        self.jobs.put(job)

    def work_in_background(self):
        while True:
            job = self.jobs.get()
            while self.analysing or self.waiting():
                time.sleep(0.5)
            try:
                job()
            except (ValueError, KeyError):
                pass  # someone acted on the card first
            finally:
                self.jobs.task_done()

    def change(self, edit):
        """Apply edit(entries, chapters) to the meeting state."""
        with self.lock:
            values = self.values()
            entries = [dict(entry) for entry in values.get("entries", [])]
            chapters = [dict(chapter) for chapter in values.get("chapters", [])]
            result = edit(entries, chapters)
            # written as the graph's last node, so that the edit schedules nothing
            self.meeting.update_state(MEETING_THREAD, {"entries": entries, "chapters": chapters}, as_node="chercher_references")
        return result

    def change_entry(self, entry_id, edit):
        return self.change(lambda entries, chapters: edit(next(entry for entry in entries if entry["id"] == entry_id)))

    # --- what a person does, from the page or by voice: one event each

    def act(self, kind, entry_id=None, **params):
        """The single entrance for a person's action. Raises ValueError or KeyError when it cannot apply."""
        if kind == "valider":  # an older log's review: it froze the entry and changed nothing else
            pos = self.position()
            self.emit("action", pos, kind=kind, entry=entry_id, params=params)
            self.content(entry_id)
            return self.freeze(entry_id, pos, params.get("text"), params.get("security"))
        if kind in GESTURES or kind in LEGACY:
            return self.resume(entry_id, {"action": LEGACY.get(kind, kind), **params})
        if kind == "resumer":
            return self.summarize(**params)
        return self.edit(kind, entry_id, **params)

    def allowed(self, entry_id):
        """The gestures a card accepts now."""
        state = self.entries.get_state(entry_thread(entry_id))
        if entry_id in self.busy or not state.next:
            return ()
        return graphs.gestures(graphs.card_kind(self.content(entry_id)["type"]), state.values.get("status"), bool(state.values.get("draft")))

    def resume(self, entry_id, payload):
        thread = entry_thread(entry_id)
        payload = {**payload, "action": LEGACY.get(payload["action"], payload["action"])}
        with self.busy_lock:
            if payload["action"] not in self.allowed(entry_id) and not (payload["action"] == "creer" and payload.get("draft") and "editer" in self.allowed(entry_id)):
                raise ValueError(f"Entry {entry_id} does not accept {payload['action']} now.")
            self.busy.add(entry_id)
        try:
            pos = self.position()
            self.emit("action", pos, kind=payload["action"], entry=entry_id, params={k: v for k, v in payload.items() if k != "action"})
            self.depth += 1
            if payload["action"] in TAKEN:
                self.freeze(entry_id, pos, payload.get("text"), payload.get("security"))
            values = self.entries.invoke(Command(resume=payload), thread)
            if values.get("draft") and self.recording:  # the log is the truth; the file is its readable copy
                self.drafts_dir.mkdir(parents=True, exist_ok=True)
                (self.drafts_dir / f"{entry_id}.md").write_text(values["draft"])
        finally:
            self.depth -= 1
            self.busy.discard(entry_id)
        return self.entry(entry_id)

    def freeze(self, entry_id, pos, text=None, security=None):
        """A human took this entry: from now on the model may only suggest changes to it."""

        def edit(entry):
            entry["frozen"] = True
            if security is not None:
                entry["security"] = bool(security)
            if text and text.strip() and text.strip() != entry["text"]:
                entry["text"] = text.strip()
                entry["versions"] = entry["versions"] + [{"text": entry["text"], "at": entry["at"], "pos": pos, "by": "personne", "why": "corrigé à la main"}]

        self.change_entry(entry_id, edit)

    def follow_draft(self, entry_id):
        """The entry gained context: its draft is written again, unless a person already edited it."""
        state = self.entries.get_state(entry_thread(entry_id))
        if state.values.get("draft") and not state.values.get("draft_edited") and state.values.get("status") == "brouillon":
            try:
                self.resume(entry_id, {"action": "reprendre", "instruction": "Intègre le contexte ajouté à l'entrée depuis ce brouillon.", "by": "suivi"})
            except ValueError:
                pass  # someone clicked first

    def edit(self, kind, entry_id=None, **params):
        with self.lock:
            pos = self.position()
            self.emit("action", pos, kind=kind, entry=entry_id, params=params)
            self.depth += 1
            try:
                result = self.apply_edit(kind, entry_id, pos, **params)
            finally:
                self.depth -= 1
        if self.follow_drafts and self.recording and kind in ("rattacher", "note", "lien"):
            threading.Thread(target=self.follow_draft, args=(entry_id,), daemon=True).start()
        return result

    def apply_edit(self, kind, entry_id, pos, **params):
        turns = self.turns()

        def passage(index):
            turn = turns[int(index)]
            return {"at": turn["start"], "speaker": turn["speaker"], "text": turn["text"][:400], "found": True, "by": "personne"}

        if kind == "corriger_tour":
            before = turns[int(params["index"])]["text"]
            self.edits[int(params["index"])] = params["text"]
            return {"before": before, "after": params["text"]}
        if kind == "rattacher":
            return self.change_entry(entry_id, lambda e: e.update(passages=e["passages"] + [passage(params["index"])]))
        if kind == "detacher":
            return self.change_entry(entry_id, lambda e: e.update(passages=[p for i, p in enumerate(e["passages"]) if i != int(params["passage"])]))
        if kind in ("note", "lien", "capture"):
            self.content(entry_id)  # an unknown entry must fail before the clipboard or the screen is read
            value = params.get("value") or (self.effect("clipboard", entry_id) if kind == "lien" else self.effect("capture", entry_id, entry_id) if kind == "capture" else "")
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
                    entry["versions"] = entry["versions"] + [{"text": proposal["text"], "at": proposal["passage"]["at"], "pos": pos, "by": "analyse", "why": proposal["why"]}]
                    entry["passages"] = entry["passages"] + [proposal["passage"]]

            return self.change_entry(entry_id, settle)
        if kind == "renommer_chapitre":
            return self.change(lambda entries, chapters: next(c for c in chapters if c["id"] == params["chapter"]).update(title=params["title"].strip()))
        if kind == "couper_chapitre":
            return self.change(lambda entries, chapters: split_chapter(entries, chapters, float(params["at"]), params.get("title", "")))
        if kind == "fusionner_chapitre":
            return self.change(lambda entries, chapters: merge_chapter(entries, chapters, params["chapter"]))
        raise KeyError(kind)

    # --- the summary: never during the analysis, only when asked or once the meeting is over

    def summarize(self, by="personne"):
        """One model call over the whole meeting. Asked from the page, it waits for the analysis (see in_background)."""
        pos = self.position()
        self.emit("action", pos, kind="resumer", entry=None, params={"by": by})
        values = self.values()
        user = graphs.summary_input(values.get("chapters", []), self.turns(), values.get("entries", []), self.deps.glossary, self.deps.names())
        self.info["summarizing"] = True
        try:
            answer, seconds, call = self.calls.call("resumer", self.setting, user, graphs.SUMMARY_SCHEMA, prompt=self.setting.summary_prompt)
        finally:
            self.info["summarizing"] = False
        self.recap = {"text": answer["resume"].strip(), "pos": pos, "by": by, "call": call, "seconds": seconds}
        return self.recap

    # --- voices: a name, or two voices found to be one; facts of the log, read back by speakers.names

    def name_speaker(self, speaker, name):
        if not name.strip():
            raise ValueError("A name cannot be empty.")
        return self.emit("speaker_named", speaker=speakers.speaker_id(speaker), name=name.strip(), by="personne")

    def merge_speakers(self, gone, kept):
        gone, kept = speakers.speaker_id(gone), speakers.speaker_id(kept)
        if gone == kept:
            raise ValueError("A voice cannot be merged into itself.")
        return self.emit("speakers_merged", **{"from": gone, "into": kept, "by": "personne"})

    # --- spoken orders

    def command(self, text, at, speaker=None):
        """Have the graph interpret a spoken order, then do what a click would have done. Anyone may give one."""
        with self.lock:
            self.emit("order", text=text, said_at=at, speaker=speaker)
            self.depth += 1
            try:
                understood = self.meeting.invoke({"chunk": {"command": text, "at": at, "turns": [], "through": self.turns_done}}, MEETING_THREAD)["understood"]
                entry_id = f"e{understood['entree']}" if understood["entree"] else None
                self.info["voice"] = {**understood, "done": "Compris, en cours…"}  # shown before anything is done
                try:
                    understood["done"] = self.execute(understood["commande"], entry_id, understood["texte"], at)
                except (ValueError, KeyError, StopIteration, Blocked) as error:
                    understood["done"] = f"Impossible : {error}"
                self.emit("understood", **understood)
            finally:
                self.depth -= 1
        self.info["voice"] = understood
        self.orders.append(understood)
        return understood

    def execute(self, command, entry_id, text, at):
        if command == "nouveau_sujet":
            self.edit("couper_chapitre", at=at, title=text)
            return "Nouveau sujet ouvert."
        if command == "inconnue" or not entry_id:
            return "Ordre non compris : rien n'a été fait."
        number = entry_id[1:]
        # nothing leaves the machine by voice: creating an issue or opening a mail stays a click
        if command == "valider":
            self.act("valider", entry_id)
            return f"Entrée {number} retenue : elle attend dans la pile."
        if command == "ecarter":
            self.resume(entry_id, {"action": "pas_utile"})
            return f"Entrée {number} marquée pas utile."
        if command == "preparer_issue":
            self.resume(entry_id, {"action": "reprendre" if self.entry(entry_id).get("draft") else "preparer"})
            return f"Brouillon préparé pour l'entrée {number}."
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
        content = self.content(entry_id)
        return {**state.values, "entry": content, "kind": graphs.card_kind(content["type"]), "waiting": waiting[0] if waiting else None,
                "busy": entry_id in self.busy, "gestures": list(self.allowed(entry_id))}  # fmt: skip

    def snapshot(self):
        """Everything the dashboard and the reports show."""
        values = self.values()
        clicks = {}
        for event in self.log.of("action"):
            if event.get("entry"):
                clicks.setdefault(event["entry"], []).append({"pos": event["pos"], "kind": event["kind"]})
        for event in self.log.of("understood"):  # a decision given by voice counts as one made by a click
            if event["commande"] in ("valider", "ecarter") and event["entree"] and not event["done"].startswith("Impossible"):
                clicks.setdefault(f"e{event['entree']}", []).append({"pos": event["pos"], "kind": LEGACY.get(event["commande"], event["commande"])})
        for made in clicks.values():
            made.sort(key=lambda click: click["pos"])
        entries = [{**self.entry(entry["id"]), "clicks": clicks.get(entry["id"], [])} for entry in values.get("entries", [])]
        return {
            "summary": values.get("summary", ""),
            "recap": self.recap,
            "chapters": values.get("chapters", []),
            "entries": entries,
            "references": values.get("references", []),
            "turns": self.turns(),
            "steps": self.steps,
            "info": self.info,
            "speakers": speakers.names(self.log.events),
            "header": self.log.header(),
        }

    def close(self):
        pass


def subsection(values, chunk):
    """What the model called this chunk's subject, and whether its change of subject opened a chapter.
    Read from the call's answer: a log recorded before this existed gets it back when it is reread."""
    topic, chapters = values.get("topic") or {}, values.get("chapters") or []
    cut = bool(chapters) and abs(chapters[-1]["start"] - chunk["turns"][0]["start"]) < 0.001
    return {"title": (topic.get("titre") or "").strip(), "change": bool(topic.get("change")), "cut": cut}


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
