# SoundAware: Home Sound Alerts for Deaf and Hard-of-Hearing People

SoundAware is a website that listens through your laptop or phone microphone.
When it hears an important sound at home, it shows a **big, colourful alert on the screen**.
You don't need to hear anything to notice it.

| Sound | Colour |
|---|---|
| Doorbell | amber |
| Knocking | orange-brown |
| Baby crying | pink |
| Smoke alarm | red |
| Siren | blue |
| Your own custom sounds | purple |

> **Important:** SoundAware is an *assistive aid*. It is **not** a replacement for a
> certified smoke alarm or a visual/vibrating fire alarm system. It can miss sounds,
> and it only works while the page is open, the computer is awake and the microphone can hear.

---

## 1. Setup (one time)

You need **Python 3.10, 3.11 or 3.12** and an internet connection for the first run.

**Windows (PowerShell or Command Prompt), inside this folder:**
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

**Mac / Linux:**
```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

The first `pip install` downloads TensorFlow (several hundred MB). That's normal.

## 2. Start it

```
python run.py
```
Wait for `Ready. Open http://localhost:8000`. The first start downloads the YAMNet model
(about 18 MB) into the `models/` folder. Later starts work offline.

Open **http://localhost:8000** in Chrome or Edge (Firefox also works).

## 3. How to use it

### Home: live alerts
1. Tap the big **microphone** button and allow microphone access.
2. The status pill turns green ("Listening…") and the bars move with the sound.
3. Leave the page open. When a sound is recognised:
   * the whole screen turns that sound's colour, with a large icon and name
     (slow pulse, under 1 flash per second, which is safe for photosensitive users),
   * the right-hand card shows the sound and its confidence,
   * phones vibrate, the browser tab title flashes, and if the tab is hidden you get a
     desktop notification (allow notifications when asked).
4. Tap **Got it** to close the alert. Smoke alarm and siren alerts stay until you close them.
   Other alerts close by themselves after 30 seconds.

**Now hearing / Recently heard.** While listening, the panel under the waveform shows what
YAMNet hears right now, out of all 521 sound types (e.g. *Alarm clock*, *Speech*, *Dog*), averaged
over about 1 second so it doesn't flicker. Each time a sound starts, it is added to the "Recently
heard" list. When there is no alert, the big right-hand card also shows **"Sounds like …"**.
Only the alert sounds below trigger the full-screen alert. Every other sound is shown as
"not an alert sound".

If the page looks different from this description after an update, stop the server
(Ctrl+C), start it again with `python run.py`, and reload the page (Ctrl+F5).

The small chips under the waveform show the sounds being watched. The thin line under
each chip shows how close the current sound is to its alert threshold.

**Upload a clip: what sound is it?** Click this button and choose a recording (wav, mp3,
m4a, ogg…). You get:
* any alerts, exactly as live mode would give them,
* **"What is this sound?"**: YAMNet's top 8 guesses out of all **521** sound types (dog,
  typing, music, vacuum cleaner, car horn…), each with its score and the moment it peaked.
  Several labels can be high at once because they overlap (e.g. *Siren* and *Emergency vehicle*),
* a chart of each alert sound's score over time with its threshold.

Ready-made real test clips are in `test_clips/` (see `test_clips/README.txt`).

### Custom Sound: teach your own sound
Some sounds are unique to one home, like a musical doorbell or a particular intercom buzz.
1. Open **Custom Sound** and type a name, then click **Add sound**.
2. Click **Record**, make the sound, then click **Stop**. Do this **5 to 10 times**.
   Record from where the laptop or phone will usually sit. You can also upload clips.
3. After 5 recordings the sound becomes **Active** and is included in live listening.

If it says *"Active (weak match)"*, your sound is similar to everyday sounds. SoundAware
then uses a strict threshold, so it may miss it sometimes. Try recording closer to the source.

### History: a timeline of sound events
History shows **events**, not single detections. Repeated detections of the same sound are
grouped into one line with its start and end time, duration and **how many times** it happened,
for example *"Doorbell detected 3 times"* or *"Baby Crying detected repeatedly (4 times) for 2 min 5 s"*.
* **Alert sounds** (the default filter) shows the 5 alert sounds and your custom sounds.
  **All sounds** also shows everyday sounds heard by the microphone (Speech, Music, Dog…).
