import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def load_env(path):
    """KEY=VALUE lines of a local file, kept out of git. The real environment wins over the file."""
    try:
        text = path.read_text()
    except OSError:  # absent, or unreadable from Claude Code's sandbox: the defaults apply
        return
    for line in text.splitlines():
        key, sep, value = line.strip().removeprefix("export ").partition("=")
        if sep and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


ENV_FILE = os.environ.get("MEETING_ENV_FILE", str(REPO / ".env"))  # empty: no file, as in the tests
if ENV_FILE:
    load_env(Path(ENV_FILE))

HOME = Path(os.environ.get("MEETING_HOME", "~/meetings")).expanduser()
STATE = HOME / ".current.json"
GLOSSARY = HOME / "glossaire.md"  # the team's jargon and how the transcription mangles it

# avfoundation input names, as listed by `ffmpeg -f avfoundation -list_devices true -i ""`
OTHERS_DEVICE = os.environ.get("MEETING_OTHERS_DEVICE", "BlackHole 2ch")
ME_DEVICE = os.environ.get("MEETING_ME_DEVICE", "Micro MacBook Pro")
# outputs that feed BlackHole: the default output must be one of them for the others to be recorded
OUTPUT_DEVICES = os.environ.get(
    "MEETING_OUTPUT_DEVICES", "Périphérique à sortie multiple,Multi-Output Device,BlackHole 2ch"
).split(",")
TRACKS = {"sortie": "others", "micro": "me"}  # what the Mac plays, what its microphone hears

SAMPLE_RATE = 16000
WATCH_SECONDS = 120
SEGMENT_SECONDS = 5  # also the delay of `meeting live`

ASR_MODEL = os.environ.get("MEETING_ASR_MODEL", "mlx-community/cohere-transcribe-2.0-bf16")
LANGUAGE = os.environ.get("MEETING_LANGUAGE", "fr")
# who speaks: a streaming Sortformer per track (bench/diarisation.md); "off" keeps one speaker per track
DIARIZATION = os.environ.get("MEETING_DIARIZATION", "on")
DIARIZATION_MODEL = os.environ.get("MEETING_DIARIZATION_MODEL", "mlx-community/diar_streaming_sortformer_4spk-v2.1-fp16")

LLM_MODEL = os.environ.get("MEETING_LLM_MODEL", "qwen4:35b-a3b")
OLLAMA_URL = os.environ.get("MEETING_OLLAMA_URL", "http://localhost:11434")
LLM_SEED = int(os.environ.get("MEETING_LLM_SEED", "42"))  # with temperature 0, the same question gets the same answer
LLM_NUM_CTX = int(os.environ.get("MEETING_LLM_NUM_CTX", "32768"))  # fixed, so that Ollama never truncates in silence
# where the issues go, and where the numbers cited in the meeting are looked up; empty for neither
GH_REPO = os.environ.get("MEETING_GH_REPO", "demarche-numerique/demarche.numerique.gouv.fr")
GRAPH_SETTING = "chiffres"  # graph/settings/<name>.json: the live meeting does everything; the other settings are for the benches
DASHBOARD_PORT = int(os.environ.get("MEETING_PORT", "8765"))
# the database `interroger` reads: a libpq connection string, ideally a read-only role on a copy, never production
DB_URL = os.environ.get("MEETING_DB_URL", "")
DB_TUNNEL = os.environ.get("MEETING_DB_TUNNEL", "")  # a shell command that opens the access, run by `meeting start`
DB_TIMEOUT_S = int(os.environ.get("MEETING_DB_TIMEOUT_S", "10"))
# an EXPLAIN above this refuses the query. The estimate does not predict time (a walk of the field
# tree is estimated at 9e8 and runs in 0.6 s): statement_timeout bounds the time, this only stops
# the absurd ones
DB_MAX_COST = float(os.environ.get("MEETING_DB_MAX_COST", "1e10"))
DB_COPY_END = os.environ.get("MEETING_DB_COPY_END", "")  # the last day the copy holds, YYYY-MM-DD; empty if unknown
QUERY_SETTING = os.environ.get("MEETING_QUERY_SETTING", "requetage-base")  # graph/settings/<name>.json
WAKE_WORD = os.environ.get("MEETING_WAKE_WORD", "OK ordinateur")  # said on the user's track before a spoken order
