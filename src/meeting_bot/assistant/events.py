"""Turns of speech and their grouping into chunks: the one stream that replay and live both feed."""
import difflib
import re
import unicodedata
from dataclasses import asdict, dataclass

from .. import speakers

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
            turns.append(Turn(float(start), start + len(text) / SPOKEN_CHARS_PER_SECOND, speakers.speaker_id(speaker), text))
    return turns


def turn_of(data):
    """A turn as a log keeps it. Older logs named the track where the speaker id now stands."""
    return Turn(data["start"], data["end"], speakers.speaker_id(data["speaker"]), data["text"])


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


class TurnMerger:
    """Joins a speaker's consecutive utterances into one turn, the way the final transcript does.

    The live feed goes through it so that the graph sees the same units live and replayed.
    """

    def __init__(self, gap_seconds=2.0, max_seconds=40.0):
        self.gap, self.max = gap_seconds, max_seconds
        self.current = None

    def add(self, turn):
        """The turn this utterance closes, or None while the current one may still grow."""
        last = self.current
        if last and last.speaker == turn.speaker and turn.start - last.end < self.gap and turn.end - last.start <= self.max:
            self.current = Turn(last.start, turn.end, last.speaker, f"{last.text} {turn.text}")
            return None
        self.current = turn
        return last

    def flush(self):
        last, self.current = self.current, None
        return last


def plain(text):
    text = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]+", " ", text).split()


# short words that come before a noun or a verb in ordinary speech: never taken for a misheard « ok »
ORDINARY = {"le", "la", "les", "un", "une", "du", "des", "au", "ce", "mon", "ton", "son", "nos", "vos", "je", "tu", "il", "on", "ne", "se", "me", "te"}


def sounds_like(heard, word):
    """« greffié » for « greffier »: the transcription rarely spells it the same twice.

    A short word such as « ok » is often heard as another short word (« et », « pied »): any is taken,
    except the ordinary ones, so that « le greffier » stays plain speech. The long word is the anchor
    and stays strict: at 0.6 it accepted « griffin » but also took « je préfère » for an order.
    """
    if len(word) <= 3:
        return difflib.SequenceMatcher(None, heard, word).ratio() >= 0.6 or (len(heard) <= 4 and heard not in ORDINARY)
    return difflib.SequenceMatcher(None, heard, word).ratio() >= 0.75


def spoken_order(turn, wake_word):
    """What follows the wake word in a turn of the user's own track, or None. Other speakers cannot give orders."""
    if speakers.speaker_id(turn.speaker) != "spk-1":
        return None
    wake, words = plain(wake_word), turn.text.split()
    for start in range(len(words) - len(wake) + 1):
        window = ["".join(plain(raw)) for raw in words[start : start + len(wake)]]
        if all(sounds_like(heard, word) for heard, word in zip(window, wake)):
            order = " ".join(words[start + len(wake) :]).strip(" ,.:;")
            return order or None
    return None
