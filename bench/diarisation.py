"""Compare diarisation models on a meeting's two tracks: who speaks, per utterance, against what is known.

On the test meeting (tests/e2e), each utterance is matched to the dialogue line it says: that line names
its speaker. On any other meeting there is no truth: only the number of speakers and the timings are given.
Prints figures only, never a word of what was said.

    uv run python bench/diarisation.py tests/e2e/work/meetings/<dossier> [--truth tests/e2e/dialogue.txt]
"""
import argparse
import difflib
import itertools
import json
import resource
import time
from pathlib import Path

import numpy as np

from meeting_bot import audio, config

MODELS = {
    "sortformer-v2.1-flux": "mlx-community/diar_streaming_sortformer_4spk-v2.1-fp16",
    "sortformer-v2.1-direct": "mlx-community/diar_streaming_sortformer_4spk-v2.1-fp16",  # fed 5 s at a time, as the capture does
    "sortformer-v1": "mlx-community/diar_sortformer_4spk-v1-fp16",
    "nemotron-3": "mlx-community/Nemotron-3-Diarization",
}


def utterances(meeting_dir):
    log = meeting_dir / "assistant" / "journal.jsonl"
    events = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    legacy = {"moi": "micro", "les autres": "sortie"}  # older logs named the track in `speaker`
    return [{**e, "track": e.get("track") or legacy.get(e["speaker"], e["speaker"])} for e in events if e["type"] == "utterance"]


def truth(said, dialogue):
    """The dialogue speaker of each utterance: the line it is closest to, if it is close enough."""
    lines = [line.split("|") for line in dialogue.read_text().splitlines() if line.strip()]
    names = []
    for utterance in said:
        text = utterance["text"].lower()
        score, name = max((difflib.SequenceMatcher(None, text, line[2].lower()).ratio(), line[1]) for line in lines)
        names.append(name if score >= 0.5 else None)
    return names


def run_model(name, repo, tracks):
    from mlx_audio.vad.utils import load

    started = time.monotonic()
    model = load(repo)
    loaded = time.monotonic() - started
    segments, seconds = {}, 0.0
    for track, samples in tracks.items():
        started = time.monotonic()
        if "direct" in name:
            from meeting_bot.diarize import TrackDiarizer

            diarizer = TrackDiarizer(model)
            for at in range(0, len(samples), config.SEGMENT_SECONDS * config.SAMPLE_RATE):
                diarizer.feed(samples[at : at + config.SEGMENT_SECONDS * config.SAMPLE_RATE])
            found = diarizer.segments
        elif "flux" in name:
            found = []
            for result in model.generate_stream(samples, sample_rate=config.SAMPLE_RATE, chunk_duration=5.0, threshold=0.5, min_duration=0.3, merge_gap=0.5):
                found += result.segments
        else:
            found = model.generate(samples, sample_rate=config.SAMPLE_RATE, threshold=0.5, min_duration=0.3, merge_gap=0.5).segments
        seconds += time.monotonic() - started
        segments[track] = [(s[0], s[1], f"{track}:{s[2]}") if isinstance(s, tuple) else (s.start, s.end, f"{track}:{s.speaker}") for s in found]
    return segments, loaded, seconds


def label(utterance, segments):
    """The speaker who covers most of the utterance on its own track, or None."""
    covered = {}
    for start, end, speaker in segments.get(utterance["track"], []):
        overlap = min(end, utterance["end"]) - max(start, utterance["start"])
        if overlap > 0:
            covered[speaker] = covered.get(speaker, 0) + overlap
    return max(covered, key=covered.get) if covered else None


def accuracy(predicted, expected):
    """Share of utterances whose cluster maps to their true speaker, with the best one-to-one mapping."""
    pairs = [(p, e) for p, e in zip(predicted, expected) if e]
    clusters, people = sorted({p for p, _ in pairs if p}), sorted({e for _, e in pairs})
    best = 0
    for chosen in itertools.permutations(people, min(len(people), len(clusters))) if clusters else [()]:
        mapping = dict(zip(clusters, chosen))
        best = max(best, sum(mapping.get(p) == e for p, e in pairs))
    return best / len(pairs) if pairs else 0.0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("meeting", type=Path)
    parser.add_argument("--truth", type=Path)
    parser.add_argument("--models", default=",".join(MODELS))
    args = parser.parse_args()
    said = utterances(args.meeting)
    expected = truth(said, args.truth) if args.truth else None
    tracks = {name: audio.load_track(args.meeting / "audio" / folder) for name, folder in config.TRACKS.items()}
    duration = max(len(samples) for samples in tracks.values()) / config.SAMPLE_RATE
    print(f"{len(said)} prises de parole, {duration:.0f} s de réunion" + (f", {sum(bool(e) for e in expected)} rattachées au dialogue" if expected else ""))
    for name in args.models.split(","):
        try:
            segments, loaded, seconds = run_model(name, MODELS[name], tracks)
        except Exception as error:
            print(f"- {name} : échec ({type(error).__name__}: {str(error)[:120]})")
            continue
        predicted = [label(u, segments) for u in said]
        found = len({p for p in predicted if p})
        line = f"- {name} : {found} locuteurs, {sum(p is None for p in predicted)} prises sans locuteur, calcul {seconds:.1f} s ({seconds / duration * 1000:.0f} ms par seconde de son), chargement {loaded:.1f} s"
        if expected:
            line += f", pureté {accuracy(predicted, expected):.0%}"
        print(line)
    print(f"Mémoire maximale du processus : {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e9:.1f} Go")


if __name__ == "__main__":
    main()
