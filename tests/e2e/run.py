"""End-to-end test: play a synthetic French meeting into the capture devices and check what comes out.

`dialogue.txt` is spoken by the macOS voices. The "others" lines are played into BlackHole; the "me"
lines into a second loopback device standing in for the microphone, so the test is silent and needs
nobody to talk. While it plays, the live assistant fills its dashboard; the test validates an action
there and has its issue drafted. Run with `uv run python tests/e2e/run.py`. It takes several minutes.
"""
import difflib
import itertools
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
EXPECTED_IN_TRANSCRIPT = ["instructeurs", "maquette", "jeudi", "courriel", "lecteur d'écran", "audit externe", "mercredi",
                          "pièces justificatives", "statistiques", "asynchrone", "vendredi", "composant partagé", "lundi", "migration"]
MIN_PURITY = 0.9  # share of utterances the diarisation puts on the right person of the dialogue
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
    return {entry["kind"] for entry in entries if entry["kind"] and entry["entry"]["state"] == "ouverte"}


def card(entries, kind, *words, drafted=False):
    return next((e for e in entries if e["kind"] == kind and e["entry"]["state"] == "ouverte" and (e.get("draft") or not drafted)
                 and all(plain(word) in plain(e["entry"]["text"] + " " + (e.get("draft") or "")) for word in words)), None)  # fmt: skip


def review_in_dashboard(failures):
    """While the meeting runs: wait for an issue and a mail, drafted in the background, then handle them."""
    print("Tableau de bord…")
    board = Board()
    board.wait(lambda entries: {"issue", "mail"} <= kinds(entries), 300, "une issue et un mail")
    entries = board.entries()
    check("issue" in kinds(entries), "tableau de bord : une issue est proposée pendant la réunion", failures)
    check("mail" in kinds(entries), "tableau de bord : un mail est proposé pendant la réunion", failures)
    issue = board.wait(lambda es: card(es, "issue", drafted=True), 300, "une issue rédigée en arrière-plan")
    check(bool(issue), "tableau de bord : une issue est rédigée sans qu'on le demande", failures)
    mail = board.wait(lambda es: card(es, "mail", drafted=True), 300, "un mail rédigé en arrière-plan")
    check(bool(mail and mail["fields"]["subject"] and mail["fields"]["body"]), "tableau de bord : un mail rédigé a un objet et un corps", failures)
    if mail:
        board.call(f"/api/entries/{mail['entry']['id']}", {"action": "mail_ouvert"})
    others = [e for e in board.entries() if e["kind"] and not (issue and e["entry"]["id"] == issue["entry"]["id"]) and e["status"] not in ("mail_ouvert", "redaction") and "pas_utile" in e["gestures"]]
    if others:
        board.call(f"/api/entries/{others[-1]['entry']['id']}", {"action": "pas_utile"})
    state = board.call("/api/state")
    check(len(state["chapters"]) >= 1 and bool(state["chapters"][0]["title"]), "tableau de bord : la réunion a un chapitre titré", failures)
    return issue["entry"]["id"] if issue else None


def diarised(journal):
    """How many voices the live meeting found, and the share of utterances on the right person of the dialogue."""
    lines = [line.split("|") for line in (HERE / "dialogue.txt").read_text().splitlines() if line.strip()]
    said = [e for e in journal if e["type"] == "utterance"]
    pairs = []
    for utterance in said:
        score, person = max((difflib.SequenceMatcher(None, plain(utterance["text"]), plain(line[2])).ratio(), line[1]) for line in lines)
        if score >= 0.5:
            pairs.append((utterance["speaker"]["id"], person))
    found, people = sorted({v for v, _ in pairs}), sorted({p for _, p in pairs})
    best = max((sum(dict(zip(found, chosen)).get(v) == p for v, p in pairs) for chosen in itertools.permutations(people, min(len(people), len(found)))), default=0)
    return len({e["speaker"]["id"] for e in said}), best / len(pairs) if pairs else 0.0


def view(entries):
    return [(e["entry"]["id"], e["entry"]["text"], e["entry"]["state"], e["status"], bool(e.get("draft"))) for e in entries]