* Events from an uploaded file show the file name and where in the file they happened.
  Only alert events of uploaded files are saved.
* While listening, the **"This session"** list on the Home page shows the same events live.
  An event that is still going on is marked **ongoing**, and its count and duration grow.
* Use **Clear history** to delete everything. History is stored in `data/alerts.db` on your
  own computer. Nothing is sent to the internet.

### What is shown where (the order of things)
The big card on the right always shows **one** source at a time:
| You do | What happens |
|---|---|
| Upload a clip (not listening) | The card shows the file's result ("Uploaded file · sounds like …"). |
| Tap the mic to start | Any old file result is closed, the card is reset to "Microphone · All quiet", and a **new session** starts with an empty event list. |
| Upload a clip while listening | The result appears only in the file panel. The card keeps showing the microphone, and listening continues. |
| Tap the mic to stop | The card shows "Not listening". The list becomes "Last session (start – end)" until you start again. |
| Close the file result | The card goes back to "Not listening" (or to the microphone if it is on). |

### Using it on a phone
Browsers only allow the microphone on `https://` pages or on `localhost`.
The simplest way is to run SoundAware on the laptop itself. To use a phone, you need
to serve the page over HTTPS (for example with a tunnelling tool or a self-signed certificate).
This was **not** set up or tested in this project. The page layout itself is responsive and
was tested at phone size.

---

## Online version (Streamlit)

`streamlit_app.py` is a version of SoundAware for **Streamlit Community Cloud**, so anyone can try it
in a browser without installing anything. It uses the **same model and code** (`app/` folder): YAMNet,
the same thresholds, smoothing and event grouping, "What is this sound?", custom sounds and history.

What is different online:
* Streamlit can't keep a microphone stream open, so you **record a clip** (microphone button),
  **upload a clip**, or pick one of the **example clips** (`examples/`, real ESC-50 recordings).
  Continuous live listening with full-screen alerts is only in the local version (`python run.py`).
* The browser's microphone recorder may keep noise suppression on, which can lower accuracy a little.
* Custom sounds and history belong to your browser session and are lost when the app restarts or sleeps.

Run it on your computer:  `streamlit run streamlit_app.py`

**Deploy it (free):**
1. Push this repo to GitHub (it must contain `streamlit_app.py`, `requirements.txt`, `packages.txt`
   and the `.streamlit/` folder).
2. Go to https://share.streamlit.io, sign in with GitHub, and click **Create app → Deploy a public app from GitHub**.
3. Repository: `Prapti101/SoundAware--DL_Project`, branch `main`, main file path `streamlit_app.py`.
   Under **Advanced settings**, choose Python **3.12**.
4. Click **Deploy**. The first build installs TensorFlow and takes a few minutes. The first visit
   then downloads YAMNet (~18 MB).

The app uses about 1 GB of memory, which fits within Streamlit Community Cloud's free limits.

## 4. How the model works (simple version)

```
Microphone ─► short overlapping windows ─► YAMNet ─► keep important sounds ─► smoothing ─► big alert ─► history
```

1. **Microphone settings.** We switch off the browser's noise suppression, echo cancellation
   and automatic gain. They are made for phone calls and change the sound, which confuses
   the model. The page warns you if the browser refuses to turn them off.
2. **16 kHz mono.** YAMNet expects 16,000 samples per second, one channel. The browser records
   at 16 kHz when it can. Otherwise the server converts the audio with a proper anti-aliasing resampler.
3. **Overlapping windows.** Every **0.25 s** we take the last **0.975 s** of audio (one YAMNet patch),
   so windows overlap by about 74%. A short knock can't fall "between" two windows.
4. **YAMNet** is a CNN (MobileNet v1) made by Google and trained on AudioSet (2 million YouTube
   clips, 521 sound classes). We download it from TF Hub and **do not retrain it**. For every
   window it gives a score from 0 to 1 for each of the 521 classes, plus a 1024-number
   "embedding" that describes the sound.
