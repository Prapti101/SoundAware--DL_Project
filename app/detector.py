"""Turns audio into alerts.

The same code is used for live microphone audio, uploaded files and the
evaluation script, so the numbers in the evaluation match what the app does.

Steps for every window (0.975 s of audio, a new one every 0.25 s):
 1. YAMNet gives 521 class scores + a 1024-number embedding.
 2. For each important sound, score = highest score among its YAMNet labels.
    For each custom sound, score = similarity of the embedding to its recordings.
 3. Smoothing: a sound is "on" only if `need` of its last `of` windows passed
    its threshold.
 4. Event tracking (events.py): consecutive detections are grouped into one
    event (start, end, duration, occurrences). Only the START of an event of
    an alert sound raises an alert, so there are no duplicate alerts.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .audio_utils import resample, rms
from .events import EventTracker, alert_from
from .model import SAMPLE_RATE, WINDOW_SAMPLES, YamnetModel
from .sounds import HOP_SECONDS, load_sounds

WINDOW_SECONDS = WINDOW_SAMPLES / SAMPLE_RATE

# Very broad YAMNet labels (parents of more useful ones, or room/background
# descriptions). For DISPLAY only, we prefer a specific label like "Dog" over
# "Animal". They are only shown if nothing more specific is heard.
GENERIC_LABELS = {
    "Silence", "Animal", "Domestic animals, pets", "Livestock, farm animals, working animals",
    "Wild animals", "Vehicle", "Motor vehicle (road)", "Inside, small room",
    "Inside, large room or hall", "Inside, public space", "Outside, urban or manmade",
    "Outside, rural or natural", "Environmental noise", "Noise", "Sound effect",
    "Mechanisms", "Liquid", "Domestic sounds, home sounds", "Field recording",
}


def describe(scores: np.ndarray, class_names: list[str], n: int = 5) -> list[tuple[str, float]]:
    """Most useful labels for showing the user what was heard (specific first)."""
    order = np.argsort(scores)[::-1][:40]
    specific = [i for i in order if class_names[i] not in GENERIC_LABELS]
    generic = [i for i in order if class_names[i] in GENERIC_LABELS and class_names[i] != "Silence"]
    picked = specific[:n]
    # fall back to broad labels only when nothing specific is clearly heard
    if not picked or scores[picked[0]] < 0.15:
        picked = (picked + generic)[:n]
        picked.sort(key=lambda i: -scores[i])
    return [(class_names[i], round(float(scores[i]), 3)) for i in picked]
HOP_SAMPLES = int(HOP_SECONDS * SAMPLE_RATE)


@dataclass
class WindowResult:
    t: float                      # time (s) at the END of the window
    scores: dict[str, float]      # sound key -> score
    top: list[tuple[str, float]]  # top YAMNet labels, for display
    level: float                  # RMS loudness of the window
    alerts: list[dict] = field(default_factory=list)   # alerts to show (event starts/repeats)
    events: list[dict] = field(default_factory=list)   # event changes in this window
    all_scores: np.ndarray | None = None  # all 521 YAMNet scores (for "What is this sound?")


class Engine:
    """Holds the model, the sound settings and the custom sounds."""

    def __init__(self, model: YamnetModel, custom_store=None):
        self.model = model
        self.custom_store = custom_store
        self.reload()

    def reload(self):
        self.sounds = load_sounds()
        self.indices = {k: self.model.label_indices(v["labels"]) for k, v in self.sounds.items()}

    def all_sounds(self) -> dict[str, dict]:
        """Built-in sounds + custom sounds, in one dict of settings."""
        out = dict(self.sounds)
        if self.custom_store is not None:
            out.update(self.custom_store.sound_settings())
        return out

    def score_window(self, window16k: np.ndarray, t: float) -> WindowResult:
        scores, emb = self.model.run(window16k)
        s = scores.max(axis=0)
        e = emb.mean(axis=0)
        out = {k: float(s[idx].max()) for k, idx in self.indices.items()}
        level = rms(window16k)
        if self.custom_store is not None:
            out.update(self.custom_store.similarities(e, level))
        top = describe(s, self.model.class_names, n=5)
        return WindowResult(t=t, scores=out, top=top, level=level, all_scores=s)


def window_ends(n_samples: int) -> list[int]:
    """End positions (in samples) of all windows over a clip of n_samples."""
    if n_samples <= WINDOW_SAMPLES:
        return [WINDOW_SAMPLES]
    return list(range(WINDOW_SAMPLES, n_samples + 1, HOP_SAMPLES))


def analyze_clip(engine: Engine, wav16k: np.ndarray) -> list[WindowResult]:
    """Score every window of a clip (no decisions yet)."""
    wav = np.asarray(wav16k, dtype=np.float32)
    if wav.size < WINDOW_SAMPLES:
        wav = np.pad(wav, (0, WINDOW_SAMPLES - wav.size))
    return [engine.score_window(wav[end - WINDOW_SAMPLES:end], end / SAMPLE_RATE)
            for end in window_ends(wav.size)]


def apply_events(tracker: EventTracker, w: WindowResult) -> WindowResult:
    w.events = tracker.update(w.t, w.scores, w.top, w.level)
    w.alerts = [a for a in map(alert_from, w.events) if a]
    return w


def detect_clip(engine: Engine, wav16k: np.ndarray) -> tuple[list[WindowResult], list[dict]]:
    """Score + events, exactly like live mode. Returns (windows, final events)."""
    windows = analyze_clip(engine, wav16k)
    tracker = EventTracker(engine.all_sounds())
    for w in windows:
        apply_events(tracker, w)
    finished = {}
    for w in windows:
        for c in w.events:
            if c["type"] == "end":
                finished[c["event"]["id"]] = c["event"]
    for c in tracker.flush():
        finished[c["event"]["id"]] = c["event"]
    events = sorted(finished.values(), key=lambda e: e["start"])
    return windows, events


class StreamingDetector:
    """Live mode. Push raw microphone samples at any sample rate."""

    MAX_LAG_SECONDS = 1.0  # if the computer falls behind, skip ahead

    def __init__(self, engine: Engine, input_sr: int):
        self.engine = engine
        self.sr = int(input_sr)
        self.buf = np.zeros(0, dtype=np.float32)
        self.buf_start = 0          # absolute sample index of buf[0]
        self.total = 0              # samples received
        self.next_end = int(round(WINDOW_SECONDS * self.sr))
        self.hop = int(round(HOP_SECONDS * self.sr))
        # Extra audio before each window so resampling has no edge effects.
        self.pad = int(0.05 * self.sr)
        self._settings_version = None
        self.tracker: EventTracker | None = None

    def _check_settings(self):
        version = self.engine.custom_store.version if self.engine.custom_store else 0
        if version != self._settings_version:
            # Settings changed (e.g. a custom sound was added): close running events.
            closing = self.tracker.flush() if self.tracker else []
            self.tracker = EventTracker(self.engine.all_sounds())
            self._settings_version = version
            return closing
        return []

    def flush(self) -> list[dict]:
        """Stream stopped: end all open events."""
        return self.tracker.flush() if self.tracker else []

    def push(self, chunk: np.ndarray) -> tuple[list[WindowResult], list[dict]]:
        """Returns (window results, events closed because settings changed)."""
        closing = self._check_settings()
        chunk = np.asarray(chunk, dtype=np.float32).reshape(-1)
        self.buf = np.concatenate([self.buf, chunk])
        self.total += chunk.size
        results = []
        if self.total - self.next_end > self.MAX_LAG_SECONDS * self.sr:
            behind = (self.total - self.next_end) // self.hop
            self.next_end += behind * self.hop
        win_native = int(round(WINDOW_SECONDS * self.sr))
        while self.total >= self.next_end:
            start = max(self.next_end - win_native - self.pad, self.buf_start)
            seg = self.buf[start - self.buf_start:self.next_end - self.buf_start]
            seg16 = resample(seg, self.sr)[-WINDOW_SAMPLES:]
            t = self.next_end / self.sr
            w = self.engine.score_window(seg16, t)
            apply_events(self.tracker, w)
            results.append(w)
            self.next_end += self.hop
        # Keep only what the next window needs.
        keep_from = max(self.next_end - win_native - self.pad, 0)
        if keep_from > self.buf_start:
            self.buf = self.buf[keep_from - self.buf_start:]
            self.buf_start = keep_from
        return results, closing
