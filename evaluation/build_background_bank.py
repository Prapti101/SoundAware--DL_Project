"""Build app/assets/background_embeddings.npy from ESC-50 (folds 1-3).

These YAMNet embeddings of everyday sounds are used by custom sounds to:
  * centre the embeddings (so similarity focuses on what makes a sound special)
  * choose a threshold that everyday sounds do not reach.

Usage:  python evaluation/build_background_bank.py --esc50 path/to/ESC-50
"""
import argparse
import csv
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.audio_utils import load_audio_file, rms  # noqa: E402
from app.model import WINDOW_SAMPLES, get_model  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--esc50", required=True)
    ap.add_argument("--folds", default="1,2,3")
    args = ap.parse_args()
    folds = {int(f) for f in args.folds.split(",")}
    esc = Path(args.esc50)
    rows = [r for r in csv.DictReader(open(esc / "meta" / "esc50.csv")) if int(r["fold"]) in folds]
    model = get_model()
    embs = []
    for i, r in enumerate(rows):
        wav = load_audio_file(str(esc / "audio" / r["filename"]))
        ends = range(WINDOW_SAMPLES, wav.size + 1, 4000)
        wins = [wav[e - WINDOW_SAMPLES:e] for e in ends]
        loudest = max(wins, key=rms)          # the window where the sound is
        embs.append(model.run(loudest)[1].mean(axis=0))
        if i % 200 == 0:
            print(f"{i}/{len(rows)}")
    out = ROOT / "app" / "assets" / "background_embeddings.npy"
    out.parent.mkdir(parents=True, exist_ok=True)
    np.save(out, np.stack(embs).astype(np.float16))
    print("saved", out, len(embs))


if __name__ == "__main__":
    main()
