"""Tests for continuous sound event tracking (no model needed).

Run:  python -m pytest tests      or   python tests/test_events.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.events import EventTracker, alert_from, describe_event  # noqa: E402
from app.sounds import SOUNDS  # noqa: E402

HOP = 0.25


def run(sequence, sounds=None, general=False):
    """sequence: list of (seconds, {sound: score}) segments, fed window by window."""
    tracker = EventTracker(sounds or SOUNDS, track_general=general)
    # Build a timeline, then feed every 0.25 s window the scores at its CENTRE.
    timeline, start = [], 0.0
    for seconds, scores in sequence:
        timeline.append((start, start + seconds, scores))
        start += seconds
    changes, t = [], 0.975
    while t - 0.4875 < start:
        c = t - 0.4875
        scores = next((sc for a, b, sc in timeline if a <= c < b), {})
        top = [(k, v) for k, v in scores.items() if k not in SOUNDS]
        changes += tracker.update(t, {k: v for k, v in scores.items() if k in SOUNDS},
                                  top if general else None)
        t += HOP
    changes += tracker.flush()
    ended = [c["event"] for c in changes if c["type"] == "end"]
    alerts = [a for a in map(alert_from, changes) if a and not a["repeat"]]
    repeats = [a for a in map(alert_from, changes) if a and a["repeat"]]
    return ended, alerts, repeats


RING, QUIET = {"doorbell": 0.8}, {}


def test_doorbell_three_rings_is_one_event():
    seq = [(2, QUIET)] + [(1.5, RING), (6, QUIET)] * 3
    ended, alerts, repeats = run(seq)
    assert len(ended) == 1 and len(alerts) == 1 and len(repeats) == 2
    assert ended[0]["occurrences"] == 3
    assert describe_event(ended[0]) == "Doorbell detected 3 times"


def test_rings_far_apart_are_two_events():
    seq = [(1.5, RING), (70, QUIET), (1.5, RING), (2, QUIET)]   # merge gap is 60 s
    ended, alerts, _ = run(seq)
    assert len(ended) == 2 and len(alerts) == 2


def test_baby_crying_for_two_minutes_with_pauses():
    seq = []
    for _ in range(12):                      # 12 x (9 s crying + 1 s breath) = 2 min
        seq += [(9, {"baby_cry": 0.9}), (1, QUIET)]
    ended, alerts, repeats = run(seq)
    assert len(ended) == 1 and len(alerts) == 1 and len(repeats) == 0   # 1 s pauses < burst gap
    assert 115 <= ended[0]["duration"] <= 122
    assert "for 1 min" in describe_event(ended[0]) or "for 2 min" in describe_event(ended[0])


def test_repeated_crying_counts_occurrences():
    seq = [(5, {"baby_cry": 0.9}), (5, QUIET)] * 4
    ended, alerts, repeats = run(seq)
    assert len(alerts) == 1 and ended[0]["occurrences"] == 4 and len(repeats) == 3
    assert "repeatedly (4 times)" in describe_event(ended[0])


def test_single_window_spike_is_ignored():
    ended, alerts, _ = run([(2, QUIET), (0.25, {"knock": 0.9}), (5, QUIET)])  # knock needs 2 of 4
    assert ended == [] and alerts == []


def test_two_different_sounds_are_separate_events():
    seq = [(3, {"siren": 0.9, "knock": 0.9}), (40, QUIET)]
    ended, alerts, _ = run(seq)
    assert sorted(e["key"] for e in ended) == ["knock", "siren"] and len(alerts) == 2


def test_smoke_alarm_beeping_pattern_stays_one_occurrence():
    beep = [(0.5, {"smoke_alarm": 0.9}), (0.5, QUIET)] * 3 + [(1.5, QUIET)]   # T3 pattern
    ended, alerts, repeats = run(beep * 5)
    assert len(alerts) == 1 and len(repeats) == 0 and ended[0]["occurrences"] == 1


def test_event_times():
    ended, _, _ = run([(4, QUIET), (3, RING), (4, QUIET)])
    ev = ended[0]
    assert abs(ev["start"] - 4.0) <= 0.5 and abs(ev["end"] - 7.0) <= 0.5, ev


def test_everyday_speech_is_grouped():
    seq = [(1.5, {"Speech": 0.95}), (0.75, QUIET)] * 6   # talking with short pauses
    ended, alerts, _ = run(seq, general=True)
    speech = [e for e in ended if e["name"] == "Speech"]
    assert len(speech) == 1 and speech[0]["kind"] == "sound" and alerts == []


def test_short_everyday_sound_is_not_logged():
    ended, _, _ = run([(0.75, {"Dog": 0.9}), (5, QUIET)], general=True)   # < 1 s
    assert ended == []


def test_related_label_is_not_logged_separately():
    ended, _, _ = run([(3, {"knock": 0.9, "Door": 0.9}), (40, QUIET)], general=True)
    assert [e["key"] for e in ended] == ["knock"]


def test_quiet_hiss_is_ignored():
    tracker = EventTracker(SOUNDS)
    changes, t = [], 0.975
    for _ in range(40):   # 10 s of "White noise" at -60 dBFS
        changes += tracker.update(t, {}, [("White noise", 0.9)], level=0.001)
        t += HOP
    assert changes + tracker.flush() == []


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
