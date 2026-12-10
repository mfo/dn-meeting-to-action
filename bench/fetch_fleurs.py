"""Download the French FLEURS validation set and extract utterances with their reference transcripts."""
import io
import json
import sys
import urllib.request
from pathlib import Path

import pyarrow.parquet as pq
import soundfile as sf

URL = "https://huggingface.co/datasets/google/fleurs/resolve/refs%2Fconvert%2Fparquet/fr_fr/validation/0000.parquet"
DATA = Path(__file__).resolve().parent / "data"
COUNT = int(sys.argv[1]) if len(sys.argv) > 1 else 80

(DATA / "fr").mkdir(parents=True, exist_ok=True)
parquet = DATA / "fleurs_fr_validation.parquet"
if not parquet.exists():
    urllib.request.urlretrieve(URL, parquet)

rows = []
for batch in pq.ParquetFile(parquet).iter_batches(batch_size=20):
    for row in batch.to_pylist():
        if len(rows) == COUNT:
            break
        samples, rate = sf.read(io.BytesIO(row["audio"]["bytes"]))
        wav = DATA / "fr" / f"{len(rows):03d}.wav"
        sf.write(wav, samples, rate, subtype="PCM_16")
        rows.append({"wav": str(wav), "ref": row["raw_transcription"], "dur": len(samples) / rate})

(DATA / "fr" / "manifest.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
print(f"{len(rows)} utterances, {sum(row['dur'] for row in rows):.0f} s")
