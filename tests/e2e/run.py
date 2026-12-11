"""End-to-end test: play a synthetic French meeting into the capture devices and check what comes out.

`dialogue.txt` is spoken by the macOS voices. The "others" lines are played into BlackHole; the "me"
lines into a second loopback device standing in for the microphone, so the test is silent and needs
nobody to talk. While it plays, the live assistant fills its dashboard; the test validates an action
there and has its issue drafted. Run with `uv run python tests/e2e/run.py`. It takes several minutes.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
WORK = HERE / "work"
RATE = 16000
PAUSE_SECONDS = 0.9
OTHERS_DEVICE = "BlackHole 2ch"
ME_LOOPBACK_DEVICE = os.environ.get("E2E_ME_DEVICE", "Microsoft Teams Audio")
DASHBOARD = "http://127.0.0.1:8799"  # not the default port: a real meeting's dashboard may be open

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


class Board:
    """The dashboard, driven the way its page does."""

    def __init__(self):
        with urllib.request.urlopen(DASHBOARD + "/", timeout=10) as response:
            self.token = re.search(r'const TOKEN = "(.+?)"', response.read().decode()).group(1)

    def call(self, path, body=None):
        data = json.dumps(body).encode() if body else None
        request = urllib.request.Request(DASHBOARD + path, data, {"X-Meeting-Token": self.token})
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read())

    def entries(self):
        return self.call("/api/state")["entries"]

    def wait(self, found, seconds, what):
        deadline = time.time() + seconds
        while time.time() < deadline:
            result = found(self.entries())
            if result:
                return result
            time.sleep(3)
        print(f"  (délai dépassé en attendant {what})")
        return None


def kinds(entries):
    return {entry["entry"]["type"] for entry in entries if entry["entry"]["state"] == "ouverte"}


def review_in_dashboard(failures):
    """While the capture still runs: wait for the entries, validate an action and have its issue drafted."""
    print("Tableau de bord…")
    board = Board()
    board.wait(lambda entries: {"decision", "action"} <= kinds(entries), 240, "une décision et une action")
    entries = board.entries()
    check("decision" in kinds(entries), "tableau de bord : une décision est relevée pendant la réunion", failures)
    check("action" in kinds(entries), "tableau de bord : une action est relevée pendant la réunion", failures)
    # the spoken order may already have validated one of them: take an action that can still get a draft
    action = next((e for e in entries if e["entry"]["type"] == "action" and e["waiting"] and not e.get("draft")), None)
    if not action:
        return None
    entry_id = action["entry"]["id"]
    if action["waiting"] == "decision":
        board.call(f"/api/entries/{entry_id}", {"action": "valider"})
    board.call(f"/api/entries/{entry_id}", {"action": "preparer"})
    drafted = board.wait(lambda es: next((e for e in es if e["entry"]["id"] == entry_id and e.get("draft")), None), 300, "le brouillon")
    check(bool(drafted), "tableau de bord : l'action validée a un brouillon d'issue", failures)
    state = board.call("/api/state")
    check(len(state["chapters"]) >= 1 and bool(state["chapters"][0]["title"]), "tableau de bord : la réunion a un chapitre titré", failures)
    refined = board.wait(lambda es: [e for e in es if len(e["entry"]["versions"]) > 1 or e["entry"].get("proposal")], 240, "une entrée précisée")
    check(bool(refined), "tableau de bord : une entrée est précisée par la suite de la discussion", failures)
    return entry_id


def view(entries):
    return [(e["entry"]["id"], e["entry"]["text"], e["entry"]["state"], e["status"], bool(e.get("draft"))) for e in entries]


def replay_from_sound(meeting, env, meeting_dir, journal, live_state, failures):
    """After the meeting: the film gives the live state back, and the sound alone gives the live turns back."""
    os.environ.update({key: env[key] for key in ("MEETING_HOME", "MEETING_GH", "MEETING_GH_REPO")})
    from meeting_bot.assistant import assist as assistant

    film = assistant.open_run(meeting_dir, effects=False).snapshot()
    check(live_state is not None and view(film["entries"]) == view(live_state["entries"]),
          "film : le journal seul redonne l'état final du direct", failures)  # fmt: skip

    print("Retraitement depuis le son…")
    run(*meeting, "reprocess", meeting_dir, "--from", "transcription", env=env)
    replay_dir = meeting_dir / "replays" / "base-transcription"
    again = [json.loads(line) for line in (replay_dir / "journal.jsonl").read_text().splitlines()]
    said = lambda events: [(e["turn"]["speaker"], e["turn"]["text"]) for e in events if e["type"] == "turn"]
    check(said(again) == said(journal), f"retraitement : mêmes tours qu'en direct ({len(said(again))} contre {len(said(journal))})", failures)
    report = (replay_dir / "rapport.md").read_text()
    check("Délai entre une phrase" in report and "Vitesse d'écoute soutenable" in report, "retraitement : rapport de retard produit", failures)
    run(*meeting, "evaluate", meeting_dir, "base", env=env)
    evaluation = (meeting_dir / "replays" / "base-analyse" / "evaluation.md").read_text()
    check("Entrées validées par la personne retrouvées" in evaluation, "retraitement : évaluation contre les clics produite", failures)
    print(evaluation.split("##")[0].strip())


def main():
    shutil.rmtree(WORK, ignore_errors=True)
    WORK.mkdir(parents=True)
    print("Synthèse de la réunion…")
    paths, duration = build_tracks()
    print(f"  {duration:.0f} s de réunion")

    env = os.environ | {
        "MEETING_HOME": str(WORK / "meetings"), "MEETING_ME_DEVICE": ME_LOOPBACK_DEVICE,
        "MEETING_PORT": DASHBOARD.rsplit(":", 1)[1], "MEETING_GH": "/usr/bin/false", "MEETING_GH_REPO": "",
    }  # fmt: skip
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
    failures, drafted_id, live_state = [], None, None
    try:
        try:
            drafted_id = review_in_dashboard(failures)
        except Exception as error:  # the capture must be stopped whatever the dashboard did
            check(False, f"tableau de bord : {error!r}", failures)
        run(*meeting, "stop", env=env)
        live_state = Board().call("/api/state")  # the assistant stays up after the meeting: its last word on the state
    finally:
        assistant = WORK / "meetings" / ".assistant.json"
        if assistant.exists():
            subprocess.run(["kill", str(json.loads(assistant.read_text())["pid"])], check=False)

    meeting_dir = next((WORK / "meetings").glob("*-export-pdf-trop-lent"))
    transcript = (meeting_dir / "transcript.md").read_text()
    notes = (meeting_dir / "notes.md").read_text()
    actions = (meeting_dir / "actions.md").read_text()
    turns = re.findall(r"^\*\*\[(\d\d:\d\d:\d\d)\] (moi|les autres)\*\* : (.+)$", transcript, flags=re.M)

    print("Vérifications :")
    draft = meeting_dir / "propositions" / f"{drafted_id}.md"
    check(draft.is_file() and draft.read_text().startswith("# "), "le brouillon d'issue est dans propositions/", failures)
    entries = (meeting_dir / "entrees.md").read_text() if (meeting_dir / "entrees.md").is_file() else ""
    # the order is said twice in the meeting: the loopback device garbles some of what goes through it
    journal = [json.loads(line) for line in (meeting_dir / "assistant" / "journal.jsonl").read_text().splitlines()]
    done = [event["done"] for event in journal if event["type"] == "understood"]
    check(any("validée" in result for result in done), f"voix : un ordre dicté pendant la réunion a été exécuté ({done})", failures)
    validated = entries.split("## Validées")[-1].split("## Non relues")[0]
    check("- Action" in validated, "entrees.md : l'action validée est transmise au compte rendu", failures)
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
    check(any((meeting_dir / "audio").glob("*/*.flac")), "le son est conservé après la réunion, compressé", failures)
    replay_from_sound(meeting, env, meeting_dir, journal, live_state, failures)

    print(f"\nDossier : {meeting_dir}")
    sys.exit(f"{len(failures)} vérification(s) en échec" if failures else 0)


if __name__ == "__main__":
    main()
