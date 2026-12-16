"""The page's own logic, run in node: the axis, the pile, the transcript, the mail link."""
import json
import shutil
import subprocess
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pytest

PAGE = Path(__file__).parents[1] / "src" / "meeting_bot" / "assistant" / "dashboard.html"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="node is needed to run the page's code")


def run(expression):
    text = PAGE.read_text()
    head = text[text.index("const DONE") : text.index("const ui =")]
    geometry = text[text.index("// ---- geometry") : text.index("// ---- end of geometry")]
    script = f"{head}\n{geometry}\nconsole.log(JSON.stringify({expression}));"
    return json.loads(subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True).stdout)


def card(number, born, status="brouillon", later=()):
    return {"entry": {"id": f"e{number}", "born": born}, "status": status, "clicks": [{"kind": "plus_tard", "pos": pos} for pos in later]}


def test_a_span_starts_at_its_share_of_the_axis():
    assert run("span(600, 900, 2400)") == {"left": 25, "width": 12.5}
    assert run("span(2300, 2600, 2400)")["width"] == pytest.approx(100 - 2300 / 24)  # never past the end


def test_the_pile_puts_new_cards_behind_and_a_card_put_off_under_the_others():
    cards = [card(1, 10), card(2, 20), card(3, 30, "issue_creee"), card(4, 40)]
    pile = run(f"pile({json.dumps(cards)}, null)")
    assert [c["entry"]["id"] for c in pile["open"]] == ["e1", "e2", "e4"] and [c["entry"]["id"] for c in pile["done"]] == ["e3"]
    cards[0] = card(1, 10, later=[50])
    assert [c["entry"]["id"] for c in run(f"pile({json.dumps(cards)}, null)")["open"]] == ["e2", "e4", "e1"]
    assert [c["entry"]["id"] for c in run(f"pile({json.dumps(cards)}, 'e4')")["open"]] == ["e4", "e2", "e1"]  # brought forward from the band


def test_the_transcript_under_the_bar_starts_with_the_last_line_said():
    turns = [{"start": s} for s in (0, 30, 70, 100)]
    assert [t["start"] for t in run(f"newestFirst({json.dumps(turns)})")] == [100, 70, 30, 0]


def test_the_timeline_shows_the_chapter_of_the_line_being_read():
    chapters = [{"id": "c1", "start": 0}, {"id": "c2", "start": 60}, {"id": "c3", "start": 300}]
    assert run(f"chapterAt({json.dumps(chapters)}, 70)")["id"] == "c2"
    assert run(f"chapterAt({json.dumps(chapters)}, 0)")["id"] == "c1" and run(f"chapterAt([], 5)") is None


def test_the_passage_around_a_card_keeps_three_lines_on_each_side():
    turns = [{"start": s} for s in range(0, 100, 10)]
    shown = run(f"around({json.dumps(turns)}, 52, 3, 3)")
    assert [t["start"] for t in shown["lines"]] == [20, 30, 40, 50, 60, 70, 80] and shown["index"] == 5


def test_a_mail_link_carries_every_field_and_leaves_the_empty_ones_out():
    link = run("""mailto({to: "support@exemple.fr, jacques@exemple.fr", cc: "", bcc: "chef@exemple.fr", subject: "Export PDF : prévenir ?", body: "Bonjour,\\n\\nÀ bientôt"})""")
    url = urlparse(link)
    assert url.scheme == "mailto" and unquote(url.path) == "support@exemple.fr,jacques@exemple.fr"
    query = parse_qs(url.query)
    assert "cc" not in query and query["bcc"] == ["chef@exemple.fr"] and query["subject"] == ["Export PDF : prévenir ?"]
    assert query["body"] == ["Bonjour,\r\n\r\nÀ bientôt"]
    assert run("mailto({to: '', subject: 'Seul'})") == "mailto:?subject=Seul"


def test_a_spoken_order_shows_from_when_it_was_said_and_not_before():
    orders = [{"pos": 100, "heard": "écarte la une"}]
    assert run(f"echoAt({json.dumps(orders)}, 0, 12)") is None  # the film no longer shows it from the start
    assert run(f"echoAt({json.dumps(orders)}, 105, 12)")["heard"] == "écarte la une"
    assert run(f"echoAt({json.dumps(orders)}, 130, 12)") is None


def test_a_voice_reads_as_its_name_or_its_number_and_a_card_keeps_its_label():
    assert run("labelOf('spk-2', {})") == "Locuteur 2" and run("labelOf('spk-2', {'spk-2': 'Aurélie'})") == "Aurélie"
    assert run("pick(YES, 'e3')") == run("pick(YES, 'e3')") and run("pick(YES, 'e3')") in ["✅ APPROVED", "LGTM", "Let's ship to prod", "The velocity is vertical"]


def test_a_name_shows_from_when_it_was_given_and_an_unsure_voice_says_so():
    voices = [{"pos": 100, "type": "speaker_named", "speaker": "spk-2", "name": "Aurélie"}, {"pos": 200, "type": "speakers_merged", "from": "spk-4", "into": "spk-2"}]
    assert run(f"speakerNames({json.dumps(voices)}, 50)") == {}
    assert run(f"speakerNames({json.dumps(voices)}, 250)") == {"spk-2": "Aurélie", "spk-4": "Aurélie"}
    assert run("labelOf('spk-3', {}, 0.3)") == "Locuteur 3 ?" and run("labelOf('spk-3', {}, 0.9)") == "Locuteur 3"


def test_a_number_from_the_base_reads_in_one_line_and_never_shows_one_it_does_not_have():
    answer = {"etat": "chiffre", "question": "q", "result": {"count": 1, "header": ["deposes"], "rows": [["21353"]]}}
    assert run(f"numberLine({json.dumps(answer)})").replace(" ", " ") == "21 353 deposes"
    two = {**answer, "result": {"count": 1, "header": ["decisions", "part_acceptes_pct"], "rows": [["86226", "81.6"]]}}
    assert run(f"numberLine({json.dumps(two)})").replace(" ", " ") == "86 226 decisions · 81,6 part acceptes pct"
    assert run("numberLine(null)") == "Recherche dans la base…"
    assert run('numberLine({etat: "a_preciser", raison: "quelle démarche ?"})') == "À préciser : quelle démarche ?"
    assert run('numberLine({etat: "sans_reponse", raison: "aucune base joignable"})') == "Pas de réponse : aucune base joignable"
    assert run('numberLine({etat: "chiffre", result: {count: 3, header: ["x"], rows: []}})') == "3 lignes"
    assert run('numberLine({etat: "chiffre", result: {count: 1, withheld: "résultat retenu : données personnelles"}})') == "résultat retenu : données personnelles"
