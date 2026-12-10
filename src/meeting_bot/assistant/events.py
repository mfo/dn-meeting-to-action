"""Turns of speech and their grouping into chunks: the one stream that replay and live both feed."""
import re
from dataclasses import asdict, dataclass

LINE = re.compile(r"\*\*\[(\d+):(\d+):(\d+)\] (.+?)\*\* : (.*)")
SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
SPOKEN_CHARS_PER_SECOND = 15
SHORT_TURN_CHARS = 20  # « Merci. », « Voilà. » : does not count towards a chunk's size


@dataclass(frozen=True)
class Turn:
    start: float
    end: float
    speaker: str
    text: str


def split_long(turn, limit):
    """Cut a monologue at sentence ends so that no single turn overflows a chunk."""
    if len(turn.text) <= limit:
        return [turn]
    parts, current = [], ""
    for sentence in SENTENCE_END.split(turn.text):
        if current and len(current) + len(sentence) > limit:
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    parts.append(current)
    step = (turn.end - turn.start) / len(parts)
    return [Turn(turn.start + i * step, turn.start + (i + 1) * step, turn.speaker, part) for i, part in enumerate(parts)]


def parse_transcript(path):
    """Turns of a transcript.md. It only keeps start times: the end is estimated from the text length."""
    turns = []
    for line in path.read_text().splitlines():
        match = LINE.match(line)
        if match:
            hours, minutes, seconds, speaker, text = match.groups()
            start = int(hours) * 3600 + int(minutes) * 60 + int(seconds)
            turns.append(Turn(float(start), start + len(text) / SPOKEN_CHARS_PER_SECOND, speaker, text))
    return turns


class Chunker:
    """Closes a chunk once it holds enough turns or enough text."""

    def __init__(self, setting):
        self.setting = setting
        self.pending = []
        self.seen = 0

    def add(self, turn):
        """Chunks closed by this turn, usually none or one."""
        closed = []
        parts = split_long(turn, self.setting.chunk_chars)
        for index, part in enumerate(parts):
            self.pending.append(part)
            chars = sum(len(t.text) for t in self.pending)
            real = sum(len(t.text) >= SHORT_TURN_CHARS for t in self.pending)
            if real >= self.setting.chunk_turns or chars >= self.setting.chunk_chars:
                # a turn cut in parts only counts as read once its last part is in a chunk
                closed.append(self.flush(self.seen + (index == len(parts) - 1)))
        self.seen += 1
        return closed

    def flush(self, through=None):
        """The chunk in progress, or None. `through` counts the source turns it completes."""
        if not self.pending:
            return None
        chunk = {"turns": [asdict(turn) for turn in self.pending], "through": self.seen if through is None else through}
        self.pending = []
        return chunk


def merge(chunks):
    """One chunk out of several, for when the analysis lags behind the meeting."""
    return {"turns": [turn for chunk in chunks for turn in chunk["turns"]], "through": chunks[-1]["through"]}
