"""The stages between the sound and the state, shared by the live meeting and by every reprocessing.

Sound → utterances → turns → chunks → operations → state. Each stage only looks at meeting time, never at the
clock on the wall, so that replaying the same sound at full speed gives the same turns and the same chunks.
"""
import json
import queue
import statistics
import threading

from .. import config, diarize, live, speakers
from . import events, graphs
from .run import DEFERRED, LOG_NAME, Run

TURN_IDLE_SECONDS = 3  # a turn nobody adds to for this long is over
CHUNK_IDLE_SECONDS = 60  # a chunk is analysed after this long even if it is still small
LABELS = {"decision": "Décisions", "action": "Actions", "question": "Questions", "ticket": "Sujets de ticket", "issue": "Issues", "mail": "Mails"}
ONE = {"decision": "Décision", "action": "Action", "question": "Question", "ticket": "Sujet de ticket", "issue": "Issue", "mail": "Mail"}
STATES = {"ouverte": "", "fermee": " — fermée", "fusionnee": " — fusionnée", "retiree": " — retirée"}
LIKELY_DUPLICATE_RATIO = 0.6
NEAR_SECONDS = 45


class Feeder:
    """Turns in, chunks and spoken orders out."""

    def __init__(self, run, on_chunk, on_order):
        self.run, self.on_chunk, self.on_order = run, on_chunk, on_order
        self.chunker = events.Chunker(run.setting)
        self.done, self.already_heard, self.seen = run.turns_done, len(run.turn_list), 0

    def turn(self, turn):
        index, self.seen = self.seen, self.seen + 1
        pending = self.chunker.pending
        if pending and turn.start - pending[-1].end > CHUNK_IDLE_SECONDS:
            self.flush()  # nobody spoke for a while: what was said is analysed without waiting for a full chunk
        if index >= self.already_heard:
            self.run.heard(vars(turn))
        found = events.split_order(turn, config.WAKE_WORD)
        if found:
            # the order is not meeting content, what came before it in the turn is: it is analysed first,
            # so that the order can name what it raised
            before, order = found
            if before:
                for chunk in self.chunker.add(events.Turn(turn.start, turn.end, turn.speaker, before)):
                    self.emit(chunk)
                self.flush()
            else:
                self.flush()
                self.chunker.seen += 1
            if index >= self.done:
                self.on_order(order, turn.start, turn.speaker)
            return
        for chunk in self.chunker.add(turn):
            self.emit(chunk)

    def flush(self):
        self.emit(self.chunker.flush())

    def emit(self, chunk):
        if chunk and chunk["through"] > self.done:  # anything up to `done` was analysed before an interruption
            self.on_chunk(chunk)


class Pipeline:
    """Utterances in, turns and chunks out, paced by how far the sound has been transcribed."""

    def __init__(self, run, on_chunk, on_order):
        self.run = run
        self.feeder = Feeder(run, on_chunk, on_order)
        self.merger = events.TurnMerger()
        self.logged, self.seen = len(run.log.of("utterance")), 0

    def utterance(self, line):
        self.seen += 1
        # the track is kept for the capture's sake; everything downstream reads the speaker
        speaker = getattr(line, "voice", None) or speakers.of_track(line.speaker)
        if self.seen > self.logged:  # after a restart the capture is transcribed again from its start
            self.run.emit("utterance", line.end, start=line.start, end=line.end, track=line.speaker, speaker=speaker, text=line.text,
                          diarization_ms=getattr(line, "diarized_ms", 0.0))  # fmt: skip
        closed = self.merger.add(events.Turn(line.start, line.end, speaker["id"], line.text, speaker["confidence"]))
        if closed:
            self.feeder.turn(closed)

    def frontier(self, seconds):
        """Everything before `seconds` has been transcribed: close what has been waiting long enough."""
        self.run.info["transcribed_until"] = seconds
        if self.merger.current and seconds - self.merger.current.end > TURN_IDLE_SECONDS:
            self.feeder.turn(self.merger.flush())
        pending = self.feeder.chunker.pending
        if pending and seconds - pending[-1].end > CHUNK_IDLE_SECONDS:
            self.feeder.flush()

    def finish(self):
        last = self.merger.flush()
        if last:
            self.feeder.turn(last)
        self.feeder.flush()


