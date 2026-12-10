"""Word error rate of every bench/out/*.json against the FLEURS fr references."""
import json
import re
import unicodedata
from pathlib import Path

import jiwer

HERE = Path(__file__).resolve().parent
rows = json.loads((HERE / "data" / "fr" / "manifest.json").read_text())


def normalize(text):
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[’'`\-]", " ", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip() or "∅"


references = [normalize(row["ref"]) for row in rows]
audio_seconds = sum(row["dur"] for row in rows)

results = []
for path in sorted((HERE / "out").glob("*.json")):
    run = json.loads(path.read_text())
    wer = jiwer.wer(references, [normalize(hypothesis) for hypothesis in run["hyps"]]) * 100
    results.append((wer, path.stem, run))

print(f"{'model':28} {'WER %':>6} {'seconds':>8} {'x realtime':>10} {'peak GB':>8}")
for wer, name, run in sorted(results):
    print(f"{name:28} {wer:6.2f} {run['infer_s']:8.1f} {audio_seconds / run['infer_s']:10.0f} {run['peak_gb']:8.1f}")
