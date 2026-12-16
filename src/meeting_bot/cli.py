import argparse
import json
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from . import audio, capture, config, live, notes, transcribe


def notify(message):
    script = 'on run argv\ndisplay notification (item 1 of argv) with title "meeting-bot" sound name "Glass"\nend run'
    subprocess.run(["osascript", "-e", script, message], check=False, capture_output=True)


def process(meeting_dir, name, started_at):
    print(f"Transcription ({config.ASR_MODEL})…", flush=True)
    turns = transcribe.transcribe_meeting(meeting_dir, name, started_at)
    print(f"  {meeting_dir / 'transcript.md'} : {turns} tours de parole")
    # the sound is kept, compressed without loss: it is what every later reprocessing starts from
    for track in config.TRACKS.values():
        audio.compress(meeting_dir / "audio" / track)
    print(f"  Son conservé dans {meeting_dir / 'audio'}")
    if turns == 0:
        notify(f"{name} : aucune parole captée, pas de compte rendu.")
        raise SystemExit("Aucune parole captée : pas de compte rendu.")
    write_notes(meeting_dir, name)


def write_notes(meeting_dir, name):
    print(f"Compte rendu ({config.LLM_MODEL})…", flush=True)
    from .assistant import assist as assistant

    # with the assistant, follow-ups are picked in the dashboard; without it pi proposes them in the terminal
    reviewed = assistant.write_entries(meeting_dir)
    interactive = not reviewed and sys.stdin.isatty() and sys.stdout.isatty()
    if interactive:
        notify(f"{name} : le transcript est prêt, le compte rendu commence.")
    notes.write_notes(meeting_dir, interactive)
    print(f"  {meeting_dir / 'notes.md'}\n  {meeting_dir / 'actions.md'}")
    if reviewed:
        print(f"Pour relire les entrées ou préparer une issue : meeting dashboard {meeting_dir}")
    if not interactive:
        notify(f"{name} : le compte rendu est prêt.")


def follow_live():
    state = capture.current()
    if not state:
        raise SystemExit("Aucune capture en cours.")

    def running():
        now = capture.current()
        return bool(now) and now["dir"] == state["dir"] and capture.alive(now["pid"])

    print(f"Chargement du modèle ({config.ASR_MODEL})…", flush=True)
    path = live.run(Path(state["dir"]), state["name"], datetime.fromisoformat(state["started_at"]), running)
    print(f"Capture terminée. Transcript provisoire : {path}")


def has_sound(meeting_dir):
    return all(audio.segments(meeting_dir / "audio" / track) for track in config.TRACKS.values())


def language_of(meeting_dir):
    identity = meeting_dir / "meeting.json"
    return json.loads(identity.read_text()).get("language", config.LANGUAGE) if identity.is_file() else config.LANGUAGE


def reprocess(meeting_dir, setting_name, stage, run_options=None):
    """Recompute a meeting from a stage down, in a log of its own, and write its report."""
    from .assistant import process as stages, settings

    setting = settings.load(setting_name)
    stages.reconstruct(meeting_dir, setting)
    stage = stage or ("transcription" if has_sound(meeting_dir) and not stages.read_events(stages.source_log(meeting_dir))[1:] else "analyse")
    model = None
    if stage == "transcription":
        if not has_sound(meeting_dir):
            raise SystemExit(f"{meeting_dir} n'a plus de son : seul `--from analyse` est possible.")
        config.LANGUAGE = language_of(meeting_dir)
        print(f"Chargement du modèle de transcription ({config.ASR_MODEL})…", flush=True)
        model = transcribe.load_model()
    return stages.reprocess(meeting_dir, setting, stage, model, **(run_options or {}))


def reprocess_meeting(meeting_dir, setting_name, stage):
    from .assistant import process as stages

    run = reprocess(meeting_dir, setting_name, stage)
    print(f"Rapport : {stages.write_report(run, meeting_dir.name)}")
    return run


def evaluate_meeting(meeting_dir, setting_name):
    from .assistant import assist as assistant, process as stages

    candidate = reprocess(meeting_dir, setting_name, "analyse")
    stages.write_report(candidate, meeting_dir.name)
    reference = assistant.open_run(meeting_dir, effects=False).snapshot()
    text = stages.evaluation(reference, candidate.snapshot(), meeting_dir.name)
    (candidate.directory / "evaluation.md").write_text(text)
    print(f"{text}\nÉvaluation : {candidate.directory / 'evaluation.md'}")


