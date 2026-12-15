SoundAware test clips
=====================

How to use
* Upload a clip: on the Home page click "Upload a clip: what sound is it?"
  and choose any .wav file here. You get the alerts plus YAMNet's top guesses.
* Live demo: start listening, then play 3_live_demo/live_demo_sequence.wav from a
  phone or speaker next to the laptop. See TIMELINE.txt for what plays when.
* Custom sound demo: see 4_custom_sound_demo_SYNTHETIC/README.txt.

Folders
1_alert_sounds/   REAL recordings of knocking, baby crying and siren (5 each)
2_other_sounds/   REAL everyday sounds that should NOT alert (some are tricky:
                  alarm clock, footsteps, laughing, creaking door, cat)
3_live_demo/      one 49 s file made by joining clips from the folders above
4_custom_sound_demo_SYNTHETIC/   computer-generated chimes (NOT real recordings)

WHAT_THE_APP_SAID.csv = what SoundAware actually reported for every file
(tested 2026-12-14 with the shipped thresholds). Not every alert sound is
caught and one everyday sound causes a false alert - that is the real
behaviour, not a bug in the clips:
  knocking 3/5 alerted, baby crying 4/5, siren 2/5,
  everyday sounds: 1 false alert in 22 (creaking door -> "Baby Crying").

No doorbell or smoke alarm clips: ESC-50 has none. Record your own (ring your
doorbell, press the smoke alarm TEST button) - see my_recordings/HOW_TO_RECORD.txt.

Important: these clips come from ESC-50 folds 4-5, the TEST part of the
evaluation. Don't copy them into my_recordings/tune/, or the evaluation
would no longer be fair.

Credits / licence
Real clips: ESC-50 dataset by Karol J. Piczak (2015), clips originally from
freesound.org, licensed CC BY-NC 3.0 (non-commercial use, attribution).
https://github.com/karolpiczak/ESC-50  - the original file name of every clip
is listed in WHAT_THE_APP_SAID.csv (column "ESC-50 source file").
