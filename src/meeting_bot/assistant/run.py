"""One run of the graphs over one meeting, driven by its event log.

Every change goes through an event: it is written to the log, then applied. Opening a run replays its
log through the same code, with the model and the effects answered from the log: nothing else is stored.
"""
import hashlib
import queue
import threading
import time
from dataclasses import asdict, dataclass
from datetime import date
from typing import Callable

from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from .. import config, speakers
from . import events, graphs, requete
from .log import Blocked, EventLog, ModelCalls, Port

MEETING_THREAD = {"configurable": {"thread_id": "reunion"}}
COMPLETE_SECONDS = 45  # « complète avec ce que je viens de dire » : how far back that reaches
QUESTION_TURNS = 6  # the last turns a question to the base is read with
LOG_NAME = "journal.jsonl"
GESTURES = graphs.GESTURES
LEGACY = {"ecarter": "pas_utile"}  # what older logs called a gesture of today; « valider » only froze the entry
TAKEN = ("editer", "creer", "mail_ouvert", "garder", "pas_utile")  # a person took the card: the model no longer touches it
INNER = ("model_call", "effect", "operation", "understood", "seuil_chiffre")  # written even inside an event already written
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
    number_threshold: Callable | None = None  # the confidence a « chiffre » needs now


def entry_thread(entry_id):
    return {"configurable": {"thread_id": f"entree-{entry_id}"}}