def replay_meeting(meeting_dir, setting_name, stage, film):
    """Open the dashboard on a meeting's past: the film of its own log, or a reprocessing running in the background."""
    from .assistant import assist as assistant, process as stages, settings

    setting = settings.load(setting_name)
    stages.reconstruct(meeting_dir, setting)
    if film:
        run = assistant.open_run(meeting_dir, effects=False)
        run.info["finished"] = True
        print(f"Tableau de bord : {assistant.serve(run, meeting_dir.name, 'film', meeting_dir)}\nCtrl+C pour arrêter.", flush=True)
        return stay_up()
    from .assistant.run import Run

    stage = stage or "analyse"
    header = {"source": str(stages.source_log(meeting_dir)), "from": stage, "name": meeting_dir.name}
    source = stages.read_events(stages.source_log(meeting_dir))
    header["reconstructed"] = stage == "analyse" and bool(source and source[0].get("reconstructed"))
    run = assistant.wire(Run(stages.reprocess_dir(meeting_dir, setting, stage), setting, simulated=True, header=header), meeting_dir / "replays")
    print(f"Tableau de bord : {assistant.serve(run, meeting_dir.name, 'rejeu', meeting_dir)}\nCtrl+C pour arrêter.", flush=True)

    def background():  # the processing runs ahead on its own, as fast as the model goes, wherever the viewer listens
        try:
            clicks = stages.Clicks(run, source)
            if stage == "transcription":
                config.LANGUAGE = language_of(meeting_dir)
                stages.process_audio(run, meeting_dir, transcribe.load_model(), clicks)
            else:
                stages.process_turns(run, stages.source_turns(source), clicks)
            stages.write_report(run, meeting_dir.name)
        except Exception as error:
            run.info["error"] = f"Le retraitement s'est arrêté : {error}"

    if not run.info.get("finished"):  # already computed once: only to be looked at
        threading.Thread(target=background, daemon=True).start()
    stay_up()


def reopen_dashboard(meeting_dir):
    from .assistant import assist as assistant, process as stages

    if not stages.source_log(meeting_dir).is_file():
        raise SystemExit(f"{meeting_dir} n'a pas de journal. `meeting replay {meeting_dir}` en reconstruit un.")
    run = assistant.open_run(meeting_dir)
    run.info["finished"] = True
    print(f"Tableau de bord : {assistant.serve(run, meeting_dir.name, 'direct', meeting_dir)}\nCtrl+C pour arrêter.", flush=True)
    stay_up()


def stay_up():
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


def assist():
    """Started by `meeting start`: the live assistant of the running capture."""
    from .assistant import assist as assistant

    state = capture.current()
    if state:
        assistant.follow_capture(state)
        stay_up()


def watch():
    """Started by `meeting start`: checks the capture every half minute and notifies each new problem once."""
    state = capture.current()
    known = set()
    while state:
        time.sleep(30)
        now = capture.current()
        if not now or now["dir"] != state["dir"]:
            return
        found = set(capture.problems(state))
        for problem in found - known:
            notify(f"{state['name']} : {problem}")
        known = found


def transcribe_again(meeting_dir):
    """Finish a meeting whose `stop` failed halfway: its audio is still there."""
    if not has_sound(meeting_dir):
        raise SystemExit(f"Pas d'audio dans {meeting_dir} : il n'y a rien à retranscrire.")
    identity = meeting_dir / "meeting.json"
    known = json.loads(identity.read_text()) if identity.is_file() else {}
    started_at = datetime.fromisoformat(known["started_at"]) if known else datetime.fromtimestamp(meeting_dir.stat().st_mtime)
    config.LANGUAGE = known.get("language", config.LANGUAGE)  # an imported recording may be in another language
    process(meeting_dir, known.get("name", meeting_dir.name), started_at)


