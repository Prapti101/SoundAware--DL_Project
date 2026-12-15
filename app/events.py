"""Continuous sound event tracking.

Instead of one alert per detection, consecutive detections of the same sound
are grouped into ONE event with a start time, end time, duration and an
occurrence count. Examples:
    "Doorbell detected 3 times"            (3 rings within a minute)
    "Baby crying, repeatedly for 2 min"    (crying with short pauses)

How it works, per sound, on every window (0.975 s, one every 0.25 s):

  1. Smoothing (unchanged from before): the sound is "on" when `need` of its
     last `of` windows passed its threshold.
  2. ON and no open event        -> a NEW EVENT starts      (this is the alert)
  3. ON again after a pause
     longer than burst_gap_s     -> occurrence count + 1    (same event, no new alert)
  4. OFF for longer than
     merge_gap_s                 -> the event ENDS (next time = new event + alert)

Time stamps use the CENTRE of the windows that heard the sound (accurate to
about +/- 0.5 s): start = centre of the first such window, end = centre of the
last one.

Everyday sounds (Speech, Music, ...) are tracked the same way, using the top
YAMNet label of each window, as kind="sound". Alert sounds are kind="alert".
"""
from __future__ import annotations

import itertools
from collections import deque

from .model import SAMPLE_RATE, WINDOW_SAMPLES
from .sounds import GENERAL_SOUND, SOUNDS

WINDOW_SECONDS = WINDOW_SAMPLES / SAMPLE_RATE
HALF = WINDOW_SECONDS / 2   # window end time -> window centre time

# YAMNet labels that belong to (or just restate) an alert sound: not logged
# again as everyday sounds, e.g. "Door" while knocking.
ALERT_LABELS = {label for cfg in SOUNDS.values() for label in cfg["labels"] + cfg.get("related", [])}

_ids = itertools.count(1)


class Smoother:
    """Per-sound smoothing: is the sound 'on' in this window?"""

    def __init__(self, need: int, of: int):
        self.need = need
        self.hits: deque = deque(maxlen=of)  # (t, hit, score)

    def step(self, t: float, score: float, threshold: float) -> bool:
        self.hits.append((t, score >= threshold, score))
        return sum(h for _, h, _ in self.hits) >= self.need

    def first_hit(self) -> float | None:
        return next((t for t, h, _ in self.hits if h), None)

    def peak(self) -> float:
        return max((s for _, h, s in self.hits if h), default=0.0)

    def quiet(self) -> bool:
        return not any(h for _, h, _ in self.hits)


