"""Who speaks: an id per voice, filled for now from the track the sound came in on.

A track is a capture detail. The rest of the code only sees speaker ids, so that a diarisation can
fill the same field later without anything downstream changing.
"""
import re

# the track a sound came in on, and the names older logs and transcripts gave the two tracks
BY_TRACK = {"micro": "spk-1", "sortie": "spk-2", "moi": "spk-1", "les autres": "spk-2"}
LABEL = re.compile(r"(?:spk-|Locuteur )(\d+)")


def of_track(track):
    """The speaker of an utterance, as far as its track tells: certain, and nothing more."""
    return {"id": speaker_id(track), "source": "piste", "confidence": 1.0}


def speaker_id(name):
    """spk-N for a track name, a legacy name, a label or an id; any other name is kept as it is."""
    if name in BY_TRACK:
        return BY_TRACK[name]
    match = LABEL.fullmatch(name)
    return f"spk-{match.group(1)}" if match else name


def label(speaker, names=None):
    """What a person reads: the name given to this voice, else « Locuteur N »."""
    speaker = speaker_id(speaker)
    if names and speaker in names:
        return names[speaker]
    match = LABEL.fullmatch(speaker)
    return f"Locuteur {match.group(1)}" if match else speaker


def names(events, until=None):
    """What each voice is called after speaker_named and speakers_merged events, up to `until` in the meeting.

    A voice merged into another reads as that one: its name, or its « Locuteur N ».
    """
    named, into = {}, {}
    for event in events:
        if until is not None and event["pos"] > until:
            continue
        if event["type"] == "speakers_merged":
            into[event["from"]] = event["into"]
        elif event["type"] == "speaker_named":
            named[event["speaker"]] = event["name"]
    for gone in into:
        kept = into[gone]
        while kept in into and into[kept] != gone:
            kept = into[kept]
        named[gone] = named.get(kept) or label(kept)
    return named