def main():
    parser = argparse.ArgumentParser(prog="meeting", description="Assistant de réunion local.")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", help="démarre la capture des deux pistes")
    start.add_argument("name", help="nom de la réunion")
    start.add_argument("--no-assistant", action="store_true", help="capture seule, sans analyse ni tableau de bord")
    commands.add_parser("stop", help="arrête la capture, transcrit et rédige le compte rendu")
    redo = commands.add_parser("notes", help="rédige à nouveau le compte rendu d'une réunion déjà transcrite")
    redo.add_argument("dir", type=Path, help="dossier de la réunion")
    commands.add_parser("live", help="affiche la transcription de la capture en cours, au fil de l'eau")
    for name, text in (("replay", "rejoue une réunion dans le tableau de bord, son compris"), ("reprocess", "recalcule une réunion à partir d'un étage, sans tableau de bord")):
        command = commands.add_parser(name, help=text)
        command.add_argument("dir", type=Path, help="dossier de la réunion")
        command.add_argument("--setting", default=config.GRAPH_SETTING, help="réglage du graphe (graph/settings/<nom>.json)")
        command.add_argument("--from", dest="stage", choices=("transcription", "analyse"), help="étage d'où repartir : le son, ou les tours déjà transcrits")
        if name == "replay":
            command.add_argument("--film", action="store_true", help="revoir la réunion telle qu'elle a été vécue, clics compris, sans rien recalculer")
    judge = commands.add_parser("evaluate", help="compare un retraitement à ce que vous avez validé ou écarté")
    judge.add_argument("dir", type=Path, help="dossier de la réunion")
    judge.add_argument("setting", help="réglage du graphe à évaluer")
    board = commands.add_parser("dashboard", help="rouvre le tableau de bord d'une réunion enregistrée avec l'assistant")
    board.add_argument("dir", type=Path, help="dossier de la réunion")
    commands.add_parser("assist", help=argparse.SUPPRESS)
    again = commands.add_parser("transcribe", help="retranscrit une réunion dont l'audio existe encore, puis rédige")
    again.add_argument("dir", type=Path, help="dossier de la réunion")
    imported = commands.add_parser("import", help="fabrique une réunion d'entraînement à partir d'un fichier audio")
    imported.add_argument("file", type=Path, help="fichier audio ou vidéo, pour la piste des autres")
    imported.add_argument("name", help="nom de la réunion")
    imported.add_argument("--me", type=Path, help="second fichier, pour votre piste (sinon un léger bruit de fond)")
    imported.add_argument("--language", help="langue parlée, si ce n'est pas celle par défaut (fr, en…)")
    commands.add_parser("watch", help=argparse.SUPPRESS)
    commands.add_parser("status", help="indique si une capture est en cours")
    share = commands.add_parser("share", help="donne un lien en lecture seule vers le tableau de bord, par un tunnel ngrok")
    share.add_argument("url", nargs="?", help="adresse publique du tunnel, si ce n'est pas ngrok sur cette machine")
    args = parser.parse_args()

    config.HOME.mkdir(parents=True, exist_ok=True)
    folder = args.dir.expanduser().resolve() if hasattr(args, "dir") else None
    if args.command == "start":
        warning = capture.output_warning()
        meeting_dir = capture.start(args.name, assistant=not args.no_assistant)
        from . import database

        base = database.open_for_meeting(meeting_dir)
        if base:
            print(base)
        if warning:
            print(f"ATTENTION — {warning}")
            notify(warning)
        if not args.no_assistant:
            print(f"Tableau de bord : http://127.0.0.1:{config.DASHBOARD_PORT}/ (prêt dès que le modèle de transcription est chargé)")
        print(f"Capture en cours dans {meeting_dir}\nPrévenez les participants que la réunion est transcrite et que le son est conservé dans ce dossier.")
    elif args.command == "stop":
        from .assistant import assist as assistant

        from . import database

        opened = capture.current() or {}
        meeting_dir, name, started_at = capture.stop()
        database.close_access(opened.get("db_pid"), opened.get("db_program", ""))
        if assistant.STATE.exists() and not assistant.wait_finished(meeting_dir):
            print("L'assistant n'a pas fini d'analyser la réunion : le compte rendu part de ce qu'il a relevé jusqu'ici.")
        try:
            process(meeting_dir, name, started_at)
        except Exception as error:
            print(f"La suite a échoué ({error}). Le son est conservé : relancez avec `meeting transcribe {meeting_dir}`.")
            raise
    elif args.command == "notes":
        if not (folder / "transcript.md").is_file():
            raise SystemExit(f"Pas de transcript.md dans {folder}.")
        write_notes(folder, folder.name)
    elif args.command == "live":
        follow_live()
    elif args.command == "replay":
        replay_meeting(folder, args.setting, args.stage, args.film)
    elif args.command == "reprocess":
        reprocess_meeting(folder, args.setting, args.stage)
    elif args.command == "evaluate":
        evaluate_meeting(folder, args.setting)
    elif args.command == "share":
        from .assistant import assist as assistant

        print(f"Lien invité, en lecture seule : {assistant.share_link(args.url)}\nIl donne à voir toute la réunion : ne le passez qu'aux participants, et coupez le tunnel après.")
    elif args.command == "dashboard":
        reopen_dashboard(folder)
    elif args.command == "assist":
        assist()
    elif args.command == "transcribe":
        transcribe_again(folder)
    elif args.command == "import":
        meeting_dir = capture.import_audio(args.file.expanduser(), args.name, args.language, args.me and args.me.expanduser())
        print(f"Réunion d'entraînement prête : {meeting_dir}\nPour la transcrire et rédiger : meeting transcribe {meeting_dir}")
    elif args.command == "watch":
        watch()
    elif args.command == "status":
        state = capture.current()
        if state:
            minutes = int((datetime.now() - datetime.fromisoformat(state["started_at"])).total_seconds() // 60)
            print(f"Capture lancée il y a {minutes} min : {state['dir']}")
            found = capture.problems(state)
            for problem in found:
                print(f"ATTENTION — {problem}")
            if not found:
                print("L'enregistrement tourne, les autres participants sont entendus, la sortie son passe par BlackHole.")
        else:
            print("Aucune capture en cours.")