def track_frontier(tracks):
    return min(track.offset + len(track.buffer) / config.SAMPLE_RATE for track in tracks)


class Clicks:
    """The person's actions of another run, played into this one when it reaches their moment."""

    def __init__(self, run, source_events):
        self.run = run
        self.waiting = [event for event in source_events if event["type"] == "action" and event["params"].get("by") not in DEFERRED]
        self.orphans = 0

    def until(self, pos):
        while self.waiting and self.waiting[0]["pos"] <= pos:
            event = self.waiting.pop(0)
            self.run.cursor = event["pos"]
            try:
                self.run.act(event["kind"], event.get("entry"), **event["params"])
            except Exception:
                self.orphans += 1  # its entry does not exist in this run, or is not waiting for that
            finally:
                self.run.cursor = None
        self.run.info["orphan_clicks"] = self.orphans


def process_turns(run, turns, clicks=None):
    """Feed already transcribed turns to the graph, as fast as the model goes."""
    def chunk(c):
        step = run.feed(c)
        if clicks:
            clicks.until(step["ready"])

    for turn in turns[len(run.turn_list) :]:  # the transcript exists already: all of it is there at once
        run.cursor = turn.end
        run.heard(vars(turn))
    run.cursor = None
    run.info["transcribed_until"] = turns[-1].end if turns else 0.0
    feeder = Feeder(run, chunk, run.command)
    for turn in turns:
        feeder.turn(turn)
    feeder.flush()
    finish(run, clicks)


def process_audio(run, meeting_dir, model, clicks=None):
    """Transcribe the kept sound segment by segment, through the code the live meeting uses.

    The transcription runs ahead; the analysis follows in its own thread, one chunk after the other.
    """
    items, failure = queue.Queue(), []

    def analyse():
        while True:
            kind, *args = items.get()
            try:
                if kind == "chunk":
                    step = run.feed(*args)
                    if clicks:
                        clicks.until(step["ready"])
                elif kind == "order":
                    run.command(*args)
            except Exception as error:
                failure.append(error)
            finally:
                items.task_done()

    threading.Thread(target=analyse, daemon=True).start()
    pipeline = Pipeline(run, lambda chunk: items.put(("chunk", chunk)), lambda *order: items.put(("order", *order)))
    diarizer = diarize.Diarizer()  # the same voices as live: the same sound, fed segment by segment
    live.follow(meeting_dir, model, lambda: False, pipeline.utterance, poll_seconds=0, tick=lambda tracks: pipeline.frontier(track_frontier(tracks)), diarizer=diarizer)
    pipeline.finish()
    items.join()
    if failure:
        raise failure[0]
    finish(run, clicks)


def finish(run, clicks):
    if clicks:
        clicks.until(float("inf"))
    if not run.info.get("finished"):
        run.emit("meeting", done=True)  # a later viewing knows there is nothing left to compute
    run.info["finished"] = True


def source_log(meeting_dir):
    return meeting_dir / "assistant" / LOG_NAME


