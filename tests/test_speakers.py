from meeting_bot import speakers


def test_a_track_gives_a_certain_speaker_and_nothing_more():
    assert speakers.of_track("micro") == {"id": "spk-1", "source": "piste", "confidence": 1.0}
    assert speakers.of_track("sortie")["id"] == "spk-2"


def test_older_names_labels_and_ids_all_lead_to_the_same_speaker():
    assert {speakers.speaker_id(name) for name in ("moi", "micro", "spk-1", "Locuteur 1")} == {"spk-1"}
    assert speakers.speaker_id("les autres") == "spk-2"
    assert speakers.speaker_id("Aurélie") == "Aurélie"


def test_a_speaker_reads_as_a_numbered_voice_until_named():
    assert speakers.label("spk-2") == "Locuteur 2"
    assert speakers.label("les autres") == "Locuteur 2"
    assert speakers.label("spk-2", {"spk-2": "Aurélie"}) == "Aurélie"


def test_a_name_follows_a_merge():
    log = [{"type": "speaker_named", "speaker": "spk-2", "name": "Aurélie"}, {"type": "speakers_merged", "from": "spk-5", "into": "spk-2"}]
    assert speakers.names(log) == {"spk-2": "Aurélie", "spk-5": "Aurélie"}
