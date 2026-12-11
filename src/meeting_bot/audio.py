"""Load a recorded track and cut it into utterances on its silences."""
import numpy as np
import soundfile as sf

from . import config

FRAME_SECONDS = 0.03
SILENCE_DB = -60.0  # below this a frame is silence, whatever the room
MAX_THRESHOLD_DB = -35.0
MIN_PAUSE_SECONDS = 0.6
MIN_UTTERANCE_SECONDS = 0.3
MAX_UTTERANCE_SECONDS = 28.0
PADDING_SECONDS = 0.15


def segments(track_dir):
    """The track's segment files in order, as recorded (wav) or once compressed (flac)."""
    return sorted(path for path in track_dir.iterdir() if path.suffix in (".wav", ".flac")) if track_dir.is_dir() else []


def compress(track_dir):
    """Rewrite the wav segments as flac: lossless, so a later transcription hears exactly the same sound."""
    for path in sorted(track_dir.glob("*.wav")):
        try:
            samples, rate = sf.read(path, dtype="int16")
        except sf.LibsndfileError:
            continue
        sf.write(path.with_suffix(".flac"), samples, rate, format="FLAC")
        path.unlink()


def load_track(track_dir):
    """Concatenate the track's segments. A segment ffmpeg could not finalize is skipped."""
    chunks = []
    for path in segments(track_dir):
        try:
            samples, rate = sf.read(path, dtype="float32")
        except sf.LibsndfileError:
            # keep the track's clock: a segment that cannot be read counts as silence
            samples, rate = np.zeros(config.SEGMENT_SECONDS * config.SAMPLE_RATE, dtype="float32"), config.SAMPLE_RATE
        if rate != config.SAMPLE_RATE:
            raise ValueError(f"{path}: {rate} Hz, expected {config.SAMPLE_RATE}")
        chunks.append(samples)
    return np.concatenate(chunks) if chunks else np.zeros(0, dtype="float32")


def frame_levels(samples, rate):
    frame = int(rate * FRAME_SECONDS)
    count = len(samples) // frame
    frames = samples[: count * frame].reshape(count, frame)
    rms = np.sqrt(np.mean(frames.astype("float64") ** 2, axis=1))
    return 20 * np.log10(np.maximum(rms, 1e-10))


def speech_threshold(levels):
    """10 dB above the track's noise floor, so a live microphone's room tone counts as silence."""
    noise_floor = np.percentile(levels, 20)
    return float(np.clip(noise_floor + 10, SILENCE_DB, MAX_THRESHOLD_DB))


def split_long(start, end, levels):
    """Cut a span longer than the model's window at its quietest frame, recursively."""
    limit = int(MAX_UTTERANCE_SECONDS / FRAME_SECONDS)
    if end - start <= limit:
        return [(start, end)]
    window_start = start + limit // 2
    cut = window_start + int(np.argmin(levels[window_start : start + limit]))
    return [(start, cut), *split_long(cut, end, levels)]


def utterances(samples, rate=config.SAMPLE_RATE):
    """Spans of speech as (start_seconds, end_seconds)."""
    levels = frame_levels(samples, rate)
    if len(levels) == 0:
        return []
    active = np.flatnonzero(levels > speech_threshold(levels))
    if len(active) == 0:
        return []

    max_gap = int(MIN_PAUSE_SECONDS / FRAME_SECONDS)
    breaks = np.flatnonzero(np.diff(active) > max_gap)
    starts = np.concatenate(([active[0]], active[breaks + 1]))
    ends = np.concatenate((active[breaks], [active[-1]])) + 1

    padding = int(PADDING_SECONDS / FRAME_SECONDS)
    spans = []
    for start, end in zip(starts, ends):
        if (end - start) * FRAME_SECONDS < MIN_UTTERANCE_SECONDS:
            continue
        start, end = max(start - padding, 0), min(end + padding, len(levels))
        spans += split_long(int(start), int(end), levels)
    return [(start * FRAME_SECONDS, end * FRAME_SECONDS) for start, end in spans]


BLOCK_SECONDS = 5
DIGITAL_SILENCE = 1e-4  # a device that receives nothing gives exact zeros; a quiet room never does


def coverage_warning(samples, speaker, rate=config.SAMPLE_RATE):
    """A sentence for the top of the transcript when a track received no sound for all or part of the meeting."""
    block = BLOCK_SECONDS * rate
    count = len(samples) // block
    if count == 0:
        return f"La piste « {speaker} » est vide : rien n'a été enregistré de ce côté."
    silent = np.abs(samples[: count * block].reshape(count, block)).max(axis=1) < DIGITAL_SILENCE
    if silent.all():
        return f"La piste « {speaker} » est vide : aucun son n'est arrivé de ce côté, ce transcript n'en contient qu'un."
    leading = int(np.argmax(~silent)) * BLOCK_SECONDS
    if leading >= 60:
        return f"Aucun son sur la piste « {speaker} » pendant les {leading // 60} premières minutes : le début de la réunion n'a qu'un côté."
    if silent.mean() >= 0.3:
        return f"La piste « {speaker} » n'a reçu aucun son pendant {round(silent.mean() * 100)} % de la réunion."
    return None


def listening_file(meeting_dir):
    """One compressed file of both tracks mixed, for the dashboard's player. Built once, then reused. None without sound."""
    import subprocess

    target = meeting_dir / "audio" / "ecoute.m4a"
    tracks = [segments(meeting_dir / "audio" / track) for track in config.TRACKS.values()]
    if target.is_file() or not all(tracks):
        return target if target.is_file() else None
    inputs = []
    for index, paths in enumerate(tracks):
        listing = meeting_dir / "audio" / f".ecoute-{index}.txt"
        listing.write_text("".join(f"file '{path}'\n" for path in paths))
        inputs += ["-f", "concat", "-safe", "0", "-i", str(listing)]
    command = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y", *inputs,
               "-filter_complex", "amix=inputs=2:normalize=0", "-ac", "1", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(target)]  # fmt: skip
    subprocess.run(command, check=True)
    return target