def read_events(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []


def reconstruct(meeting_dir, setting):
    """A log for a meeting recorded before there was one: its turns, with estimated times, and nothing else."""
    if source_log(meeting_dir).is_file():
        return False
    turns = events.parse_transcript(meeting_dir / "transcript.md")
    run = Run(meeting_dir / "assistant", setting, header={"reconstructed": True, "name": meeting_dir.name})
    for turn in turns:
        run.cursor = turn.end
        run.heard(vars(turn))
    run.cursor = None
    return True


def source_turns(source):
    """The turns of a log, read the way today's code names speakers, however old the log."""
    return [events.turn_of(event["turn"]) for event in source if event["type"] == "turn"]


def reprocess_dir(meeting_dir, setting, stage):
    return meeting_dir / "replays" / f"{setting.name}-{stage}"


def reprocess(meeting_dir, setting, stage="analyse", model=None, **run_options):
    """Recompute from a stage down, in a log of its own. `analyse` reuses the recorded turns; `transcription` goes back to the sound."""
    source = read_events(source_log(meeting_dir))
    header = {"source": str(source_log(meeting_dir)), "from": stage, "name": meeting_dir.name, "reconstructed": stage == "analyse" and bool(source and source[0].get("reconstructed"))}
    run = Run(reprocess_dir(meeting_dir, setting, stage), setting, simulated=True, header=header, **run_options)
    clicks = Clicks(run, source)
    if stage == "transcription":
        process_audio(run, meeting_dir, model, clicks)
    else:
        process_turns(run, source_turns(source), clicks)
    return run


# --- measures


def lags(steps):
    """Seconds between the end of a chunk and the moment its analysis showed."""
    return [step["ready"] - step["last_end"] for step in steps]


def likely_duplicates(entries):
    """Pairs of open entries of one chapter that say nearly the same thing: the model created instead of refining."""
    alive = [e for e in entries if e["state"] == "ouverte"]
    return [
        (a["id"], b["id"]) for i, a in enumerate(alive) for b in alive[i + 1 :]
        if a["chapter"] == b["chapter"] and graphs.ratio(a["text"], b["text"]) >= LIKELY_DUPLICATE_RATIO
    ]  # fmt: skip


def measures(snapshot):
    steps = snapshot["steps"]
    entries = [item["entry"] for item in snapshot["entries"]]
    seconds = [step["seconds"] for step in steps] or [0.0]
    late = lags(steps) or [0.0]
    delays = [entry["born"] - entry["at"] for entry in entries] or [0.0]
    passages = [p for entry in entries for p in entry["passages"] if p.get("by") != "personne"]
    outcomes = [outcome for step in steps for outcome in step["outcomes"]]
    duration = snapshot["turns"][-1]["end"] if snapshot["turns"] else 0.0
    return {
        "chunks": len(steps), "turns": len(snapshot["turns"]), "chapters": len(snapshot["chapters"]), "duration": duration,
        "entries": len(entries), "open": sum(e["state"] == "ouverte" for e in entries),
        **{kind: sum(e["type"] == kind and e["state"] == "ouverte" for e in entries) for kind in graphs.ALL_TYPES},
        "refined": sum(len(e["versions"]) > 1 for e in entries), "refinements": sum(len(e["versions"]) - 1 for e in entries),
        "closed": sum(e["state"] == "fermee" for e in entries), "merged": sum(e["state"] == "fusionnee" for e in entries),
        "removed": sum(e["state"] == "retiree" for e in entries), "duplicates": len(likely_duplicates(entries)),
        "passages": len(passages), "passages_found": sum(p["found"] for p in passages),
        "refused": sum(not outcome["applied"] for outcome in outcomes), "asked": len(outcomes),
        "analysis_median": statistics.median(seconds), "analysis_max": max(seconds), "analysis_total": sum(seconds),
        "lag_median": statistics.median(late), "lag_max": max(late),
        "delay_median": statistics.median(delays), "delay_max": max(delays),
        # the listening speed up to which the analysis keeps up: meeting time over model time
        "sustainable_speed": duration / sum(seconds) if sum(seconds) else 0.0,
        "orphan_clicks": snapshot["info"].get("orphan_clicks", 0),
    }  # fmt: skip


def report(snapshot, setting, name):
    m = measures(snapshot)
    entries = [item["entry"] for item in snapshot["entries"]]
    header = snapshot["header"]
    lines = [
        f"# Retraitement — {name}",
        "",
        f"Réglage `{setting.name}` : prompt `{setting.prompt}`, modèle `{setting.model}`, "
        f"morceaux de {setting.chunk_turns} tours ou {setting.chunk_chars} caractères. Repris depuis : {header.get('from', 'le direct')}.",
        *(["", "Journal reconstruit depuis le transcript : les heures sont estimées, les délais ne sont pas des mesures."] if header.get("reconstructed") else []),
        "",
        f"- {m['turns']} tours de parole, {m['chunks']} morceaux, {m['chapters']} chapitres.",
        f"- {m['entries']} entrées créées, dont {m['open']} encore ouvertes à la fin : "
        + ", ".join(f"{m[kind]} {LABELS[kind].lower()}" for kind in (setting.types or graphs.TYPES)) + ".",
        f"- {m['refined']} entrées précisées au moins une fois ({m['refinements']} précisions), {m['closed']} questions fermées, "
        f"{m['merged']} fusionnées, {m['removed']} retirées. {m['refused']} opérations refusées sur {m['asked']} demandées.",
        f"- Doublons probables (deux entrées ouvertes proches dans un même chapitre) : {m['duplicates']}.",
        f"- Passages cités retrouvés dans le transcript : {m['passages_found']} sur {m['passages']}.",
        f"- Analyse d'un morceau : {m['analysis_median']:.1f} s en médiane, {m['analysis_max']:.1f} s au plus.",
        f"- Délai entre une phrase et l'apparition de son entrée : {m['delay_median']:.0f} s en médiane, {m['delay_max']:.0f} s au plus.",
        f"- Vitesse d'écoute soutenable : ×{m['sustainable_speed']:.1f} (au-delà, l'analyse prend du retard sur le son).",
        *([f"- Clics de la personne rejoués sans cible dans ce retraitement : {m['orphan_clicks']}."] if m["orphan_clicks"] else []),
    ]
    for chapter in snapshot["chapters"]:
        end = graphs.stamp(chapter["end"]) if chapter["end"] is not None else "fin"
        lines += ["", f"## {chapter['title']} ({graphs.stamp(chapter['start'])} → {end})", ""]
        inside = [e for e in entries if e["chapter"] == chapter["id"]]
        for e in inside:
            flags = STATES[e["state"]] + (f" — {len(e['versions']) - 1} précision(s)" if len(e["versions"]) > 1 else "")
            lines.append(f"- {e['id'][1:]}. {ONE[e['type']]} : **{e['text']}** (confiance {e['confidence']:.2f}{flags})")
            if e.get("answer"):
                lines.append(f"  - Réponse : {e['answer']}")
            for p in e["passages"]:
                lines.append(f"  > [{graphs.stamp(p['at'])}] {speakers.label(p['speaker'], snapshot.get('speakers'))} : {p['text']}" + ("" if p["found"] else " (citation non retrouvée)"))
        if not inside:
            lines.append("Rien de relevé.")
    return "\n".join(lines) + "\n"


def write_report(run, name):
    path = run.directory / "rapport.md"
    path.write_text(report(run.snapshot(), run.setting, name))
    return path


def labels(snapshot):
    """What the person judged: cards they acted on (issue created, mail opened, or an older log's review), and those not useful."""
    reviewed = {e for item in snapshot["entries"] for e in [item["entry"]["id"]] if any(c["kind"] == "valider" for c in item.get("clicks", []))}
    kept = [item["entry"] for item in snapshot["entries"] if item["status"] in ("issue_creee", "mail_ouvert") or item["entry"]["id"] in reviewed and item["status"] != "pas_utile"]
    discarded = [item["entry"] for item in snapshot["entries"] if item["status"] == "pas_utile"]
    return kept, discarded


def alike(a, b):
    return (a["type"] == b["type"] and abs(a["at"] - b["at"]) <= NEAR_SECONDS) or graphs.ratio(a["text"], b["text"]) >= LIKELY_DUPLICATE_RATIO


def evaluate(reference, candidate):
    """Compare a reprocessing to the person's judgments on the original run."""
    kept, discarded = labels(reference)
    found = [item["entry"] for item in candidate["entries"] if item["entry"]["state"] in ("ouverte", "fermee")]
    return {
        "validated": len(kept), "validated_found": sum(any(alike(k, f) for f in found) for k in kept),
        "discarded": len(discarded), "discarded_again": sum(any(alike(d, f) for f in found) for d in discarded),
        "new": [f for f in found if not any(alike(f, other) for other in kept + discarded)],
        "missed": [k for k in kept if not any(alike(k, f) for f in found)],
    }


def evaluation(reference, candidate, name):
    result = evaluate(reference, candidate)
    lines = [
        f"# Évaluation — {name}",
        "",
        f"- Entrées validées par la personne retrouvées : {result['validated_found']} sur {result['validated']}.",
        f"- Entrées écartées par la personne reproposées : {result['discarded_again']} sur {result['discarded']}.",
        f"- Entrées nouvelles, que la personne n'a jamais vues : {len(result['new'])}.",
        *(["", "Aucune entrée n'a été validée ni écartée sur le journal d'origine : il n'y a pas de vérité terrain."] if not result["validated"] + result["discarded"] else []),
        "", "## Validées, non retrouvées", "",
        *([f"- {e['type']} [{graphs.stamp(e['at'])}] {e['text']}" for e in result["missed"]] or ["Aucune."]),
        "", "## Nouvelles", "",
        *([f"- {e['type']} [{graphs.stamp(e['at'])}] {e['text']}" for e in result["new"]] or ["Aucune."]),
    ]
    return "\n".join(lines) + "\n"
