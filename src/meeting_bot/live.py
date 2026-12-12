"""Transcribe a running capture as its segments close, into transcript-live.md."""
import time

import numpy as np
import soundfile as sf

from . import audio, config, speakers, transcribe


MAX_UNREADABLE_PASSES = 10


class Track:
    def __init__(self, speaker, directory):
        self.speaker = speaker
        self.directory = directory
        self.consumed = 0
        self.buffer = np.zeros(0, dtype="float32")
        self.offset = 0.0  # track time of the buffer's first sample
        self.voice = transcribe.Voice()
        self.unreadable = 0  # passes spent on a segment whose header ffmpeg has not finalized
        self.level = None  # dB of the last segment read: tells the dashboard whether the track hears anything
        self.fresh = np.zeros(0, dtype="float32")  # the sound read on this pass, for the diarisation

    def read_next(self, capture_over):
        """Append the next closed segment. The last file is still being written while the capture runs."""
        paths = audio.segments(self.directory)
        closed = paths if capture_over else paths[:-1]
        if self.consumed >= len(closed):
            return False
        try:
            samples, _ = sf.read(closed[self.consumed], dtype="float32")
        except sf.LibsndfileError:
            self.unreadable += 1
            if not capture_over and self.unreadable < MAX_UNREADABLE_PASSES:
                return False  # header not finalized yet: retry on the next pass
            # a segment that never becomes readable is replaced by silence, so the track goes on and keeps its clock
            samples = np.zeros(config.SEGMENT_SECONDS * config.SAMPLE_RATE, dtype="float32")
        self.unreadable = 0
        self.buffer = np.concatenate((self.buffer, samples))
        self.fresh = samples
        self.level = transcribe.Voice.level(samples) if len(samples) else None
        self.consumed += 1
        return True

    def finished_utterances(self, capture_over):
        """(start, end, samples) of each utterance followed by a pause; the rest waits for the next segment."""
        rate = config.SAMPLE_RATE
        spans = audio.utterances(self.buffer)
        keep_from = len(self.buffer) if capture_over else max(len(self.buffer) - int(audio.MIN_UTTERANCE_SECONDS * rate), 0)
        if spans and not capture_over and len(self.buffer) / rate - spans[-1][1] < audio.MIN_PAUSE_SECONDS:
            keep_from = int(spans.pop()[0] * rate)
        clips = [
            (self.offset + start, self.offset + end, self.buffer[int(start * rate) : int(end * rate)])
            for start, end in spans
        ]
        self.offset += keep_from / rate
        self.buffer = self.buffer[keep_from:]
        return clips


def follow(meeting_dir, model, running, emit, poll_seconds=1.0, tick=None, diarizer=None):
    """Call emit(line) for each utterance until the capture is over and every segment is read.

    tick(tracks), if given, is called on every pass, with or without new speech. A diarizer, if given,
    hears each segment as it is read and tells who said each utterance.
    """
    tracks = [Track(speaker, meeting_dir / "audio" / track) for speaker, track in config.TRACKS.items()]
    while True:
        capture_over = not running()
        # one segment per track and per pass, so that catching up stays in chronological order
        read = [track.read_next(capture_over) for track in tracks]
        spent = {}
        for track, got in zip(tracks, read):
            if diarizer and got:
                started = time.monotonic()
                diarizer.feed(track.speaker, track.fresh)
                spent[track.speaker] = (time.monotonic() - started) * 1000
        lines = []
        for track in tracks:
            for start, end, clip in track.finished_utterances(capture_over and not any(read)):
                track.voice.hear(clip)
                text = transcribe.text_of(model, clip)
                if text and not track.voice.invented(clip, text):
                    voice = diarizer.speaker(track.speaker, start, end) if diarizer else None
                    lines.append(transcribe.Line(start, end, track.speaker, text, voice, round(spent.pop(track.speaker, 0.0), 1)))
        for line in sorted(lines, key=lambda line: line.start):
            emit(line)
        if tick:
            tick(tracks)
        if not any(read):
            if capture_over:
                return
            if poll_seconds:
                time.sleep(poll_seconds)


def run(meeting_dir, name, started_at, running, heard=None, tick=None, diarizer=None):
    """heard(line), if given, also receives each utterance: the assistant feeds its graph with it."""
    model = transcribe.load_model()
    path = meeting_dir / "transcript-live.md"
    with path.open("w") as output:
        output.write(f"# Transcript en direct — {name}\n\nDébut : {started_at:%Y-%m-%d %H:%M}. Provisoire.\n")
        output.flush()

        def emit(line):
            stamp = transcribe.timestamp(line.start)
            who = speakers.label(line.voice["id"] if line.voice else line.speaker)
            print(f"[{stamp}] {who} : {line.text}", flush=True)
            output.write(f"\n**[{stamp}] {who}** : {line.text}\n")
            output.flush()
            if heard:
                heard(line)

        follow(meeting_dir, model, running, emit, tick=tick, diarizer=diarizer)
    return path
