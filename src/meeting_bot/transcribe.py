"""Transcribe both tracks and merge them into one timestamped transcript."""
import os
from dataclasses import dataclass
from pathlib import Path

from . import audio, config

SAME_TURN_GAP_SECONDS = 2.0


@dataclass
class Line:
    start: float
    end: float
    speaker: str
    text: str


def text_of(model, clip):
    return model.generate(clip, language=config.LANGUAGE, sample_rate=config.SAMPLE_RATE).text.strip()


def transcribe_track(model, samples, speaker):
    lines = []
    for start, end in audio.utterances(samples):
        clip = samples[int(start * config.SAMPLE_RATE) : int(end * config.SAMPLE_RATE)]
        text = text_of(model, clip)
        if text:
            lines.append(Line(start, end, speaker, text))
    return lines


def merge(lines):
    """Order by start time and join a speaker's consecutive utterances into one turn."""
    turns = []
    for line in sorted(lines, key=lambda line: line.start):
        last = turns[-1] if turns else None
        if last and last.speaker == line.speaker and line.start - last.end < SAME_TURN_GAP_SECONDS:
            last.text += " " + line.text
            last.end = line.end
        else:
            turns.append(Line(line.start, line.end, line.speaker, line.text))
    return turns


def timestamp(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def render(turns, name, started_at):
    header = f"# Transcript — {name}\n\nDébut : {started_at:%Y-%m-%d %H:%M}. Les horodatages sont relatifs au début.\n"
    body = "\n\n".join(f"**[{timestamp(turn.start)}] {turn.speaker}** : {turn.text}" for turn in turns)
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


def transcribe_meeting(meeting_dir, name, started_at):
    """Write transcript.md and return the number of turns."""
    tracks = {speaker: audio.load_track(meeting_dir / "audio" / track) for speaker, track in config.TRACKS.items()}
    lines = []
    if any(len(samples) for samples in tracks.values()):
        model = load_model()
        for speaker, samples in tracks.items():
            lines += transcribe_track(model, samples, speaker)
    turns = merge(lines)
    (meeting_dir / "transcript.md").write_text(render(turns, name, started_at))
    return len(turns)
