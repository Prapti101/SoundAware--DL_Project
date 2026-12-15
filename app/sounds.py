"""The important sounds we alert on, and how strict each one is.

`labels` are EXACT display names from YAMNet's class map (yamnet_class_map.csv).
The score for a sound is the highest score among its labels.

Per-sound settings:
  threshold   - score needed in one window (0..1). Tuned values from
                evaluation/evaluate.py are saved in config/thresholds.json and
                override the defaults below.
  need, of    - smoothing: alert only if `need` of the last `of` windows are
                above the threshold. Windows are 0.975 s long, one every 0.25 s.
  burst_gap_s - a pause longer than this ends one occurrence (one ring, one cry...).
  merge_gap_s - if the sound comes back within this many seconds, it is another
                occurrence of the SAME event (no new alert; the count goes up).
                After a longer pause, the event ends and the next one alerts again.
"""
from __future__ import annotations

import json
from pathlib import Path

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "thresholds.json"

HOP_SECONDS = 0.25  # a new window every 0.25 s (windows overlap by ~74%)

SOUNDS: dict[str, dict] = {
    "doorbell": {
        "name": "Doorbell",
        "labels": ["Doorbell", "Ding-dong"],
        "related": ["Bell", "Chime", "Jingle bell"],  # shown, but not logged as a separate event
        "threshold": 0.30, "need": 2, "of": 3, "burst_gap_s": 1.0, "merge_gap_s": 60,
        "color": "#F5A524",
    },
    "knock": {
        "name": "Knocking",
        "labels": ["Knock"],
        "related": ["Door", "Tap", "Thump, thud", "Knock"],  # shown, but not logged as a separate event
        "threshold": 0.30, "need": 2, "of": 4, "burst_gap_s": 1.5, "merge_gap_s": 30,
        "color": "#C2763A",
    },
    "baby_cry": {
        "name": "Baby Crying",
        "labels": ["Baby cry, infant cry"],
        "related": ["Crying, sobbing", "Babbling", "Whimper"],  # shown, but not logged as a separate event
        "threshold": 0.35, "need": 3, "of": 5, "burst_gap_s": 2.0, "merge_gap_s": 30,
        "color": "#E5579A",
    },
    "smoke_alarm": {
        "name": "Smoke Alarm",
        "labels": ["Smoke detector, smoke alarm", "Fire alarm"],
        "related": ["Alarm", "Beep, bleep", "Buzzer"],  # shown, but not logged as a separate event
        # Fast trigger: a single window is enough.
        "threshold": 0.25, "need": 1, "of": 1, "burst_gap_s": 2.5, "merge_gap_s": 30,
        "color": "#E5484D",
    },
    "siren": {
        "name": "Siren",
        "labels": ["Siren", "Civil defense siren", "Police car (siren)",
                   "Ambulance (siren)", "Fire engine, fire truck (siren)"],
        "related": ["Alarm", "Emergency vehicle", "Police car (siren)", "Ambulance (siren)"],  # shown, but not logged as a separate event
        "threshold": 0.30, "need": 3, "of": 5, "burst_gap_s": 2.0, "merge_gap_s": 30,
        "color": "#3B82F6",
    },
}

CUSTOM_COLOR = "#8B5CF6"

# Everyday sounds that are not alert sounds (Speech, Music, Dog...) are also
# grouped into events, so "Recently heard" and History are not flooded.
GENERAL_SOUND = {
    "threshold": 0.40,   # YAMNet score needed for the top label of a window
    "need": 2, "of": 3,  # smoothing
    "burst_gap_s": 1.0, "merge_gap_s": 5.0,
    "min_duration_s": 1.0,  # shorter everyday sounds are not logged as events
    "min_level": 0.003,     # about -50 dBFS: quieter windows (mic hiss) can't start one
    "color": "#7C6FA8",
}


def load_sounds() -> dict[str, dict]:
    """Default settings, with tuned thresholds applied if they exist."""
    sounds = {k: dict(v) for k, v in SOUNDS.items()}
    if CONFIG_PATH.exists():
        tuned = json.loads(CONFIG_PATH.read_text()).get("thresholds", {})
        for key, value in tuned.items():
            if key in sounds and value is not None:
                sounds[key]["threshold"] = float(value)
                sounds[key]["tuned"] = True
    return sounds
