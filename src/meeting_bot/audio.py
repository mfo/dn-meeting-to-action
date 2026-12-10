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


def load_track(track_dir):
    """Concatenate the track's segments. A segment ffmpeg could not finalize is skipped."""
    chunks = []
    for path in sorted(track_dir.glob("*.wav")):
        try:
            samples, rate = sf.read(path, dtype="float32")
        except sf.LibsndfileError:
            continue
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
