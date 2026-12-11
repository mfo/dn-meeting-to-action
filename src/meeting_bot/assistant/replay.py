"""Replay a transcribed meeting through the graph, and report what it raised and how late it would have been."""
import statistics
import time

from .. import config
from . import events, graphs
from .run import Run

LABELS = {"decision": "Décisions", "action": "Actions", "question": "Questions", "ticket": "Sujets de ticket"}
ONE = {"decision": "Décision", "action": "Action", "question": "Question", "ticket": "Sujet de ticket"}
STATES = {"ouverte": "", "fermee": " — fermée", "fusionnee": " — fusionnée", "retiree": " — retirée"}
LIKELY_DUPLICATE_RATIO = 0.6


class Feeder:
    """Turns in, chunks and spoken orders out. Live and replay both go through it, so the graph sees the same units."""

    def __init__(self, run, on_chunk, on_order):
        self.run, self.on_chunk, self.on_order = run, on_chunk, on_order
        self.chunker = events.Chunker(run.deps.setting)
        self.done, self.already_heard, self.seen = run.turns_done, len(run.turns()), 0

    def turn(self, turn):
        index, self.seen = self.seen, self.seen + 1
        if index >= self.already_heard:
            self.run.heard(vars(turn))
        order = events.spoken_order(turn, config.WAKE_WORD)
        if order:
            # an order is not meeting content; what was said before it is analysed first, so that it can name it
            self.flush()
            self.chunker.seen += 1
            if index >= self.done:
                self.on_order(order, turn.start)
            return
        for chunk in self.chunker.add(turn):
            self.emit(chunk)

    def flush(self):
        self.emit(self.chunker.flush())

    def emit(self, chunk):
        if chunk and chunk["through"] > self.done:  # anything up to `done` was analysed before an interruption
            self.on_chunk(chunk)


def run_dir(meeting_dir, setting):
    return meeting_dir / "replays" / setting.name


def fresh_run(meeting_dir, setting):
    """A new run folder seeded with the setting's journal: the replay unfolds again without asking the model."""
    base = run_dir(meeting_dir, setting)
    target = base.with_name(f"{setting.name}-rejeu-{time.strftime('%H%M%S')}")
    target.mkdir(parents=True)
    if (base / "journal.sqlite").is_file():
        (target / "journal.sqlite").write_bytes((base / "journal.sqlite").read_bytes())
    return Run(target, setting, effects=False)


def wait(run, seconds):
    """Sleep `seconds` of meeting time at the speed set in the dashboard, which may change or pause meanwhile."""
    remaining = seconds
    while remaining > 0 or run.info.get("paused"):
        time.sleep(0.1)
        if not run.info.get("paused"):
            remaining -= 0.1 * run.info.get("speed", 1.0)


def replay(meeting_dir, setting, speed=0.0, run=None, **run_options):
    """Feed transcript.md to the graph. speed 0 goes as fast as the model; 1 keeps the meeting's pace."""
    turns = events.parse_transcript(meeting_dir / "transcript.md")
    run = run or Run(run_dir(meeting_dir, setting), setting, effects=False, **run_options)
    run.info.update(speed=speed, paused=False, duration=turns[-1].end if turns else 0.0)
    feeder = Feeder(run, run.feed, run.command)
    previous = None
    for index, turn in enumerate(turns):
        if speed and index >= feeder.already_heard and previous is not None:
            wait(run, turn.start - previous)
        previous = turn.start
        run.info["position"] = turn.start
        feeder.turn(turn)
    feeder.flush()
    run.info["finished"] = True
    return run


def lags(steps):
    """Seconds between the end of a chunk and the end of its analysis, had the meeting been live."""
    free_at, result = 0.0, []
    for step in steps:
        free_at = max(free_at, step["last_end"]) + step["seconds"]
        result.append(free_at - step["last_end"])
    return result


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
    passages = [p for entry in entries for p in entry["passages"] if p.get("by") != "moi"]
    operations = [operation for step in steps for operation in step["operations"]]
    return {
        "chunks": len(steps), "turns": len(snapshot["turns"]), "chapters": len(snapshot["chapters"]),
        "entries": len(entries), "open": sum(e["state"] == "ouverte" for e in entries),
        **{kind: sum(e["type"] == kind and e["state"] == "ouverte" for e in entries) for kind in graphs.TYPES},
        "refined": sum(len(e["versions"]) > 1 for e in entries), "refinements": sum(len(e["versions"]) - 1 for e in entries),
        "closed": sum(e["state"] == "fermee" for e in entries), "merged": sum(e["state"] == "fusionnee" for e in entries),
        "removed": sum(e["state"] == "retiree" for e in entries), "duplicates": len(likely_duplicates(entries)),
        "passages": len(passages), "passages_found": sum(p["found"] for p in passages),
        "asked": {kind: operations.count(kind) for kind in graphs.OPERATIONS},
        "analysis_median": statistics.median(seconds), "analysis_max": max(seconds),
        "lag_median": statistics.median(late), "lag_max": max(late),
    }  # fmt: skip


