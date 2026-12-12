"""Transcribe both tracks and merge them into one timestamped transcript."""
import json
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from . import audio, config, speakers

SAME_TURN_GAP_SECONDS = 2.0
MAX_TURN_SECONDS = 40.0  # someone who talks without a pause still gets a timestamp now and then

# What the model writes over a breath or a keystroke. Such a line is dropped only if it is also short and faint.
FILLERS = {"merci", "merci beaucoup", "voilà", "oui", "ouais", "ok", "c'est ça", "hmm", "non"}
FILLER_MAX_SECONDS = 1.5
VOICE_MIN_SECONDS = 2.0
FAINT_DB = 12.0  # below the track's usual speech level


@dataclass
class Line:
    start: float
    end: float
    speaker: str  # the track it came in on
    text: str
    voice: dict | None = None  # who said it, when a diarisation could tell: {id, source, confidence}
    diarized_ms: float = 0.0  # what telling it cost, for this utterance


class Voice:
    """The usual level of a track's speech, learnt from its long utterances."""

    def __init__(self):
        self.levels = []

    @staticmethod
    def level(clip):
        return 20 * np.log10(max(float(np.sqrt(np.mean(clip.astype("float64") ** 2))), 1e-10))

    def hear(self, clip):
        if len(clip) >= VOICE_MIN_SECONDS * config.SAMPLE_RATE:
            self.levels.append(self.level(clip))

    def invented(self, clip, text):
        """True for a short, faint utterance transcribed as a filler word: noise, not speech."""
        if not self.levels or len(clip) > FILLER_MAX_SECONDS * config.SAMPLE_RATE:
            return False
        if re.sub(r"[^\w' ]", "", text.lower().replace("’", "'")).strip() not in FILLERS:
            return False
        return self.level(clip) < float(np.median(self.levels)) - FAINT_DB


def text_of(model, clip):
    return model.generate(clip, language=config.LANGUAGE, sample_rate=config.SAMPLE_RATE).text.strip()


def transcribe_track(model, samples, speaker):
    clips = [
        (start, end, samples[int(start * config.SAMPLE_RATE) : int(end * config.SAMPLE_RATE)])
        for start, end in audio.utterances(samples)
    ]
    voice = Voice()
    for _, _, clip in clips:
        voice.hear(clip)
    lines = []
    for start, end, clip in clips:
        text = text_of(model, clip)
        if text and not voice.invented(clip, text):
            lines.append(Line(start, end, speaker, text))
    return lines


def merge(lines):
    """Order by start time and join a speaker's consecutive utterances into one turn."""
    turns = []
    for line in sorted(lines, key=lambda line: line.start):
        last = turns[-1] if turns else None
        same_turn = last and last.speaker == line.speaker and line.start - last.end < SAME_TURN_GAP_SECONDS
        if same_turn and line.end - last.start <= MAX_TURN_SECONDS:
            last.text += " " + line.text
            last.end = line.end
        else:
            turns.append(Line(line.start, line.end, line.speaker, line.text))
    return turns


def timestamp(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def render(turns, name, started_at, warnings=(), names=None):
    header = f"# Transcript — {name}\n\nDébut : {started_at:%Y-%m-%d %H:%M}. Les horodatages sont relatifs au début.\n"
    header += "".join(f"\n> **Attention** — {warning}\n" for warning in warnings)
    body = "\n\n".join(f"**[{timestamp(turn.start)}] {speakers.label(turn.speaker, names)}** : {turn.text}" for turn in turns)
    return f"{header}\n{body}\n"


def model_is_cached():
    hub = Path(os.environ.get("HF_HOME", "~/.cache/huggingface")).expanduser() / "hub"
    return (hub / f"models--{config.ASR_MODEL.replace('/', '--')}" / "snapshots").is_dir()


def load_model():
    # Hugging Face is only contacted to download the model the first time; both must be set before the import.
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    if model_is_cached():
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
    from mlx_audio.stt.utils import load_model

    return load_model(config.ASR_MODEL)


def logged_events(meeting_dir):
    path = meeting_dir / "assistant" / "journal.jsonl"
    if not path.is_file():
        return []
    events = []
    for line in path.read_text().splitlines():
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return events


def with_voices(lines, tracks, events):
    """Each line with its speaker: the live meeting's, which the person may have named, else a diarisation of the whole track."""
    said = [e for e in events if e["type"] == "utterance" and isinstance(e.get("speaker"), dict) and e.get("track")]
    if said:
        def voice(line):
            overlaps = [(min(e["end"], line.end) - max(e["start"], line.start), e["speaker"]) for e in said if e["track"] == line.speaker]
            best = max(overlaps, default=(0, None), key=lambda pair: pair[0])
            return best[1] if best[0] > 0 else speakers.of_track(line.speaker)
    else:
        from . import diarize

        diarizer = diarize.Diarizer()
        step = config.SEGMENT_SECONDS * config.SAMPLE_RATE
        for track, samples in tracks.items():
            for at in range(0, len(samples), step):  # the chunks the live meeting fed: the same speakers come out
                diarizer.feed(track, samples[at : at + step])

        def voice(line):
            return diarizer.speaker(line.speaker, line.start, line.end)

    return [replace(line, speaker=(found := voice(line))["id"], voice=found) for line in lines]


def transcribe_meeting(meeting_dir, name, started_at):
    """Write transcript.md and return the number of turns."""
    tracks = {speaker: audio.load_track(meeting_dir / "audio" / track) for speaker, track in config.TRACKS.items()}
    lines = []
    if any(len(samples) for samples in tracks.values()):
        model = load_model()
        for speaker, samples in tracks.items():
            lines += transcribe_track(model, samples, speaker)
    events = logged_events(meeting_dir)
    turns = merge(with_voices(lines, tracks, events))
    warnings = [w for speaker, samples in tracks.items() if (w := audio.coverage_warning(samples, speaker))]
    (meeting_dir / "transcript.md").write_text(render(turns, name, started_at, warnings, speakers.names(events)))
    return len(turns)
