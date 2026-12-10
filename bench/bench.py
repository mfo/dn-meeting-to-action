"""Transcribe the FLEURS fr sample with one mlx-audio model; write hypotheses and timings.

Usage: bench.py <hugging face repo> <name>   (writes bench/out/<name>.json)
"""
import inspect
import json
import sys
import time
from pathlib import Path

import mlx.core as mx
from mlx_audio.stt.utils import load_model

HERE = Path(__file__).resolve().parent
model_id, name = sys.argv[1], sys.argv[2]
rows = json.loads((HERE / "data" / "fr" / "manifest.json").read_text())

started = time.time()
model = load_model(model_id)
load_seconds = time.time() - started

kwargs = {"language": "fr"} if "language" in inspect.signature(model.generate).parameters else {}


def text_of(result):
    return result.text if hasattr(result, "text") else "".join(part.text for part in result)


text_of(model.generate(rows[0]["wav"], **kwargs))  # warm-up, not timed

hypotheses, started = [], time.time()
for row in rows:
    try:
        hypotheses.append(text_of(model.generate(row["wav"], **kwargs)).strip())
    except Exception as error:  # keep going: an empty hypothesis scores as all deletions
        print("ERR", row["wav"], repr(error), file=sys.stderr)
        hypotheses.append("")
infer_seconds = time.time() - started

(HERE / "out").mkdir(exist_ok=True)
(HERE / "out" / f"{name}.json").write_text(
    json.dumps(
        {
            "model": model_id,
            "load_s": round(load_seconds, 1),
            "infer_s": round(infer_seconds, 1),
            "peak_gb": round(mx.get_peak_memory() / 1e9, 1),
            "hyps": hypotheses,
        },
        ensure_ascii=False,
        indent=1,
    )
)
print(f"{model_id}: {infer_seconds:.1f} s, peak {mx.get_peak_memory() / 1e9:.1f} GB")