5. **Keep only important sounds.** We use the exact YAMNet class names (see `app/sounds.py`).
   A sound's score is the highest of its labels:

   | Alert | YAMNet labels used |
   |---|---|
   | Doorbell | `Doorbell`, `Ding-dong` |
   | Knocking | `Knock` |
   | Baby crying | `Baby cry, infant cry` |
   | Smoke alarm | `Smoke detector, smoke alarm`, `Fire alarm` |
   | Siren | `Siren`, `Civil defense siren`, `Police car (siren)`, `Ambulance (siren)`, `Fire engine, fire truck (siren)` |

6. **A separate threshold per sound.** The defaults are in `app/sounds.py`. Tuned values from
   the evaluation are stored in `config/thresholds.json` and override the defaults.
7. **Smoothing** reduces false alerts: a sound must pass its threshold in several recent windows.

   | Sound | Needs | Burst gap | Merge gap |
   |---|---|---|---|
   | Doorbell | 2 of the last 3 windows | 1.0 s | 60 s |
   | Knocking | 2 of the last 4 | 1.5 s | 30 s |
   | Baby crying | 3 of the last 5 | 2.0 s | 30 s |
   | **Smoke alarm** | **1 window (fast trigger)** | 2.5 s | 30 s |
   | Siren | 3 of the last 5 | 2.0 s | 30 s |
   | Custom sounds | 2 of the last 3 | 1.0 s | 60 s |

8. **Event tracking (no duplicate alerts)**, in `app/events.py`. Consecutive detections of the
   same sound are grouped into **one event**:
   * The sound turns "on" (after smoothing) → a **new event** starts. This is the alert.
   * It goes quiet for longer than the **burst gap** → that occurrence is over.
   * It comes back within the **merge gap** → **same event**, occurrence count + 1. There is no
     new alert or history row; the card shows "×2", "×3"…
   * Quiet for longer than the merge gap → the event **ends**. The next time is a new event and a new alert.

   Each event stores the sound name, start time, end time, duration, occurrence count and peak
   confidence. Times use the centre of the YAMNet windows that heard the sound, so they are
   accurate to about ±0.5 s. A smoke alarm's beep-beep-beep pattern stays **one** occurrence
   (gaps shorter than 2.5 s), and a baby crying with short breaths stays one long event.

   On screen, a repeat **updates** the full-screen alert if it is still open. If you already
   closed it, it re-opens only when the sound comes back at least 10 s later (e.g. someone
   knocks again after waiting), so a single round of knocking doesn't flash the screen five times.

   **Everyday sounds** (not alert sounds) are grouped the same way, using YAMNet's top label of
   each window (score ≥ 0.40, 2 of the last 3 windows, burst gap 1 s, merge gap 5 s). To avoid
   noise and false groups, they must last at least **1 s**, very quiet windows (below about
   −50 dBFS, e.g. microphone hiss) are ignored, and labels that just restate an alert sound
   ("Door" while knocking, "Crying, sobbing" while a baby cries) are not logged separately.
9. **"Confidence"** shown in the app is YAMNet's score for that sound (the highest in the recent
   windows). It's a model score, not a guaranteed probability.

### Custom sounds (no retraining)
* For each recording, we take the YAMNet embeddings of its loud part and average them
  into one "prototype".
* We subtract the average embedding of 1,200 everyday sounds (from ESC-50, stored in
  `app/assets/background_embeddings.npy`). Similarity then focuses on what is special about your sound.
* New audio is compared with **cosine similarity**. The score is the average of the 3 best
  matches to your recordings.
* The **threshold is set automatically**: slightly below how similar your recordings are to
  each other (leave-one-out), and always above how similar everyday sounds are. Sounds that
  don't match well are ignored. Very quiet windows are never matched.
* It must match in 2 of the last 3 windows. Repeats are grouped into one event (merge gap 60 s).

---

## 5. How well does it work? (real measured results)

