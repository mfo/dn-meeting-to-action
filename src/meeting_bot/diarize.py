"""Who speaks, per track, from the sound itself: a streaming Sortformer run on each track as it arrives.

Nothing of a voice is kept: the model's speaker cache lives in memory for the meeting, and only a
speaker id and a confidence come out. See bench/diarisation.md for why this model.
"""
import time

import numpy as np

from . import config, speakers

THRESHOLD = 0.5  # speaker activity above which a frame belongs to a speaker
UNSURE = 0.5  # below this confidence a speaker is shown with a « ? »
MAX_LAG_SECONDS = 15.0  # if diarising falls this far behind the sound, the live meeting goes on without it


def load_model():
    from mlx_audio.vad.utils import load

    return load(config.DIARIZATION_MODEL)


class TrackDiarizer:
    """One track's speakers, chunk after chunk, with the times of the whole track."""

    def __init__(self, model):
        self.model, self.state, self.segments = model, model.init_streaming_state(), []

    def feed(self, samples):
        if not len(samples):
            return
        chunk = np.asarray(samples, dtype=np.float32)
        for result in self.model.generate_stream(chunk, state=self.state, sample_rate=config.SAMPLE_RATE, threshold=THRESHOLD, min_duration=0.3, merge_gap=0.5):
            self.state = result.state
            self.segments += [(s.start, s.end, s.speaker) for s in result.segments]


def who(segments, start, end):
    """The speaker covering most of [start, end], and the share of it they cover; None when nobody does."""
    covered = {}
    for first, last, speaker in segments:
        overlap = min(last, end) - max(first, start)
        if overlap > 0:
            covered[speaker] = covered.get(speaker, 0.0) + overlap
    if not covered:
        return None, 0.0
    speaker = max(covered, key=covered.get)
    return speaker, min(1.0, covered[speaker] / max(end - start, 1e-3))


class Diarizer:
    """The meeting's speakers across both tracks: each (track, local speaker) gets one spk-N for good.

    Ids are numbered as voices first appear, so the same sound gives the same ids again. When the model
    cannot place an utterance, it keeps its track's speaker, with a low confidence.
    """

    def __init__(self, model=None, enabled=None):
        self.enabled = config.DIARIZATION != "off" if enabled is None else enabled
        self.model = model
        self.tracks, self.ids, self.spent, self.degraded = {}, {}, 0.0, None

    def feed(self, track, samples):
        if not self.enabled or self.degraded:
            return
        if self.model is None:
            self.model = load_model()
        started = time.monotonic()
        self.tracks.setdefault(track, TrackDiarizer(self.model)).feed(samples)
        took = time.monotonic() - started
        self.spent += took
        # each fed chunk is SEGMENT_SECONDS of sound: keeping up means taking less than that
        if self.spent > MAX_LAG_SECONDS and took > config.SEGMENT_SECONDS:
            self.degraded = "La reconnaissance des voix ne suit pas le son : chaque piste garde un seul locuteur."

    def speaker(self, track, start, end):
        """{id, source, confidence} for an utterance of `track`."""
        fallback = speakers.of_track(track)
        if not self.enabled or self.degraded or track not in self.tracks:
            return fallback
        local, share = who(self.tracks[track].segments, start, end)
        if local is None:
            return {**fallback, "confidence": 0.3}
        key = (track, local)
        if key not in self.ids:
            self.ids[key] = f"spk-{len(self.ids) + 1}"
        return {"id": self.ids[key], "source": "diarisation", "confidence": round(share, 2)}
