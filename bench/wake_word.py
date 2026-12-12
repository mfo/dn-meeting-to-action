"""How often the wake word survives transcription: macOS voices say orders, the meeting's model transcribes them.

Run with `uv run python bench/wake_word.py`. Synthetic voices only: a real voice in a real room will do worse.
"""
import subprocess
import tempfile
from pathlib import Path

import soundfile as sf

from meeting_bot import config, transcribe
from meeting_bot.assistant import events

VOICES = ["Thomas", "Jacques", "Aurélie", "Amélie"]
ORDERS = ["valide le ticket un", "complète l'entrée deux avec ce que je viens de dire", "nouveau sujet, la recette", "prépare une issue pour l'entrée trois"]
LEADS = ["", "Donc voilà. ", "Attends deux secondes. "]


def main():
    model = transcribe.load_model()
    heard = total = 0
    with tempfile.TemporaryDirectory() as folder:
        for voice in VOICES:
            for lead in LEADS:
                for order in ORDERS:
                    aiff, wav = Path(folder) / "say.aiff", Path(folder) / "say.wav"
                    subprocess.run(["say", "-v", voice, "-o", aiff, f"{lead}{config.WAKE_WORD}, {order}."], check=True)
                    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", aiff, "-ac", "1", "-ar", "16000", wav], check=True)
                    text = transcribe.text_of(model, sf.read(wav, dtype="float32")[0])
                    found = events.spoken_order(events.Turn(0, 1, "spk-1", text), config.WAKE_WORD)
                    heard, total = heard + bool(found), total + 1
                    if not found:
                        print(f"  manqué ({voice}) : {text}")
    print(f"Mot d'appel « {config.WAKE_WORD} » reconnu dans {heard} phrases sur {total}.")


if __name__ == "__main__":
    main()