`evaluation/evaluate.py` measures the app **with exactly the same windows, smoothing and event grouping
as live mode**. It **tunes thresholds on one set of clips and reports results on a different set**.

### Results on ESC-50
ESC-50 is a public dataset of 2,000 five-second clips in 50 classes. It only contains three
of our sounds: **knock** (`door_wood_knock`), **baby cry** (`crying_baby`) and **siren**. The
other 47 classes are used as "should NOT alert" clips. **ESC-50 has no doorbells and no smoke
alarms**, so their recall can't be measured here. You need your own recordings for that (see below).

* Tune set: folds 1–3 (1,200 clips). Test set: folds 4–5 (800 clips: 16 knock, 16 baby cry,
  16 siren, 752 other sounds).
* Thresholds chosen on the tune set (best F1): knock 0.35, baby cry 0.375, siren 0.675.
  Doorbell (0.30) and smoke alarm (0.25) keep their defaults because there was nothing to tune on.

**Test set (folds 4–5) with the tuned thresholds the app ships with:**

| Sound | Recall | Precision | False alerts on the 752 other clips | Delay median / 90th pct |
|---|---|---|---|---|
| Knocking | 68.8% (11/16) | 73.3% | 4 (all from *footsteps*) | 1.1 s / 1.2 s |
| Baby crying | 68.8% (11/16) | 64.7% | 6 (creaking door, cat, sheep, laughing) | 1.7 s / 3.5 s |
| Siren | 75.0% (12/16) | 92.3% | 1 (wind) | 1.7 s / 3.2 s |
| Smoke alarm | not measurable | – | 7 (clock alarm ×3, creaking door ×2, crickets ×2) | – |
| Doorbell | not measurable | – | 0 | – |

How to read this honestly:
* **Only 16 test examples per sound**, so each clip is worth about 6%. The numbers are rough.
* The tuned thresholds for knock and baby cry did **slightly worse** on the test set than the
  defaults (75% recall each with the defaults). With only 24 tuning examples per sound, tuning
  is noisy. For siren, tuning traded recall (87.5% → 75%) for many fewer false alerts
  (5 → 1). We kept the tuned values, because choosing based on test results would be cheating.
* Of the 5 missed baby-cry test clips, 4 *did* score above the threshold (0.62–0.72) but only
  for a short moment, so the "3 of the last 5 windows" smoothing rule rejected them. YAMNet heard
  the 5th mostly as *Laughter/Babbling*. Smoothing reduces false alerts but costs some recall.
  A possible improvement is to tune the smoothing (on the tune set) as well as the threshold.
* The **smoke alarm's fast one-window trigger** causes false alerts from other alarm-like
  sounds, such as an alarm clock. We accept this on purpose, because missing a smoke alarm is
  worse than a false alert. You can tune it with your own recordings.
* "False alerts per hour" in `evaluation/results/report.md` is measured on ESC-50 clips, which
  are packed with deliberate sounds. It is **not** the same as an hour of a quiet home.
* Delay is from when the sound starts (estimated from loudness) to the alert. It includes about
  1 s to fill the first window, plus smoothing.

Full report: `evaluation/results/report.md` and `evaluation/results/results.json`.

The evaluation was re-run after adding event tracking (an alert = the start of an event). The
numbers above did not change: ESC-50 clips are only 5 s long, so neither the old cooldown nor
the new grouping ever had a repeat to remove there.

### Event-tracking checks
`python tests/test_events.py` runs 12 small tests of the grouping rules, with no model needed:
3 rings in 20 s → 1 event ×3; rings 70 s apart → 2 events; 2 minutes of crying with breaths →
1 event of about 2 min; a 1-window spike → nothing; the smoke-alarm beep pattern → 1 occurrence;
correct start and end times; short or very quiet everyday sounds are not logged.
With the real model, one knock clip played 3 times 5 s apart became **one** event
("Knocking detected repeatedly (4 times) for 22 s") with **one** new alert, and an alarm clock
played 3 times became one "Alarm clock for 21 s (3 times)" event.

