"""Replay a transcribed meeting through the graph, and report what it raised and how late it would have been."""
import statistics
import time

from . import events, graphs
from .run import Run

LABELS = {"decision": "Décisions", "action": "Actions", "question": "Questions ouvertes", "ticket": "Sujets de ticket"}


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


def replay(meeting_dir, setting, speed=0.0, run=None, **run_options):
    """Feed transcript.md to the graph. speed 0 goes as fast as the model; 1 keeps the meeting's pace."""
    turns = events.parse_transcript(meeting_dir / "transcript.md")
    run = run or Run(run_dir(meeting_dir, setting), setting, effects=False, **run_options)
    done, already_heard = run.turns_done, len(run.snapshot()["turns"])
    chunker = events.Chunker(setting)
    started, origin = time.monotonic(), turns[done].start if done < len(turns) else 0.0

    def feed(chunk):
        if chunk and chunk["through"] > done:  # anything up to `done` was analysed before the interruption
            run.feed(chunk)

    for index, turn in enumerate(turns):
        if speed and index >= done:
            time.sleep(max(0.0, (turn.end - origin) / speed - (time.monotonic() - started)))
        if index >= already_heard:
            run.heard(vars(turn))
        for chunk in chunker.add(turn):
            feed(chunk)
    feed(chunker.flush())
    run.info["finished"] = True
    return run


def lags(steps):
    """Seconds between the end of a chunk and the end of its analysis, had the meeting been live."""
    free_at, result = 0.0, []
    for step in steps:
        free_at = max(free_at, step["last_end"]) + step["seconds"]
        result.append(free_at - step["last_end"])
    return result


def measures(snapshot):
    steps = snapshot["steps"]
    seconds = [step["seconds"] for step in steps] or [0.0]
    late = lags(steps) or [0.0]
    counts = {kind: sum(entry["entry"]["type"] == kind for entry in snapshot["entries"]) for kind in graphs.TYPES}
    return {
        "chunks": len(steps), "turns": len(snapshot["turns"]), **counts,
        "analysis_median": statistics.median(seconds), "analysis_max": max(seconds),
        "lag_median": statistics.median(late), "lag_max": max(late),
    }  # fmt: skip


def report(snapshot, setting, name):
    m = measures(snapshot)
    lines = [
        f"# Rejeu — {name}",
        "",
        f"Réglage `{setting.name}` : prompt `{setting.prompt}`, modèle `{setting.model}`, "
        f"morceaux de {setting.chunk_turns} tours ou {setting.chunk_chars} caractères.",
        "",
        f"- {m['turns']} tours de parole, {m['chunks']} morceaux, {len(snapshot['entries'])} entrées relevées.",
        f"- Analyse d'un morceau : {m['analysis_median']:.1f} s en médiane, {m['analysis_max']:.1f} s au plus.",
        f"- Retard qu'aurait eu l'analyse en direct, après la fin du morceau : {m['lag_median']:.1f} s en médiane, "
        f"{m['lag_max']:.1f} s au plus.",
    ]
    for kind, label in LABELS.items():
        lines += ["", f"## {label}", ""]
        entries = [entry for entry in snapshot["entries"] if entry["entry"]["type"] == kind]
        for entry in entries:
            e = entry["entry"]
            security = " — sécurité" if e["security"] else ""
            lines.append(f"- **{e['text']}** [{graphs.stamp(e['at'])}] (confiance {e['confidence']:.2f}{security})")
            lines.append(f"  > {e['speaker']} : {e['passage']}")
        if not entries:
            lines.append("Rien.")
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
    rest = [entry["entry"] for entry in snapshot_b["entries"]]
    both, only_a = [], []
    for a in (entry["entry"] for entry in snapshot_a["entries"]):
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
    lines = [
        f"# Comparaison — {meeting_dir.name}",
        "",
        f"| | `{a.name}` | `{b.name}` |",
        "|---|---|---|",
        f"| Morceaux | {ma['chunks']} | {mb['chunks']} |",
        f"| Entrées | {len(snapshot_a['entries'])} | {len(snapshot_b['entries'])} |",
        *(f"| {LABELS[kind]} | {ma[kind]} | {mb[kind]} |" for kind in graphs.TYPES),
        f"| Analyse médiane | {ma['analysis_median']:.1f} s | {mb['analysis_median']:.1f} s |",
        f"| Retard médian en direct | {ma['lag_median']:.1f} s | {mb['lag_median']:.1f} s |",
        f"| Retard maximal en direct | {ma['lag_max']:.1f} s | {mb['lag_max']:.1f} s |",
        f"| Entrées communes | {len(both)} | {len(both)} |",
        f"| Entrées propres | {len(only_a)} | {len(only_b)} |",
    ]
    for title, entries in ((f"Seulement avec `{a.name}`", only_a), (f"Seulement avec `{b.name}`", only_b)):
        lines += ["", f"## {title}", ""]
        lines += [f"- {e['type']} [{graphs.stamp(e['at'])}] {e['text']}" for e in entries] or ["Rien."]
    lines += ["", "## Communes", ""]
    lines += [f"- {x['type']} [{graphs.stamp(x['at'])}] {x['text']}\n  - `{b.name}` : {y['text']}" for x, y in both] or ["Rien."]
    return "\n".join(lines) + "\n"