class Run:
    """actions: lookup, draft, publish, clipboard, base — what the port may run when live (base: a requete.Database)."""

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
        self.info, self.turn_list, self.steps = {}, [], []
        self.recap = None  # the summary asked for, or written at the end of the meeting
        self.calls = ModelCalls(self.emit, self.log.of("model_call"), borrowed=known_calls, **({"chat": chat} if chat else {}))
        self.port = Port(self.emit, self.log.of("effect"))
        # a reprocessing asks the base again, read only: a question reworded is another query. A rebuild never asks
        self.port.may_run = ("base_dev",)
        glossary = config.GLOSSARY.read_text() if config.GLOSSARY.is_file() else ""
        self.deps = Deps(
            calls=self.calls, setting=setting, glossary=glossary, effects=effects, entry=self.content, ready=self.ready,
            lookup=self.lookup if "lookup" in actions else None, draft=self.draft, publish=self.publish,
            names=lambda: speakers.names(self.log.events), number_threshold=self.number_threshold,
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
            self.replayed_pos, self.replayed_n = event["pos"], event["n"]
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
        """Turns heard so far, each with its index."""
        return [{**turn, "index": i} for i, turn in enumerate(self.turn_list)]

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
            finally:
                self.info["working"] = None
                self.analysing -= 1
            # written once analysed, at the moment its result shows: replaying it gives the same moment back
            self.emit("chunk", values["ready"], chunk=chunk)
            step = {
                "first_start": chunk["turns"][0]["start"], "last_end": chunk["turns"][-1]["end"], "through": chunk["through"],
                "seconds": values["seconds"], "ready": values["ready"], "call": values.get("call"),
                "touched": values["touched"], "outcomes": values["outcomes"],
            }  # fmt: skip
            for outcome in values["outcomes"]:
                # the card's kind is not the event's: renamed, or it would overwrite the event type
                self.emit("operation", values["ready"], call=values.get("call"), **{("type_entree" if k == "type" else k): v for k, v in outcome.items()})
                if outcome.get("type") == "chiffre" and outcome["op"] == "creer":
                    self.emit("chiffre_detecte", values["ready"], entree=outcome["entry"], forme=outcome["forme"], confiance=outcome["confidence"], texte=outcome["text"])
                    self.emit("chiffre_route", values["ready"], entree=outcome["entry"], envoye=outcome["applied"], motif=None if outcome["applied"] else outcome["reason"])
            self.steps.append(step)
        self.open_entries()
        for outcome in values["outcomes"]:  # off the analysis' path: the next chunk never waits for a number
            if outcome.get("type") == "chiffre" and outcome["op"] == "creer" and outcome["applied"] and self.recording and not self.rebuilding:
                entry = self.content(outcome["entry"])
                self.in_background(lambda entry_id=entry["id"], at=entry["at"]: self.look_up(entry_id, at))
        if self.follow_drafts and self.recording:
            for entry_id in set(step["touched"]):
                threading.Thread(target=self.follow_draft, args=(entry_id,), daemon=True).start()
        return step

    def open_entries(self):
        for entry in self.values().get("entries", []):
            thread = entry_thread(entry["id"])
            if not self.entries.get_state(thread).values:
                self.entries.invoke({"entry_id": entry["id"], "status": "a_traiter"}, thread)
                if self.follow_drafts and self.recording and graphs.card_kind(entry["type"]) in graphs.DRAFTED:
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
            return self.freeze(entry_id, pos, params.get("text"))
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
        content = self.content(entry_id)
        if content["type"] == "chiffre" and not content.get("reponse"):
            return ()  # still looking it up
        return graphs.gestures(graphs.card_kind(content["type"]), state.values.get("status"), bool(state.values.get("draft")))

    def resume(self, entry_id, payload):
        thread = entry_thread(entry_id)
        payload = {**payload, "action": LEGACY.get(payload["action"], payload["action"])}
        with self.busy_lock:
            if payload["action"] not in self.allowed(entry_id) and not (payload["action"] == "creer" and payload.get("draft") and "editer" in self.allowed(entry_id)):
                raise ValueError(f"Entry {entry_id} does not accept {payload['action']} now.")
            self.busy.add(entry_id)
        try:
            pos = self.position()
            before = self.number_threshold() if payload["action"] == "pas_utile" else None
            self.emit("action", pos, kind=payload["action"], entry=entry_id, params={k: v for k, v in payload.items() if k != "action"})
            self.depth += 1
            if payload["action"] in TAKEN:
                self.freeze(entry_id, pos, payload.get("text"))
            values = self.entries.invoke(Command(resume=payload), thread)
            if before is not None and self.number_threshold() > before:  # shown in the Journal
                self.emit("seuil_chiffre", pos, seuil=round(self.number_threshold(), 2), raison="deux chiffres de suite marqués pas utiles")
            if values.get("draft") and self.recording:  # the log is the truth; the file is its readable copy
                self.drafts_dir.mkdir(parents=True, exist_ok=True)
                (self.drafts_dir / f"{entry_id}.md").write_text(values["draft"])
        finally:
            self.depth -= 1
            self.busy.discard(entry_id)
        return self.entry(entry_id)

    def freeze(self, entry_id, pos, text=None):
        """A person took this card: from now on the model no longer touches it."""

        def edit(entry):
            entry["frozen"] = True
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

        if kind == "rattacher":
            return self.change_entry(entry_id, lambda e: e.update(passages=e["passages"] + [passage(params["index"])]))
        if kind in ("note", "lien"):
            self.content(entry_id)  # an unknown entry must fail before the clipboard is read
            value = params.get("value") or (self.effect("clipboard", entry_id) if kind == "lien" else "")
            if not value:
                raise ValueError("Nothing to attach.")
            return self.change_entry(entry_id, lambda e: e.update(attachments=e["attachments"] + [{"kind": kind, "value": value}]))
        if kind == "couper_chapitre":
            return self.change(lambda entries, chapters: split_chapter(entries, chapters, float(params["at"]), params.get("title", "")))
        if kind == "demander":
            return self.change(lambda entries, chapters: new_question(entries, chapters, turns, params["question"], float(params["at"]), pos))
        if kind == "reponse":  # what the base answered, kept in the log: a rebuild or the film never asks again
            return self.change_entry(entry_id, lambda e: e.update(reponse=params["answer"]))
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
        return understood

    def execute(self, command, entry_id, text, at):
        if command == "nouveau_sujet":
            self.edit("couper_chapitre", at=at, title=text)
            return "Nouveau sujet ouvert."
        if command == "interroger_base":
            if not text.strip():
                raise ValueError("aucune question entendue")
            entry_id = self.ask_base(text, at)
            return f"Question posée à la base : carte {entry_id[1:]}."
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
        if command == "capturer_ecran":  # still understood by commande-v1; screenshots are no longer kept
            return "Les captures d'écran ne sont plus gérées : rien n'a été fait."
        raise KeyError(command)

    # --- the base: a number asked by voice, looked up in the background

    def ask_base(self, question, at):
        """A « chiffre » card at once, looking its number up; the node answers later, off the analysis' path."""
        entry_id = self.edit("demander", question=question.strip(), at=at)
        self.open_entries()
        if self.recording and not self.rebuilding:
            self.in_background(lambda: self.look_up(entry_id, at))
        return entry_id

    def number_threshold(self):
        """The confidence a « chiffre » needs: it climbs each time two number cards in a row are marked not useful."""
        threshold, refused = getattr(self.setting, "min_confidence_chiffre", 0.7), 0
        # a rebuild reads the log up to the event it replays: the threshold is the one the meeting had then
        until = self.replayed_n if self.rebuilding else float("inf")
        for event in self.log.of("action"):
            if event["n"] >= until:
                break
            entry = event.get("entry")
            if event["kind"] not in ("pas_utile", "garder") or not entry:
                continue
            try:
                if self.content(entry)["type"] != "chiffre":
                    continue
            except StopIteration:
                continue
            refused = refused + 1 if event["kind"] == "pas_utile" else 0
            if refused == 2:
                threshold, refused = threshold + getattr(self.setting, "chiffre_raise", 0.1), 0
        return threshold

    def look_up(self, entry_id, at):
        entry = self.content(entry_id)
        values = self.values()
        chapter = next((c for c in values.get("chapters", []) if c["id"] == entry["chapter"]), None)
        names = self.deps.names()
        recent = [t for t in self.turns() if t["start"] < at][-QUESTION_TURNS:]
        contexte = "\n".join(
            ([f"Sujet en cours : {chapter['title']}"] if chapter else [])
            + (["Derniers échanges :"] + [f"- {speakers.label(t['speaker'], names)} : {t['text']}" for t in recent] if recent else [])
        )
        copy_end = date.fromisoformat(config.DB_COPY_END) if config.DB_COPY_END else None
        try:
            answer = asdict(requete.interroger(entry["text"], contexte, calls=self.calls, setting=requete.load_setting(config.QUERY_SETTING),
                                               port=self.port, db=self.actions.get("base"), copy_end=copy_end))  # fmt: skip
        except Exception as error:  # Blocked in a replay, Ollama gone: the card says so, and makes up nothing
            answer = asdict(requete.Answer("sans_reponse", entry["text"], raison=str(error)))
        answer["copie"] = config.DB_COPY_END
        if answer["etat"] == "chiffre":
            answer["avertissement"] = requete.beyond_copy(answer["sql"], copy_end, date.today())
        self.edit("reponse", entry_id, answer=answer, by="auto")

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
        if self.clock:  # live: the playhead is now, not the end of the last turn
            self.info["position"] = self.position()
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


def new_question(entries, chapters, turns, question, at, pos):
    """A « chiffre » card for a question asked by voice, in the chapter it was asked in. Its id is returned.
    The model never touches it: it is born taken."""
    chapter = next((c for c in reversed(chapters) if c["start"] <= at), chapters[0] if chapters else None)
    said = [t for t in turns if t["start"] <= at][-1:]
    passages = [{"at": t["start"], "speaker": t["speaker"], "text": t["text"][:400], "found": True, "by": "voix"} for t in said]
    entry = {
        "id": f"e{len(entries) + 1}", "chapter": chapter["id"] if chapter else "c1", "type": "chiffre", "text": question,
        "confidence": 1.0, "at": at, "born": pos, "state": "ouverte", "frozen": True, "passages": passages, "attachments": [],
        "due": "", "versions": [{"text": question, "at": at, "pos": pos, "by": "voix", "why": "question dictée"}],
    }  # fmt: skip
    entries.append(entry)
    return entry["id"]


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