### Custom-sound check (synthetic, done during development)
I had no real musical doorbell, so I generated a 4-note chime with random noise, loudness and
room echo. After teaching it with 5 takes, measured on **new** takes:
* same chime: detected **10/10**
* a **different tune** with the same instrument sound: wrongly matched **6/10**
* 800 ESC-50 everyday clips (folds 4–5): **0** false matches

So a custom sound reliably separates "my doorbell" from everyday sounds, but YAMNet embeddings
mostly describe the *type* of sound, not the *melody*. Two chimes that sound alike may be confused.
Custom sounds are also for **one specific sound source**: taught on 5 different roosters from
ESC-50, it recognised only 1 of 8 other roosters.

### Evaluate with your own recordings (recommended)
1. Put clips in `my_recordings/tune/<sound>/` and **different** clips in `my_recordings/test/<sound>/`.
   See `my_recordings/HOW_TO_RECORD.txt`.
2. Optionally download ESC-50 too: `git clone https://github.com/karolpiczak/ESC-50 data/ESC-50`
3. Run:
   ```
   python evaluation/evaluate.py --own my_recordings --esc50 data/ESC-50 --save-thresholds
   ```
   A sound is only tuned if it has at least 5 tune clips. The script refuses to run if the same
   file is in both tune and test. `--save-thresholds` writes `config/thresholds.json`.
   Restart the app to use the new values.

---

## 6. Limits (please read)

* **Not a certified safety device.** Keep real smoke alarms. Also consider certified visual or
  vibrating alarms, which are made for deaf and hard-of-hearing people.
* It only works while the page is open, the computer or phone is awake, and the microphone can hear
  the sound. A closed door, distance, a loud TV or a vacuum cleaner can hide sounds.
* YAMNet was trained mostly on YouTube audio. Your doorbell or smoke alarm may sound different.
  Test with your own recordings.
* Measured recall on ESC-50 is around 70–75%, so **some sounds will be missed**, and some
  everyday sounds will cause false alerts (footsteps → knocking, alarm clock → smoke alarm…).
* Doorbell and smoke alarm accuracy could not be measured without your own recordings.
* Event grouping is a trade-off: a doorbell ringing again within 60 s counts as the same event
  ("×2", and the alert re-opens if you closed it more than 10 s earlier). It is not a new history line.
* Custom sounds can confuse two similar chimes, and need the *same* sound source they were taught on.
* It needs a fairly modern computer. Each window takes a few milliseconds on a laptop CPU,
  but TensorFlow uses several hundred MB of RAM.
* A phone needs HTTPS to use its microphone (not included).

---

## 7. Project files

```
run.py                      start the server (local version, live listening)
streamlit_app.py            online version for Streamlit Community Cloud
examples/                   example clips for the online version (ESC-50, CC BY-NC)
requirements.txt
app/
  main.py                   web server (FastAPI): file upload, live WebSocket, custom sounds, history
  model.py                  loads YAMNet from TF Hub, runs it
  sounds.py                 the 5 sounds: exact YAMNet labels, thresholds, smoothing, burst/merge gaps
  detector.py               windows → scores → events → alerts (shared by app + evaluation)
  events.py                 continuous sound event tracking (grouping, duration, count)
  custom_sounds.py          custom sounds: embeddings + cosine similarity
  history.py                event history (SQLite)
  audio_utils.py            reading files, 16 kHz mono conversion
  assets/background_embeddings.npy   everyday-sound embeddings for custom sounds
static/                     the website (HTML/CSS/JavaScript, no frameworks)
config/thresholds.json      tuned thresholds (made by the evaluation)
tests/test_events.py        12 tests for the event grouping rules (no model needed)
evaluation/
  evaluate.py               tune on one set, report on another
  build_background_bank.py  rebuilds assets/background_embeddings.npy from ESC-50
  results/                  latest evaluation report
my_recordings/              put your own tune/test recordings here
test_clips/                 real test recordings (ESC-50) + a live demo file + synthetic custom-sound demo
data/                       created at runtime: alerts.db, custom sounds
```

Credits: YAMNet by Google (Apache 2.0). ESC-50 by K. J. Piczak (CC BY-NC 3.0, for evaluation only).
