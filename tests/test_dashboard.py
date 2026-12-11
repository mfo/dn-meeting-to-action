"""The page's geometry, run in node: every row of the thread must sit on the same axis."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

PAGE = Path(__file__).parents[1] / "src" / "meeting_bot" / "assistant" / "dashboard.html"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the page's code")


def run(expression):
    text = PAGE.read_text()
    geometry = text[text.index("// ---- geometry") : text.index("// ---- end of geometry")]
    script = f"{geometry}\nconsole.log(JSON.stringify({expression}));"
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


def test_a_span_starts_at_its_share_of_the_axis():
    assert run("span(600, 900, 2400)") == {"left": 25, "width": 12.5}
    assert run("span(2300, 2600, 2400)")["width"] == pytest.approx(100 - 2300 / 24)  # never past the end


def test_a_chapter_and_the_entries_inside_it_line_up():
    chapter, mark = run("[span(840, 1110, 2526), span(900, 900, 2526)]")
    assert chapter["left"] <= mark["left"] <= chapter["left"] + chapter["width"]


def test_speech_is_the_share_of_each_slice_a_speaker_filled():
    turns = [{"speaker": "moi", "start": 0, "end": 30}, {"speaker": "les autres", "start": 30, "end": 60}, {"speaker": "moi", "start": 90, "end": 150}]
    assert run(f"speech({json.dumps(turns)}, 'moi', 240, 240, 4)") == [0.5, 0.5, 0.5, 0]
    assert run(f"speech({json.dumps(turns)}, 'moi', 240, 100, 4)") == [0.5, pytest.approx(10 / 60), 0, 0]  # nothing past now


def test_as_it_was_live_only_shows_the_chunks_already_analysed():
    steps = [{"first_start": 0, "last_end": 60, "ready": 80}, {"first_start": 60, "last_end": 120, "ready": 170}]
    seen = run(f"visibleSteps({json.dumps(steps)}, true, 150)")
    assert [s["first_start"] for s in seen["steps"]] == [0] and seen["working"] == [60, 120]
    assert len(run(f"visibleSteps({json.dumps(steps)}, false, 0)")["steps"]) == 2


def test_the_band_shows_the_end_of_a_long_turn():
    said = "Au début on parle d'autre chose. " * 10 + "Et la dernière phrase compte."
    shown = run(f"ending({json.dumps(said)}, 60)")
    assert shown.startswith("… ") and shown.endswith("Et la dernière phrase compte.") and len(shown) <= 62
    assert run("ending('Court.', 60)") == "Court."