def report(snapshot, setting, name):
    m = measures(snapshot)
    entries = [item["entry"] for item in snapshot["entries"]]
    lines = [
        f"# Rejeu — {name}",
        "",
        f"Réglage `{setting.name}` : prompt `{setting.prompt}`, modèle `{setting.model}`, "
        f"morceaux de {setting.chunk_turns} tours ou {setting.chunk_chars} caractères.",
        "",
        f"- {m['turns']} tours de parole, {m['chunks']} morceaux, {m['chapters']} chapitres.",
        f"- {m['entries']} entrées créées, dont {m['open']} encore ouvertes à la fin : "
        + ", ".join(f"{m[kind]} {LABELS[kind].lower()}" for kind in graphs.TYPES) + ".",
        f"- {m['refined']} entrées précisées au moins une fois ({m['refinements']} précisions), {m['closed']} questions fermées, "
        f"{m['merged']} fusionnées, {m['removed']} retirées.",
        f"- Doublons probables (deux entrées ouvertes proches dans un même chapitre) : {m['duplicates']}.",
        f"- Passages cités retrouvés dans le transcript : {m['passages_found']} sur {m['passages']}.",
        f"- Analyse d'un morceau : {m['analysis_median']:.1f} s en médiane, {m['analysis_max']:.1f} s au plus. "
        f"Retard en direct après la fin du morceau : {m['lag_median']:.1f} s en médiane, {m['lag_max']:.1f} s au plus.",
    ]
    for chapter in snapshot["chapters"]:
        end = graphs.stamp(chapter["end"]) if chapter["end"] is not None else "fin"
        lines += ["", f"## {chapter['title']} ({graphs.stamp(chapter['start'])} → {end})", ""]
        inside = [e for e in entries if e["chapter"] == chapter["id"]]
        for e in inside:
            flags = (" — sécurité" if e["security"] else "") + STATES[e["state"]] + (f" — {len(e['versions']) - 1} précision(s)" if len(e["versions"]) > 1 else "")
            lines.append(f"- {e['id'][1:]}. {ONE[e['type']]} : **{e['text']}** (confiance {e['confidence']:.2f}{flags})")
            if e.get("answer"):
                lines.append(f"  - Réponse : {e['answer']}")
            for p in e["passages"]:
                lines.append(f"  > [{graphs.stamp(p['at'])}] {p['speaker']} : {p['text']}" + ("" if p["found"] else " (citation non retrouvée)"))
        if not inside:
            lines.append("Rien de relevé.")
    if snapshot["references"]:
        lines += ["", "## Références", ""] + [f"- #{r['number']} {r['title']} ({r['state']})" for r in snapshot["references"]]
    return "\n".join(lines) + "\n"


def write_report(meeting_dir, setting, run):
    path = run.directory / "rapport.md"
    path.write_text(report(run.snapshot(), setting, meeting_dir.name))
    return path


NEAR_SECONDS = 45


def compare(snapshot_a, snapshot_b):
    """Entries found by both settings, by A only and by B only. Two entries match on type and place in the meeting."""
    rest = [item["entry"] for item in snapshot_b["entries"] if item["entry"]["state"] == "ouverte"]
    both, only_a = [], []
    for a in (item["entry"] for item in snapshot_a["entries"] if item["entry"]["state"] == "ouverte"):
        match = next((b for b in rest if b["type"] == a["type"] and abs(b["at"] - a["at"]) <= NEAR_SECONDS), None)
        if match:
            rest.remove(match)
            both.append((a, match))
        else:
            only_a.append(a)
    return both, only_a, rest


def comparison(meeting_dir, a, b, snapshot_a, snapshot_b):
    both, only_a, only_b = compare(snapshot_a, snapshot_b)
    ma, mb = measures(snapshot_a), measures(snapshot_b)
    rows = [("Morceaux", "chunks"), ("Chapitres", "chapters"), ("Entrées ouvertes", "open"), ("Précisions", "refinements"),
            ("Questions fermées", "closed"), ("Doublons probables", "duplicates")]  # fmt: skip
    lines = [
        f"# Comparaison — {meeting_dir.name}",
        "",
        f"| | `{a.name}` | `{b.name}` |",
        "|---|---|---|",
        *(f"| {label} | {ma[key]} | {mb[key]} |" for label, key in rows),
        *(f"| {LABELS[kind]} | {ma[kind]} | {mb[kind]} |" for kind in graphs.TYPES),
        f"| Analyse médiane | {ma['analysis_median']:.1f} s | {mb['analysis_median']:.1f} s |",
        f"| Retard médian en direct | {ma['lag_median']:.1f} s | {mb['lag_median']:.1f} s |",
        f"| Entrées communes | {len(both)} | {len(both)} |",
        f"| Entrées propres | {len(only_a)} | {len(only_b)} |",
    ]
    for title, entries in ((f"Seulement avec `{a.name}`", only_a), (f"Seulement avec `{b.name}`", only_b)):
        lines += ["", f"## {title}", ""]
        lines += [f"- {e['type']} [{graphs.stamp(e['at'])}] {e['text']}" for e in entries] or ["Rien."]
    lines += ["", "## Communes", ""]
    lines += [f"- {x['type']} [{graphs.stamp(x['at'])}] {x['text']}\n  - `{b.name}` : {y['text']}" for x, y in both] or ["Rien."]
    return "\n".join(lines) + "\n"