class EventTracker:
    def __init__(self, sounds: dict[str, dict], track_general: bool = True):
        self.sounds = sounds
        self.track_general = track_general
        self.smooth = {k: Smoother(c["need"], c["of"]) for k, c in sounds.items()}
        self.open: dict[str, dict] = {}   # key -> open event (internal fields start with _)

    # ---------- public ----------
    def update(self, t: float, scores: dict[str, float],
               top: list[tuple[str, float]] | None = None, level: float = 1.0) -> list[dict]:
        """Feed one window. Returns changes: {"type": start|repeat|update|end, "event": {...}}."""
        changes: list[dict] = []
        for key, cfg in self.sounds.items():
            sm = self.smooth[key]
            on = sm.step(t, scores.get(key, 0.0), cfg["threshold"])
            hit = sm.hits[-1][1]
            self._feed(key, cfg, "alert", t, on, hit, sm, changes)

        if self.track_general and top is not None:
            g = GENERAL_SOUND
            label, score = top[0] if top else (None, 0.0)
            loud_enough = level >= g["min_level"]
            present = label if (label and loud_enough and score >= g["threshold"]
                                and label not in ALERT_LABELS) else None
            keys = {k for k in self.smooth if k.startswith("yamnet:")}
            if present:
                keys.add("yamnet:" + present)
            top_scores = dict(top)
            for key in keys:
                lab = key[len("yamnet:"):]
                if key not in self.smooth:
                    self.smooth[key] = Smoother(g["need"], g["of"])
                sm = self.smooth[key]
                # a sound already being tracked keeps counting while it is in the top 5
                on = sm.step(t, top_scores.get(lab, 0.0) if loud_enough else 0.0, g["threshold"])
                cfg = dict(g, name=lab)
                self._feed(key, cfg, "sound", t, on, sm.hits[-1][1], sm, changes)
                if sm.quiet() and key not in self.open:
                    del self.smooth[key]   # forget sounds that are gone

        # Close events that have been silent for longer than their merge gap.
        for key, ev in list(self.open.items()):
            if not ev["_on"] and t - ev["_last_on"] > ev["_merge_gap"]:
                c = self._close(key)
                if c:
                    changes.append(c)
        return changes

    def flush(self) -> list[dict]:
        """End of the stream or file: close every open event."""
        return [c for c in (self._close(k) for k in list(self.open)) if c]

    # ---------- internal ----------
    def _feed(self, key, cfg, kind, t, on, hit, sm: Smoother, changes):
        ev = self.open.get(key)
        if on:
            if ev is None:
                first = sm.first_hit() or t
                ev = {
                    "id": next(_ids), "key": key, "name": cfg["name"], "kind": kind,
                    "color": cfg.get("color"), "custom": bool(cfg.get("custom")),
                    "start": max(0.0, first - HALF), "end": max(0.0, t - HALF),
                    "occurrences": 1, "peak": round(sm.peak(), 3), "open": True,
                    "_on": True, "_in_burst": True, "_last_on": t, "_last_sent": t,
                    "_burst_gap": cfg["burst_gap_s"], "_merge_gap": cfg["merge_gap_s"],
                    # Everyday sounds must last min_duration_s before they count.
                    "_pending": cfg.get("min_duration_s", 0) > 0, "_min_dur": cfg.get("min_duration_s", 0),
                }
                self.open[key] = ev
                if not ev["_pending"]:
                    changes.append({"type": "start", "at": t, "event": self._public(ev)})
                return
            if not ev["_in_burst"]:
                # The sound came back after a pause -> another occurrence, same event.
                ev["occurrences"] += 1
                ev["_in_burst"] = True
                kind_change = "repeat"
            else:
                kind_change = None
            ev["_on"] = True
            ev["_last_on"] = t
            if hit:
                ev["end"] = t - HALF
                ev["peak"] = round(max(ev["peak"], sm.hits[-1][2]), 3)
            if ev["_pending"]:
                if ev["end"] - ev["start"] >= ev["_min_dur"]:
                    ev["_pending"] = False
                    ev["_last_sent"] = t
                    changes.append({"type": "start", "at": t, "event": self._public(ev)})
                return
            if kind_change:
                changes.append({"type": kind_change, "at": t, "event": self._public(ev)})
                ev["_last_sent"] = t
            elif t - ev["_last_sent"] >= 1.0:   # at most one progress update per second
                changes.append({"type": "update", "at": t, "event": self._public(ev)})
                ev["_last_sent"] = t
        elif ev is not None:
            ev["_on"] = False
            if ev["_in_burst"] and t - ev["_last_on"] > ev["_burst_gap"]:
                ev["_in_burst"] = False   # this occurrence is over

    def _close(self, key) -> dict | None:
        ev = self.open.pop(key)
        if ev["_pending"]:
            return None   # too short to count: dropped silently
        ev["open"] = False
        return {"type": "end", "at": ev["end"], "event": self._public(ev)}

    @staticmethod
    def _public(ev: dict) -> dict:
        out = {k: v for k, v in ev.items() if not k.startswith("_")}
        out["start"] = round(out["start"], 2)
        out["end"] = round(out["end"], 2)
        out["duration"] = round(out["end"] - out["start"], 2)
        return out


def alert_from(change: dict) -> dict | None:
    """Turn an event change into an on-screen alert (only alert sounds)."""
    ev = change["event"]
    if ev["kind"] != "alert" or change["type"] not in ("start", "repeat"):
        return None
    return {"sound": ev["key"], "name": ev["name"], "confidence": ev["peak"],
            "t": round(change["at"], 2), "color": ev["color"], "custom": ev["custom"],
            "occurrences": ev["occurrences"], "repeat": change["type"] == "repeat",
            "event_id": ev["id"]}


def describe_event(ev: dict) -> str:
    """Plain-English summary, e.g. 'Doorbell detected 3 times'."""
    d = ev["duration"]
    dur = f"{d:.0f} s" if d < 60 else f"{int(d // 60)} min {int(d % 60)} s"
    n = ev["occurrences"]
    if ev["kind"] == "alert":
        if n > 1 and d >= 20:
            return f"{ev['name']} detected repeatedly ({n} times) for {dur}"
        if n > 1:
            return f"{ev['name']} detected {n} times"
        return f"{ev['name']} detected for {dur}"
    return f"{ev['name']} for {dur}" + (f" ({n} times)" if n > 1 else "")
