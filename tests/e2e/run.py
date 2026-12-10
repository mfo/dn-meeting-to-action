"""End-to-end test: play a synthetic French meeting into the capture devices and check what comes out.

`dialogue.txt` is spoken by the macOS voices. The "others" lines are played into BlackHole; the "me"
lines into a second loopback device standing in for the microphone, so the test is silent and needs
nobody to talk. Run with `uv run python tests/e2e/run.py`. It takes a few minutes.
"""
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
RATE = 16000
PAUSE_SECONDS = 0.9
OTHERS_DEVICE = "BlackHole 2ch"
ME_LOOPBACK_DEVICE = os.environ.get("E2E_ME_DEVICE", "Microsoft Teams Audio")

# said once in the dialogue, and a transcription that garbles them is not usable
EXPECTED_IN_TRANSCRIPT = {
    "les autres": ["instructeurs", "maquette", "jeudi", "courriel", "lecteur d'écran", "audit externe", "mercredi"],
    "moi": ["pièces justificatives", "statistiques", "asynchrone", "vendredi", "composant partagé", "lundi", "migration"],
}
EXPECTED_IN_NOTES = ["asynchrone", "maquette", "jeudi", "statistiques", "vendredi", "courriel", "lecteur d'écran", "lundi", "audit", "migration"]


def run(*command, **kwargs):
    return subprocess.run([str(part) for part in command], check=True, **kwargs)


def speak(voice, text, path):
    aiff = path.with_suffix(".aiff")
    run("say", "-v", voice, "-o", aiff, text)
    run("ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", aiff, "-ac", "1", "-ar", RATE, path)
    aiff.unlink()
    return sf.read(path, dtype="float32")[0]


def build_tracks():
    """One wav per speaker side, each silent while the other side talks."""
    tracks = {"others": [], "me": []}
    lines = [line.split("|", 2) for line in (HERE / "dialogue.txt").read_text().splitlines() if line.strip()]
    for index, (side, voice, text) in enumerate(lines):
        speech = speak(voice, text, WORK / f"line-{index:02d}.wav")
        pause = np.zeros(int(PAUSE_SECONDS * RATE), dtype="float32")
        for name, track in tracks.items():
            track += [speech if name == side else np.zeros_like(speech), pause]
    paths = {}
    for name, chunks in tracks.items():
        paths[name] = WORK / f"{name}.wav"
        sf.write(paths[name], np.concatenate(chunks), RATE, subtype="PCM_16")
    return paths, len(np.concatenate(tracks["me"])) / RATE


def plain(text):
    text = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"\s+", " ", "".join(char for char in text if not unicodedata.combining(char)))


def check(condition, message, failures):
    print(("  ok   " if condition else "  FAIL ") + message)
    if not condition:
        failures.append(message)


def main():
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    print("Synthèse de la réunion…")
    paths, duration = build_tracks()
    print(f"  {duration:.0f} s de réunion")

    env = os.environ | {"MEETING_HOME": str(WORK / "meetings"), "MEETING_ME_DEVICE": ME_LOOPBACK_DEVICE}
    meeting = [sys.executable, "-m", "meeting_bot"]
    run(*meeting, "start", "Export PDF trop lent", env=env)
    time.sleep(1)
    print("Lecture dans les périphériques de capture…")
    players = [
        subprocess.Popen(["sox", "-q", str(paths[name]), "-t", "coreaudio", device])
        for name, device in (("others", OTHERS_DEVICE), ("me", ME_LOOPBACK_DEVICE))
    ]
    for player in players:
        player.wait()
    time.sleep(1)
    run(*meeting, "stop", env=env)

    meeting_dir = next((WORK / "meetings").glob("*-export-pdf-trop-lent"))
    transcript = (meeting_dir / "transcript.md").read_text()
    notes = (meeting_dir / "notes.md").read_text()
    actions = (meeting_dir / "actions.md").read_text()
    turns = re.findall(r"^\*\*\[(\d\d:\d\d:\d\d)\] (moi|les autres)\*\* : (.+)$", transcript, flags=re.M)

    failures = []
    print("Vérifications :")
    for speaker, words in EXPECTED_IN_TRANSCRIPT.items():
        said = plain(" ".join(text for _, who, text in turns if who == speaker))
        for word in words:
            check(plain(word) in said, f"transcript : « {word} » dit par {speaker}", failures)
    speakers = [who for _, who, _ in turns]
    changes = sum(1 for previous, following in zip(speakers, speakers[1:]) if previous != following)
    check(changes >= 14,f"transcript : les deux pistes sont entrelacées ({changes} changements de locuteur)", failures)
    check([stamp for stamp, _, _ in turns] == sorted(stamp for stamp, _, _ in turns), "transcript : horodatages croissants", failures)
    for word in EXPECTED_IN_NOTES:
        check(plain(word) in plain(notes), f"notes.md : mentionne « {word} »", failures)
    for section in ("## Résumé", "## Décisions", "## Actions", "## Questions ouvertes"):
        check(section in notes, f"notes.md : section {section}", failures)
    check("## Moi" in actions and "- [ ]" in actions, "actions.md : cases à cocher sous « Moi »", failures)
    check(plain("statistiques") in plain(actions.split("## Les autres")[0]), "actions.md : les statistiques sont à moi", failures)
    check(not (meeting_dir / "audio").exists(), "l'audio est supprimé après transcription", failures)

    print(f"\nDossier : {meeting_dir}")
    sys.exit(f"{len(failures)} vérification(s) en échec" if failures else 0)


if __name__ == "__main__":
    main()
