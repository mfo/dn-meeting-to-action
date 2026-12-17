import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("detection_chiffres", Path(__file__).parents[1] / "bench" / "detection_chiffres.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

STARTS = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90]  # one turn every 10 s


def note(at, label):
    return {"at": at, "label": label, "reunion": "r", "horodatage": "", "forme": ""}


def test_a_detection_within_two_turns_finds_a_positive_and_counts_once():
    found, missed, false_alarms, outside = bench.match(
        [note(31, "positif"), note(85, "positif")], [{"at": 52, "envoye": True}, {"at": 55, "envoye": True}], STARTS)
    assert [f["at"] for f in found] == [31] and [m["at"] for m in missed] == [85]
    assert false_alarms == [] and [d["at"] for d in outside] == [55]


def test_a_detection_on_a_negative_is_a_false_alarm():
    found, missed, false_alarms, outside = bench.match([note(40, "negatif")], [{"at": 41}], STARTS)
    assert (found, missed, outside) == ([], [], []) and len(false_alarms) == 1
    assert bench.scores(found, missed, false_alarms)["precision"] == 0.0


def test_an_operation_on_a_known_entry_gives_its_delay_by_kind():
    events = [
        {"type": "chiffre_detecte", "entree": "e2", "forme": "question", "confiance": 0.8, "texte": "t"},
        {"type": "chiffre_route", "entree": "e2", "envoye": True, "motif": None},
        {"type": "operation", "op": "creer", "applied": True, "entry": "e1", "pos": 70.0},
        {"type": "operation", "op": "creer", "applied": True, "entry": "e2", "pos": 95.5},
    ]
    detections, delays = bench.read_run(events, [{"id": "e1", "at": 20.0, "type": "issue"}, {"id": "e2", "at": 60.0, "type": "chiffre"}])
    assert detections[0]["at"] == 60.0 and detections[0]["envoye"] is True
    assert delays == {"issue": [50.0], "chiffre": [35.5]}
