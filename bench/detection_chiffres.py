"""Bench of the spotting of numbers: does the analysis raise a « chiffre » where a person said one would help?

    python bench/detection_chiffres.py --setting chiffres [--meeting <name>] [--name <run>]

Each annotated meeting is reprocessed from its recorded turns (`--from analyse`), with no gesture
replayed, in ~/meetings/<meeting>/replays/banc-<setting>/. The « chiffre » entries it raises are matched
with the human annotations of ~/meetings/bench/detection-chiffres/candidats.jsonl, within two turns.

- a positive passage matched by an entry: found; not matched: missed;
- an entry on a negative passage: a false alarm; on no annotated passage: outside, counted apart,
  since only candidate passages were annotated, not whole meetings;
- the delay from the end of the turn to the card, for each kind, tells what the « chiffre » type
  costs the issues and the mails.

A meeting already reprocessed for a setting is read again, not recomputed: delete its folder to redo it.
Writes bench/out/detection-<name>.json and prints the counts.
"""
import argparse
import json
import shutil
import statistics
import sys
from bisect import bisect_right
from pathlib import Path

ROOT = Path.home() / "meetings"
ANNOTATIONS = ROOT / "bench" / "detection-chiffres" / "candidats.jsonl"
OUT = Path(__file__).parent / "out"
WINDOW = 2  # turns either side


def seconds(stamp):
    h, m, s = (float(x) for x in stamp.split(":"))
    return h * 3600 + m * 60 + s


def turn_index(starts, at):
    """The turn that holds a moment: the last one started at or before it."""
    return max(bisect_right(starts, at) - 1, 0)


def match(annotations, detections, starts):
    """Pair detections with annotated passages within WINDOW turns; each passage and detection counts once."""
    found, missed, false_alarms, outside = [], [], [], []
    free = list(detections)
    for note in sorted(annotations, key=lambda n: n["at"]):
        near = [d for d in free if abs(turn_index(starts, d["at"]) - turn_index(starts, note["at"])) <= WINDOW]
        if note["label"] == "positif":
            if near:
                hit = min(near, key=lambda d: abs(d["at"] - note["at"]))
                free.remove(hit)
                found.append({**note, "detection": hit})
            else:
                missed.append(note)
        elif note["label"] == "negatif":
            for d in near:
                free.remove(d)
                false_alarms.append({**note, "detection": d})
    outside = free
    return found, missed, false_alarms, outside


def scores(found, missed, false_alarms):
    tp, fn, fp = len(found), len(missed), len(false_alarms)
    return {"trouves": tp, "manques": fn, "fausses_alertes": fp,
            "rappel": round(tp / (tp + fn), 2) if tp + fn else None,
            "precision": round(tp / (tp + fp), 2) if tp + fp else None}


def read_run(events, entries):
    """The « chiffre » detections and the card delays of one reprocessed log."""
    at = {e["id"]: e["at"] for e in entries}
    kind = {e["id"]: e["type"] for e in entries}
    detections = []
    routed = {e["entree"]: e for e in events if e["type"] == "chiffre_route"}
    for e in events:
        if e["type"] == "chiffre_detecte" and e["entree"] in at:
            detections.append({"entry": e["entree"], "at": at[e["entree"]], "forme": e["forme"], "confiance": e["confiance"],
                               "texte": e["texte"], "envoye": routed.get(e["entree"], {}).get("envoye"),
                               "motif": routed.get(e["entree"], {}).get("motif")})
    delays = {}
    for e in events:
        if e["type"] == "operation" and e.get("op") == "creer" and e.get("applied") and e.get("entry") in at:
            delays.setdefault(kind[e["entry"]], []).append(round(e["pos"] - at[e["entry"]], 1))
    return detections, delays


def reprocess(meeting_dir, setting_name):
    """The log and entries of a meeting reprocessed with a setting, computed once."""
    from meeting_bot.assistant import process as stages, settings
    from meeting_bot.assistant.run import Run

    setting = settings.load(setting_name)
    stages.reconstruct(meeting_dir, setting)  # a meeting recorded before the log had one: its turns from transcript.md
    directory = meeting_dir / "replays" / f"banc-{setting_name}"
    done = directory / "banc.json"
    if not done.is_file():
        shutil.rmtree(directory, ignore_errors=True)  # an interrupted run is started again
        source = stages.read_events(stages.source_log(meeting_dir))
        run = Run(directory, setting, simulated=True, header={"source": str(stages.source_log(meeting_dir)), "from": "analyse", "name": meeting_dir.name})
        stages.process_turns(run, stages.source_turns(source))  # no gesture replayed: the same input for every setting
        entries = [item["entry"] for item in run.snapshot()["entries"]]
        done.write_text(json.dumps({"entries": [{"id": e["id"], "at": e["at"], "type": e["type"]} for e in entries]}))
    events = stages.read_events(directory / "journal.jsonl")
    entries = json.loads(done.read_text())["entries"]
    turns = [e["turn"]["start"] for e in events if e["type"] == "turn"]
    return events, entries, turns


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--setting", default="chiffres")
    parser.add_argument("--meeting", action="append", help="only this meeting (repeatable)")
    parser.add_argument("--name")
    args = parser.parse_args()
    notes = [json.loads(line) for line in ANNOTATIONS.open() if line.strip()]
    notes = [{**n, "at": seconds(n["horodatage"])} for n in notes if n.get("statut") == "valide"]
    meetings = sorted({n["reunion"] for n in notes} & set(args.meeting or {n["reunion"] for n in notes}))
    if not meetings:
        sys.exit("Aucune réunion annotée à rejouer.")
    totals, per_meeting, delays = [[], [], [], []], {}, {}
    for name in meetings:
        print(f"… {name}", flush=True)
        events, entries, starts = reprocess(ROOT / name, args.setting)
        detections, meeting_delays = read_run(events, entries)
        parts = match([n for n in notes if n["reunion"] == name], detections, starts)
        for total, part in zip(totals, parts):
            total.extend(part)
        for kind, values in meeting_delays.items():
            delays.setdefault(kind, []).extend(values)
        per_meeting[name] = {**scores(*parts[:3]), "hors_annotations": len(parts[3])}
        print(f"  {per_meeting[name]}", flush=True)
    found, missed, false_alarms, outside = totals
    result = {"setting": args.setting, "meetings": per_meeting, **scores(found, missed, false_alarms),
              "hors_annotations": len(outside),
              "envoyes_parmi_trouves": sum(bool(f["detection"]["envoye"]) for f in found),
              "delai_median": {k: statistics.median(v) for k, v in delays.items() if v},
              "manques": [{"reunion": m["reunion"], "horodatage": m["horodatage"], "forme": m["forme"]} for m in missed]}
    OUT.mkdir(exist_ok=True)
    (OUT / f"detection-{args.name or args.setting}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(f"{args.setting} : rappel {result['rappel']} · précision {result['precision']} sur les passages annotés · "
          f"{len(outside)} détections hors annotations · délai médian {result['delai_median']}")


if __name__ == "__main__":
    main()