def replay_from_sound(meeting, env, meeting_dir, journal, live_state, failures):
    """After the meeting: the film gives the live state back, and the sound alone gives the live turns back."""
    os.environ.update({key: env[key] for key in ("MEETING_HOME", "MEETING_GH", "MEETING_GH_REPO")})
    from meeting_bot.assistant import assist as assistant

    film = assistant.open_run(meeting_dir, effects=False).snapshot()
    check(live_state is not None and view(film["entries"]) == view(live_state["entries"]),
          "film : le journal seul redonne l'état final du direct", failures)  # fmt: skip
    found = card(film["entries"], "mail", "recette") or card(film["entries"], "mail", "migration")
    check(bool(found), "analyse : l'annonce de la migration de la recette devient un mail", failures)

    print("Retraitement depuis le son…")
    run(*meeting, "reprocess", meeting_dir, "--from", "transcription", env=env)
    replay_dir = meeting_dir / "replays" / "actions-transcription"
    again = [json.loads(line) for line in (replay_dir / "journal.jsonl").read_text().splitlines()]
    said = lambda events: [(e["turn"]["speaker"], e["turn"]["text"]) for e in events if e["type"] == "turn"]
    check(said(again) == said(journal), f"retraitement : mêmes tours qu'en direct ({len(said(again))} contre {len(said(journal))})", failures)
    report = (replay_dir / "rapport.md").read_text()
    check("Délai entre une phrase" in report and "Vitesse d'écoute soutenable" in report, "retraitement : rapport de retard produit", failures)
    run(*meeting, "evaluate", meeting_dir, "actions", env=env)
    evaluation = (meeting_dir / "replays" / "actions-analyse" / "evaluation.md").read_text()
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
    turns = re.findall(r"^\*\*\[(\d\d:\d\d:\d\d)\] (Locuteur \d)\*\* : (.+)$", transcript, flags=re.M)

    print("Vérifications :")
    draft = meeting_dir / "propositions" / f"{drafted_id}.md"
    check(draft.is_file() and draft.read_text().startswith("# "), "le brouillon d'issue est dans propositions/", failures)
    entries = (meeting_dir / "entrees.md").read_text() if (meeting_dir / "entrees.md").is_file() else ""
    # the order is said twice in the meeting: the loopback device garbles some of what goes through it
    journal = [json.loads(line) for line in (meeting_dir / "assistant" / "journal.jsonl").read_text().splitlines()]
    done = [event["done"] for event in journal if event["type"] == "understood"]
    check(any("retenue" in result for result in done), f"voix : un ordre dicté pendant la réunion a été exécuté ({done})", failures)
    done_cards = entries.split("## Faites")[-1].split("## Pas utiles")[0]
    check("mail ouvert" in done_cards, "entrees.md : le mail ouvert est transmis au compte rendu, rangé par chapitre", failures)
    check("## Pas utiles" in entries and "## Non traitées" in entries, "entrees.md : pas utiles et non traitées à part", failures)
    check(any(e["type"] == "action" and e["kind"] == "pas_utile" for e in journal), "journal : un geste « pas utile » est enregistré", failures)
    said = plain(" ".join(text for _, _, text in turns))
    for word in EXPECTED_IN_TRANSCRIPT:
        check(plain(word) in said, f"transcript : « {word} »", failures)
    voices, purity = diarised(journal)
    check(voices == 3, f"diarisation : trois voix trouvées ({voices})", failures)
    check(purity >= MIN_PURITY, f"diarisation : {purity:.0%} des prises de parole attribuées à la bonne personne", failures)
    speakers = [who for _, who, _ in turns]
    changes = sum(1 for previous, following in zip(speakers, speakers[1:]) if previous != following)
    check(changes >= 14,f"transcript : les deux pistes sont entrelacées ({changes} changements de locuteur)", failures)
    check([stamp for stamp, _, _ in turns] == sorted(stamp for stamp, _, _ in turns), "transcript : horodatages croissants", failures)
    for word in EXPECTED_IN_NOTES:
        check(plain(word) in plain(notes), f"notes.md : mentionne « {word} »", failures)
    for section in ("## Résumé", "## Décisions", "## Actions faites", "## Questions ouvertes"):
        check(section in notes, f"notes.md : section {section}", failures)
    check("## Moi" not in actions and "## Les autres" not in actions, "actions.md : plus de sections « Moi » ni « Les autres »", failures)
    check("- [x]" in actions and "## Non traitées" in actions, "actions.md : les actions faites cochées, les autres à part", failures)
    check(any((meeting_dir / "audio").glob("*/*.flac")), "le son est conservé après la réunion, compressé", failures)
    replay_from_sound(meeting, env, meeting_dir, journal, live_state, failures)

    print(f"\nDossier : {meeting_dir}")
    sys.exit(f"{len(failures)} vérification(s) en échec" if failures else 0)


if __name__ == "__main__":
    main()
