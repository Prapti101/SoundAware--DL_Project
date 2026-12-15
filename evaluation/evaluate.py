"""Evaluate SoundAware honestly: tune on one set of clips, report on another.

Data sources (use one or both):
  --esc50 PATH   ESC-50 dataset. Folds 1-3 = TUNE set, folds 4-5 = TEST set.
                 ESC-50 only covers: knock (door_wood_knock), baby_cry
                 (crying_baby) and siren. All other ESC-50 classes are used as
                 "negative" clips (sounds that should NOT alert).
  --own PATH     Your own recordings, laid out like this:
                     PATH/tune/doorbell/*.wav   PATH/test/doorbell/*.wav
                     PATH/tune/knock/...        PATH/test/knock/...
                     ... baby_cry, smoke_alarm, siren ...
                     PATH/tune/negative/*.wav   PATH/test/negative/*.wav
                 Never put the same recording in both tune and test.
                 Optional PATH/onsets.csv with columns  file,onset_s  gives the
                 exact moment the sound starts (for the delay measurement).

What it does:
  1. Runs YAMNet over every clip with exactly the app's windows (0.975 s, hop 0.25 s).
  2. TUNE: for each sound with tune examples, tries thresholds 0.05..0.95 and
     keeps the one with the best F1 score (same smoothing + event grouping as the app).
  3. TEST: applies those thresholds to the TEST clips and reports, per sound:
       precision, recall, false alerts (count and per hour), delay.
  4. --save-thresholds writes the tuned thresholds to config/thresholds.json,
     which the app then uses.

Clip-level definitions (for sound S):
  TP  = a clip of S that produced at least one S alert
  FN  = a clip of S with no S alert
  FP  = a clip that is NOT S but produced an S alert (a false alert clip)
  false alerts/hour = number of S alerts on non-S clips / hours of non-S audio
  delay = time of first S alert - time the sound starts (onset). Onsets are
          estimated from loudness unless onsets.csv gives them.

Usage:
  python evaluation/evaluate.py --esc50 data/ESC-50 --own my_recordings --save-thresholds
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.audio_utils import load_audio_file  # noqa: E402
from app.detector import Engine, analyze_clip  # noqa: E402
from app.events import EventTracker  # noqa: E402
from app.model import SAMPLE_RATE, get_model  # noqa: E402
from app.sounds import CONFIG_PATH, SOUNDS  # noqa: E402

ESC50_MAP = {"door_wood_knock": "knock", "crying_baby": "baby_cry", "siren": "siren"}
SOUND_KEYS = list(SOUNDS)
GRID = np.round(np.arange(0.05, 0.951, 0.025), 3)
CACHE_DIR = ROOT / "evaluation" / "cache"
MIN_TUNE_POSITIVES = 5  # fewer examples than this is too little to tune on


# ---------------- data ----------------
def esc50_clips(esc: Path) -> dict[str, list[dict]]:
    sets = {"tune": [], "test": []}
    for r in csv.DictReader(open(esc / "meta" / "esc50.csv")):
        split = "tune" if int(r["fold"]) <= 3 else "test"
        sets[split].append({"path": str(esc / "audio" / r["filename"]),
                            "label": ESC50_MAP.get(r["category"], "negative"),
                            "category": r["category"], "source": "ESC-50"})
    return sets


def own_clips(own: Path) -> dict[str, list[dict]]:
    onsets = {}
    if (own / "onsets.csv").exists():
        for r in csv.DictReader(open(own / "onsets.csv")):
            onsets[r["file"].replace("\\", "/")] = float(r["onset_s"])
    sets = {"tune": [], "test": []}
    for split in sets:
        for label_dir in sorted((own / split).glob("*")) if (own / split).exists() else []:
            label = label_dir.name
            if label not in SOUND_KEYS and label != "negative":
                print(f"  (skipping unknown folder {label_dir})")
                continue
            for f in sorted(label_dir.rglob("*")):
                if f.suffix.lower() in {".wav", ".flac", ".ogg", ".mp3"}:
                    rel = f.relative_to(own).as_posix()
                    sets[split].append({"path": str(f), "label": label, "category": label,
                                        "source": "own", "onset": onsets.get(rel)})
    return sets


def check_no_overlap(sets):
    """Make sure no identical audio is in both tune and test."""
    def digest(p):
        return hashlib.md5(Path(p).read_bytes()).hexdigest()
    tune = {digest(c["path"]) for c in sets["tune"] if c["source"] == "own"}
    dup = [c["path"] for c in sets["test"] if c["source"] == "own" and digest(c["path"]) in tune]
    if dup:
        sys.exit(f"ERROR: these test files are also in the tune set: {dup[:5]}")


# ---------------- scoring (cached) ----------------
def estimate_onset(wav: np.ndarray) -> float:
    """First 50 ms frame within 20 dB of the loudest frame."""
    hop = SAMPLE_RATE // 20
    n = max(1, wav.size // hop)
    frames = wav[: n * hop].reshape(n, hop)
    e = np.sqrt((frames ** 2).mean(axis=1))
    return float(np.argmax(e >= 0.1 * e.max()) * hop / SAMPLE_RATE)


def score_clips(engine: Engine, clips: list[dict]):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    for i, c in enumerate(clips):
        st = Path(c["path"]).stat()
        key = hashlib.md5(f"{c['path']}|{st.st_size}|{st.st_mtime}".encode()).hexdigest()
        cache = CACHE_DIR / f"{key}.npz"
        if cache.exists():
            d = np.load(cache)
            c["t"], c["scores"], c["dur"], c["est_onset"] = d["t"], d["scores"], float(d["dur"]), float(d["onset"])
        else:
            wav = load_audio_file(c["path"])
            windows = analyze_clip(engine, wav)
            c["t"] = np.array([w.t for w in windows])
            c["scores"] = np.array([[w.scores[k] for k in SOUND_KEYS] for w in windows])
            c["dur"] = wav.size / SAMPLE_RATE
            c["est_onset"] = estimate_onset(wav)
            np.savez(cache, t=c["t"], scores=c["scores"], dur=c["dur"], onset=c["est_onset"])
        if c.get("onset") is None:
            c["onset"] = c["est_onset"]
        if (i + 1) % 200 == 0:
            print(f"  scored {i + 1}/{len(clips)} clips ({time.time() - t0:.0f}s)")


# ---------------- decisions + metrics ----------------
def run_decisions(clips, thresholds: dict[str, float], keys=SOUND_KEYS):
    """Replay the app's smoothing + event tracking. Returns NEW alerts per clip
    (an alert = the start of an event; repeats inside an event are not new alerts)."""
    settings = {k: dict(SOUNDS[k], threshold=thresholds[k]) for k in keys}
    out = []
    for c in clips:
        tracker = EventTracker(settings, track_general=False)
        alerts = []
        for t, row in zip(c["t"], c["scores"]):
            scores = {k: row[SOUND_KEYS.index(k)] for k in keys}
            for ch in tracker.update(float(t), scores):
                if ch["type"] == "start":
                    alerts.append((ch["event"]["key"], float(t)))
        out.append(alerts)
    return out


def metrics(clips, alerts, key):
    pos = [i for i, c in enumerate(clips) if c["label"] == key]
    neg = [i for i, c in enumerate(clips) if c["label"] != key]
    first = [next((t for s, t in alerts[i] if s == key), None) for i in range(len(clips))]
    tp = sum(first[i] is not None for i in pos)
    fp_clips = sum(first[i] is not None for i in neg)
    false_alerts = sum(sum(s == key for s, _ in alerts[i]) for i in neg)
    neg_hours = sum(clips[i]["dur"] for i in neg) / 3600
    delays = [first[i] - clips[i]["onset"] for i in pos if first[i] is not None]
    prec = tp / (tp + fp_clips) if tp + fp_clips else None
    rec = tp / len(pos) if pos else None
    f1 = 2 * prec * rec / (prec + rec) if prec and rec else 0.0
    fp_by_cat: dict[str, int] = {}
    for i in neg:
        if first[i] is not None:
            fp_by_cat[clips[i]["category"]] = fp_by_cat.get(clips[i]["category"], 0) + 1
    return {
        "positives": len(pos), "negatives": len(neg), "TP": tp, "FN": len(pos) - tp,
        "FP_clips": fp_clips, "precision": prec, "recall": rec, "f1": f1,
        "false_alerts": false_alerts,
        "false_alerts_per_hour": false_alerts / neg_hours if neg_hours else None,
        "delay_median_s": float(np.median(delays)) if delays else None,
        "delay_p90_s": float(np.percentile(delays, 90)) if delays else None,
        "false_alert_sources": dict(sorted(fp_by_cat.items(), key=lambda kv: -kv[1])),
    }


def tune(clips, defaults):
    chosen, notes = {}, {}
    for key in SOUND_KEYS:
        n_pos = sum(c["label"] == key for c in clips)
        if n_pos < MIN_TUNE_POSITIVES:
            chosen[key] = defaults[key]
            notes[key] = f"not tuned ({n_pos} tune clips, need {MIN_TUNE_POSITIVES}) - default kept"
            continue
        best = None
        for thr in GRID:
            m = metrics(clips, run_decisions(clips, {key: float(thr)}, keys=[key]), key)
            score = (m["f1"], thr)  # ties -> higher threshold (fewer false alerts)
            if best is None or score > best[0]:
                best = (score, float(thr), m)
        if best[2]["f1"] == 0:
            chosen[key] = defaults[key]
            notes[key] = "not tuned (no threshold worked on the tune set) - default kept"
            continue
        chosen[key] = best[1]
        notes[key] = f"tuned: F1={best[2]['f1']:.3f} on {n_pos} tune clips"
    return chosen, notes


# ---------------- report ----------------
def fmt(x, pct=False, nd=2):
    if x is None:
        return "n/a"
    return f"{100 * x:.1f}%" if pct else f"{x:.{nd}f}"


def table(results, thresholds):
    lines = ["| Sound | Thr | Pos clips | Recall | Precision | False alerts (count / per h) | Delay median / p90 (s) |",
             "|---|---|---|---|---|---|---|"]
    for key in SOUND_KEYS:
        m = results[key]
        lines.append(
            f"| {SOUNDS[key]['name']} | {thresholds[key]:.3f} | {m['positives']} | {fmt(m['recall'], True)} | "
            f"{fmt(m['precision'], True)} | {m['false_alerts']} / {fmt(m['false_alerts_per_hour'], nd=1)} | "
            f"{fmt(m['delay_median_s'])} / {fmt(m['delay_p90_s'])} |")
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--esc50", type=Path)
    ap.add_argument("--own", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "evaluation" / "results")
    ap.add_argument("--save-thresholds", action="store_true")
    args = ap.parse_args()
    if not args.esc50 and not args.own:
        ap.error("give --esc50 and/or --own")

    sets = {"tune": [], "test": []}
    if args.esc50:
        for k, v in esc50_clips(args.esc50).items():
            sets[k] += v
    if args.own:
        for k, v in own_clips(args.own).items():
            sets[k] += v
        check_no_overlap(sets)
    print(f"tune clips: {len(sets['tune'])}   test clips: {len(sets['test'])}")

    engine = Engine(get_model())  # built-in sounds only (no custom sounds)
    for split in ("tune", "test"):
        print(f"Scoring {split} set...")
        score_clips(engine, sets[split])

    defaults = {k: SOUNDS[k]["threshold"] for k in SOUND_KEYS}
    tuned, notes = tune(sets["tune"], defaults)
    test = sets["test"]
    res_default = {k: metrics(test, run_decisions(test, defaults), k) for k in SOUND_KEYS}
    res_tuned = {k: metrics(test, run_decisions(test, tuned), k) for k in SOUND_KEYS}

    def counts(clips):
        out = {}
        for c in clips:
            out.setdefault(c["source"], {}).setdefault(c["label"], 0)
            out[c["source"]][c["label"]] += 1
        return out

    args.out.mkdir(parents=True, exist_ok=True)
    report = [
        "# SoundAware evaluation report", "",
        f"Generated {time.strftime('%Y-%m-%d %H:%M')}. Model: YAMNet (TF Hub, unchanged). "
        "Windows 0.975 s, hop 0.25 s, same smoothing and event grouping as the app "
        "(an alert = the start of an event; repeats inside one event are not counted as new alerts).", "",
        "## Data", "",
        f"* Tune set: {json.dumps(counts(sets['tune']))}",
        f"* Test set: {json.dumps(counts(test))}",
        "* Tune and test never share clips (ESC-50: folds 1-3 vs 4-5; own: separate folders).",
        "* Recall and delay are only measured for sounds that have test clips. A sound with",
        "  0 positive clips still gets a false-alert count from the other clips.", "",
        "## Thresholds chosen on the tune set", "",
        *[f"* {SOUNDS[k]['name']}: {tuned[k]:.3f} ({notes[k]})" for k in SOUND_KEYS], "",
        "## Test set results with TUNED thresholds", "", table(res_tuned, tuned), "",
        "## Test set results with DEFAULT thresholds (for comparison)", "", table(res_default, defaults), "",
        "## Where false alerts came from (tuned, test set)", "",
        *[f"* {SOUNDS[k]['name']}: {res_tuned[k]['false_alert_sources'] or 'none'}" for k in SOUND_KEYS], "",
        "## Notes", "",
        "* Delay = first alert time minus estimated sound start (loudness-based unless onsets.csv",
        "  is given). It includes the ~1 s needed to fill the first window and the smoothing,",
        "  but not network/screen time in the browser (small on localhost).",
        "* Precision/recall are per clip: did the clip produce at least one alert of that sound?",
        "* ESC-50 clips are 5 s, mostly clean recordings. Real homes are noisier; your own",
        "  recordings are the better guide to real performance.",
    ]
    text = "\n".join(report)
    (args.out / "report.md").write_text(text)
    (args.out / "results.json").write_text(json.dumps(
        {"thresholds_tuned": tuned, "thresholds_default": defaults, "notes": notes,
         "test_tuned": res_tuned, "test_default": res_default}, indent=2))
    print("\n" + text)
    if args.save_thresholds:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps({
            "thresholds": {k: tuned[k] for k in SOUND_KEYS if notes[k].startswith("tuned")},
            "source": "evaluation/evaluate.py", "created": time.strftime("%Y-%m-%d %H:%M")}, indent=2))
        print(f"\nSaved tuned thresholds to {CONFIG_PATH}. Restart the app to use them.")


if __name__ == "__main__":
    main()
