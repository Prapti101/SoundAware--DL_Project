# SoundAware evaluation report

Generated 2026-12-15 00:18. Model: YAMNet (TF Hub, unchanged). Windows 0.975 s, hop 0.25 s, same smoothing and event grouping as the app (an alert = the start of an event; repeats inside one event are not counted as new alerts).

## Data

* Tune set: {"ESC-50": {"negative": 1128, "knock": 24, "baby_cry": 24, "siren": 24}}
* Test set: {"ESC-50": {"negative": 752, "siren": 16, "baby_cry": 16, "knock": 16}}
* Tune and test never share clips (ESC-50: folds 1-3 vs 4-5; own: separate folders).
* Recall and delay are only measured for sounds that have test clips. A sound with
  0 positive clips still gets a false-alert count from the other clips.

## Thresholds chosen on the tune set

* Doorbell: 0.300 (not tuned (0 tune clips, need 5) - default kept)
* Knocking: 0.350 (tuned: F1=0.844 on 24 tune clips)
* Baby Crying: 0.375 (tuned: F1=0.898 on 24 tune clips)
* Smoke Alarm: 0.250 (not tuned (0 tune clips, need 5) - default kept)
* Siren: 0.675 (tuned: F1=0.898 on 24 tune clips)

## Test set results with TUNED thresholds

| Sound | Thr | Pos clips | Recall | Precision | False alerts (count / per h) | Delay median / p90 (s) |
|---|---|---|---|---|---|---|
| Doorbell | 0.300 | 0 | n/a | n/a | 0 / 0.0 | n/a / n/a |
| Knocking | 0.350 | 16 | 68.8% | 73.3% | 4 / 3.7 | 1.12 / 1.23 |
| Baby Crying | 0.375 | 16 | 68.8% | 64.7% | 6 / 5.5 | 1.68 / 3.48 |
| Smoke Alarm | 0.250 | 0 | n/a | 0.0% | 7 / 6.3 | n/a / n/a |
| Siren | 0.675 | 16 | 75.0% | 92.3% | 1 / 0.9 | 1.65 / 3.23 |

## Test set results with DEFAULT thresholds (for comparison)

| Sound | Thr | Pos clips | Recall | Precision | False alerts (count / per h) | Delay median / p90 (s) |
|---|---|---|---|---|---|---|
| Doorbell | 0.300 | 0 | n/a | n/a | 0 / 0.0 | n/a / n/a |
| Knocking | 0.300 | 16 | 75.0% | 75.0% | 4 / 3.7 | 1.15 / 1.45 |
| Baby Crying | 0.350 | 16 | 75.0% | 66.7% | 6 / 5.5 | 1.80 / 3.70 |
| Smoke Alarm | 0.250 | 0 | n/a | 0.0% | 7 / 6.3 | n/a / n/a |
| Siren | 0.300 | 16 | 87.5% | 73.7% | 5 / 4.6 | 1.48 / 2.78 |

## Where false alerts came from (tuned, test set)

* Doorbell: none
* Knocking: {'footsteps': 4}
* Baby Crying: {'door_wood_creaks': 2, 'cat': 2, 'sheep': 1, 'laughing': 1}
* Smoke Alarm: {'clock_alarm': 3, 'door_wood_creaks': 2, 'crickets': 2}
* Siren: {'wind': 1}

## Notes

* Delay = first alert time minus estimated sound start (loudness-based unless onsets.csv
  is given). It includes the ~1 s needed to fill the first window and the smoothing,
  but not network/screen time in the browser (small on localhost).
* Precision/recall are per clip: did the clip produce at least one alert of that sound?
* ESC-50 clips are 5 s, mostly clean recordings. Real homes are noisier; your own
  recordings are the better guide to real performance.