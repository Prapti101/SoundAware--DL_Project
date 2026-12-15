"""SoundAware - Streamlit version (for Streamlit Community Cloud).

Uses exactly the same model and code as the local web app (app/ folder):
YAMNet scores -> per-sound thresholds -> smoothing -> event grouping -> alerts,
plus "What is this sound?", custom sounds and history.

Difference from the local version: Streamlit cannot keep a microphone stream
open, so here you RECORD a clip (or upload one) and it is analysed.
For continuous live listening, run the local version:  python run.py

Run locally:  streamlit run streamlit_app.py
"""
from __future__ import annotations

import hashlib
import html
import time
import uuid
from pathlib import Path

import numpy as np
import pandas as pd
import streamlit as st

from app.audio_utils import load_audio_bytes
from app.custom_sounds import MAX_SAMPLES, MIN_SAMPLES, CustomSoundStore
from app.detector import Engine, describe, detect_clip
from app.events import describe_event
from app.history import EventRecorder, History
from app.model import SAMPLE_RATE, get_model

ROOT = Path(__file__).resolve().parent
EXAMPLES = ROOT / "examples"
MAX_SECONDS = 120

st.set_page_config(page_title="SoundAware", page_icon="👂", layout="wide")


# ---------------------------------------------------------------- model + per-visitor storage
@st.cache_resource(show_spinner="Loading YAMNet (first start downloads ~18 MB)…")
def load_model():
    return get_model()


def visitor():
    """Each browser session gets its own custom sounds and history (kept until the app restarts)."""
    if "visitor" not in st.session_state:
        vid = uuid.uuid4().hex[:12]
        base = ROOT / "data" / "streamlit_sessions" / vid
        model = load_model()
        store = CustomSoundStore(model, base / "custom_sounds")
        st.session_state.visitor = {
            "engine": Engine(model, store), "store": store,
            "history": History(base / "alerts.db"),
        }
    return st.session_state.visitor


# ---------------------------------------------------------------- styling (same look as the web app)
ICONS = {  # simple emoji stand-ins for the SVG icons of the web app
    "doorbell": "🔔", "knock": "🚪", "baby_cry": "👶", "smoke_alarm": "🚨", "siren": "🚓", "custom": "✨",
}
st.markdown("""
<style>
.stApp { background: linear-gradient(170deg, #2b2654 0%, #4a3f86 38%, #b8a6e3 100%) fixed; }
[data-testid="stSidebar"] { background: linear-gradient(180deg, #2d2752, #221d40); }
[data-testid="stSidebar"] * { color: #fff !important; }
[data-testid="stHeader"] { background: transparent; }
h1.hello { color: #fff; font-size: 3.2rem; margin: 0; }
p.sub { color: #f1ecff; font-size: 1.15rem; margin-top: 0; }
/* cards: every st.container(key="card_...") */
[class*="st-key-card_"] { background: rgba(246,240,255,.94); border-radius: 22px; padding: 18px 22px;
  border: 1px solid rgba(255,255,255,.7); box-shadow: 0 14px 40px rgba(40,20,100,.18); }
[class*="st-key-card_"] p, [class*="st-key-card_"] li, [class*="st-key-card_"] label,
[class*="st-key-card_"] h3, [class*="st-key-card_"] [data-testid="stCaptionContainer"] { color: #241f3d !important; }
[class*="st-key-card_"] [data-testid="stCaptionContainer"] p { color: #5d5779 !important; }
[data-testid="stMain"] [data-testid="stCaptionContainer"] p { color: #f1ecff; }
.alert-big { border-radius: 22px; padding: 26px; text-align: center; color: #fff; margin-bottom: 10px;
  box-shadow: 0 0 40px var(--c); background: var(--c); animation: pulse 1.4s ease-in-out infinite; }
.alert-big .ico { font-size: 4.5rem; line-height: 1; }
.alert-big .ttl { font-size: 2.4rem; font-weight: 800; }
.alert-big .sub2 { font-size: 1.1rem; opacity: .95; }
@keyframes pulse { 50% { filter: brightness(1.18); } }
@media (prefers-reduced-motion: reduce) { .alert-big { animation: none; } }
.heard { border-radius: 22px; padding: 22px; text-align: center; background: rgba(240,234,255,.95); margin-bottom: 10px; }
.heard .k { color: #5d5779; } .heard .ttl { font-size: 2rem; font-weight: 800; color: #4e33b4; }
.pill { display: inline-block; background: #fff; border-radius: 999px; padding: 4px 14px; margin-top: 6px; color: #241f3d; }
.bar { display: grid; grid-template-columns: minmax(120px, 230px) 1fr 48px; gap: 10px; align-items: center; margin: 5px 0; color: #241f3d; }
.bar .t { height: 13px; border-radius: 999px; background: rgba(139,108,240,.18); overflow: hidden; }
.bar .t span { display: block; height: 100%; background: linear-gradient(90deg, #a78bfa, #6c4fd8); border-radius: 999px; }
.bar.first b { color: #4e33b4; font-size: 1.1rem; }
.ev { display: grid; grid-template-columns: 34px 1fr auto; gap: 10px; align-items: center; padding: 8px 10px;
  border-radius: 12px; background: #fff; margin: 6px 0; color: #241f3d; border-left: 5px solid var(--c); }
.ev .i { font-size: 1.4rem; text-align: center; } .ev .n { font-weight: 700; } .ev .s { color: #5d5779; font-size: .92rem; }
.ev .w { text-align: right; font-size: .85rem; color: #5d5779; white-space: nowrap; }
.cnt { background: var(--c); color: #fff; border-radius: 999px; padding: 0 8px; font-size: .85rem; margin-left: 4px; }
.badge { border-radius: 999px; padding: 1px 9px; font-size: .78rem; font-weight: 700; background: #fde8e8; color: #b42318; margin-left: 4px; }
.brand { text-align: center; } .brand .n { font-size: 1.9rem; font-weight: 700; } .brand .logo { font-size: 3rem; }
</style>
""", unsafe_allow_html=True)


def esc(s) -> str:
    return html.escape(str(s))


def fmt_dur(s: float) -> str:
    s = int(round(max(0.0, s)))
    return f"{s} s" if s < 60 else f"{s // 60} min {s % 60} s"


def local_time(ts: float) -> str:
    """Show times in the visitor's own time zone (the cloud server runs on UTC)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo
    try:
        tz = ZoneInfo(st.context.timezone) if st.context.timezone else None
    except Exception:
        tz = None
    return datetime.fromtimestamp(ts, tz).strftime("%d %b, %H:%M:%S")


def icon_for(key: str) -> str:
    return ICONS.get("custom" if str(key).startswith("custom_") else key, "•")


# ---------------------------------------------------------------- analysis
def analyse(wav: np.ndarray, name: str, source: str) -> dict:
    v = visitor()
    engine: Engine = v["engine"]
    windows, events = detect_clip(engine, wav)
    for ev in events:
        ev["summary"] = describe_event(ev)
    # store alert events in this visitor's history (everyday sounds too for recordings)
    rec = EventRecorder(v["history"], source, file_name=name, save_sounds=(source == "recording"))
    rec.record([{"type": "end", "event": ev} for ev in events])
    all_scores = np.stack([w.all_scores for w in windows])
    peak = all_scores.max(axis=0)
    names = engine.model.class_names
    guesses = describe(peak, names, n=8)
    silent = peak[names.index("Silence")] > 0.9 and (not guesses or guesses[0][1] < 0.2)
    sounds = engine.all_sounds()
    timeline = pd.DataFrame([{"time (s)": w.t, "sound": sounds[k]["name"], "score": v_}
                             for w in windows for k, v_ in w.scores.items() if k in sounds])
    return {"name": name, "source": source, "duration": wav.size / SAMPLE_RATE, "events": events,
            "alerts": [a for w in windows for a in w.alerts if not a["repeat"]],
            "guesses": guesses, "silent": bool(silent), "timeline": timeline, "sounds": sounds}


def run_once(data: bytes, name: str, source: str, input_key: str):
    """Analyse audio only when THIS input has new audio.

    Streamlit re-runs the whole script on every click, and the other inputs
    (e.g. an old uploaded file) still hold their old audio. Each input remembers
    what it already analysed, so only a new recording/file/example is analysed.
    """
    digest = hashlib.md5(data).hexdigest()
    seen = st.session_state.setdefault("seen", {})
    if seen.get(input_key) == digest:
        return
    seen[input_key] = digest
    try:
        wav = load_audio_bytes(data)
    except ValueError as e:
        st.session_state.result = {"error": str(e)}
        return
    if wav.size < SAMPLE_RATE // 2 or wav.size > MAX_SECONDS * SAMPLE_RATE:
        st.session_state.result = {"error": f"Please use audio between 0.5 and {MAX_SECONDS} seconds."}
    else:
        with st.spinner("Listening to the clip…"):
            st.session_state.result = analyse(wav, name, source)


def event_html(ev: dict) -> str:
    color = ev.get("color") or "#7C6FA8"
    ico = icon_for(ev["key"]) if ev["kind"] == "alert" else "•"
    cnt = f'<span class="cnt">×{ev["occurrences"]}</span>' if ev["occurrences"] > 1 else ""
    badge = '<span class="badge">alert</span>' if ev["kind"] == "alert" else ""
    return (f'<div class="ev" style="--c:{color}"><div class="i">{ico}</div>'
            f'<div><div class="n">{esc(ev["name"])} {cnt}{badge}</div><div class="s">{esc(ev["summary"])}</div></div>'
            f'<div class="w">{ev["start"]:.1f}–{ev["end"]:.1f} s<br>{fmt_dur(ev["duration"])}</div></div>')


def show_result(r: dict):
    if "error" in r:
        st.error(r["error"])
        return
    alert_events = [e for e in r["events"] if e["kind"] == "alert"]
    top = r["guesses"][0] if r["guesses"] and not r["silent"] else None
    left, right = st.columns([1, 1.25], gap="large")
    with left:
        if alert_events:
            for ev in alert_events:
                n = ev["occurrences"]
                st.markdown(
                    f'<div class="alert-big" style="--c:{ev["color"]}"><div class="ico">{icon_for(ev["key"])}</div>'
                    f'<div class="ttl">{esc(ev["name"])} Detected!{f" ×{n}" if n > 1 else ""}</div>'
                    f'<div class="sub2">{esc(ev["summary"])} · peak confidence {ev["peak"] * 100:.1f}% · '
                    f'at {ev["start"]:.1f} s</div></div>', unsafe_allow_html=True)
        else:
            title = esc(top[0]) if top else "Silence"
            pill = (f"{top[1] * 100:.0f}% · not an alert sound" if top else "Nothing clear was heard")
            st.markdown(f'<div class="heard"><div class="k">Sounds like</div><div class="ttl">{title}</div>'
                        f'<div class="pill">{pill}</div></div>', unsafe_allow_html=True)
        st.caption(f"{esc(r['name'])} · {r['duration']:.1f} s analysed")
    with right:
        with st.container(border=False, key="card_guess"):
            st.markdown("**What is this sound?** YAMNet's best guesses out of its 521 sound types "
                        "(highest score anywhere in the clip).")
            if not top:
                st.write("The clip is (almost) silent. Try a louder recording.")
            else:
                st.markdown("".join(
                    f'<div class="bar {"first" if i == 0 else ""}"><b>{esc(l)}</b>'
                    f'<div class="t"><span style="width:{s * 100:.0f}%"></span></div><span>{s * 100:.0f}%</span></div>'
                    for i, (l, s) in enumerate(r["guesses"])), unsafe_allow_html=True)
    with st.container(border=False, key="card_events"):
        st.markdown("**Events in this clip.** Repeated detections of the same sound are grouped into one event.")
        st.markdown("".join(event_html(e) for e in r["events"]) or
                    "No sound lasted long enough to count as an event.", unsafe_allow_html=True)
    with st.expander("Alert sound scores over time (with thresholds)"):
        tl = r["timeline"]
        keep = tl.groupby("sound")["score"].max()
        tl = tl[tl["sound"].isin(keep[keep >= 0.05].index)]
        if tl.empty:
            st.write("No alert sound scored above 5% in this clip.")
        else:
            st.line_chart(tl, x="time (s)", y="score", color="sound", height=240)
            st.caption("Thresholds: " + ", ".join(
                f"{s['name']} {s['threshold']:.2f}" for s in r["sounds"].values() if s["name"] in set(tl["sound"])))


# ---------------------------------------------------------------- pages
def page_home():
    st.markdown('<h1 class="hello">Hello! 👋</h1><p class="sub">Let\'s make your home sound safer and more accessible.</p>',
                unsafe_allow_html=True)
    with st.container(border=False, key="card_intro"):
        st.markdown("Record a sound, upload a clip or try an example. SoundAware tells you what it is and raises "
                    "an alert for a **doorbell, knocking, baby crying, smoke alarm, siren** or your own custom sounds.")
        st.caption("This online version analyses recordings. For continuous live listening with full-screen "
                   "alerts, run the local version on your computer (python run.py). See the README.")
        tab_rec, tab_up, tab_ex = st.tabs(["🎙️ Record", "📁 Upload a clip", "🎧 Examples"])
        with tab_rec:
            audio = st.audio_input("Press the microphone, make or play the sound, then press stop.", key="rec_home")
            if audio is not None:
                run_once(audio.getvalue(), f"Recording {local_time(time.time())}", "recording", "record")
        with tab_up:
            up = st.file_uploader("Audio file (wav, mp3, ogg, flac, m4a), up to 2 minutes",
                                  type=["wav", "mp3", "ogg", "flac", "m4a", "webm"], key="up_home")
            if up is not None:
                run_once(up.getvalue(), up.name, "file", "upload")
        with tab_ex:
            files = sorted(p.name for p in EXAMPLES.glob("*.wav"))
            choice = st.selectbox("Real recordings from the ESC-50 dataset", files,
                                  format_func=lambda f: f.replace("_", " ").replace(".wav", ""))
            st.audio(str(EXAMPLES / choice))
            if st.button("Analyse this example", type="primary"):
                st.session_state.setdefault("seen", {}).pop("example", None)   # a click always re-analyses
                run_once((EXAMPLES / choice).read_bytes(), choice, "example", "example")
    if st.session_state.get("result"):
        show_result(st.session_state.result)


def page_custom():
    v = visitor()
    store: CustomSoundStore = v["store"]
    st.markdown('<h1 class="hello">Custom Sound ✨</h1><p class="sub">Teach a sound that is unique to your home, '
                'e.g. a musical doorbell.</p>', unsafe_allow_html=True)
    with st.container(border=False, key="card_custom_intro"):
        st.markdown(f"1. Give the sound a name.  \n2. Record it **{MIN_SAMPLES} to {MAX_SAMPLES} times** "
                    f"(or upload clips).  \n3. After {MIN_SAMPLES} recordings it is active: every recording or "
                    "clip you analyse on Home is checked for it.")
        st.caption("No retraining: SoundAware keeps YAMNet embeddings of your recordings and compares new audio "
                   "by cosine similarity. Custom sounds are kept for this browser session only.")
        with st.form("new_custom", clear_on_submit=True):
            name = st.text_input("Sound name", placeholder="Musical doorbell", max_chars=40)
            if st.form_submit_button("Add sound", type="primary") and name.strip():
                store.create(name)
                st.rerun()
    for s in store.list():
        with st.container(border=False, key=f"card_custom_{s['id']}"):
            n = s["n_samples"]
            c1, c2 = st.columns([3, 1])
            with c1:
                st.markdown(f"### ✨ {esc(s['name'])}")
                if s["ready"]:
                    weak = s.get("separation") is not None and s["separation"] < 0
                    st.markdown(("🟠 **Active (weak match):** looks like some everyday sounds, so a strict "
                                 "threshold is used and it may be missed." if weak else "🟢 **Active**")
                                + f" · match threshold {s['threshold']}")
                else:
                    st.markdown(f"🟡 {MIN_SAMPLES - n} more recording(s) needed")
                st.progress(n / MAX_SAMPLES, text=f"{n} / {MAX_SAMPLES} recordings")
            with c2:
                if st.button("Delete", key=f"del_{s['id']}"):
                    store.delete(s["id"])
                    st.rerun()
            if n < MAX_SAMPLES:
                a = st.audio_input("Record one example of the sound", key=f"rec_{s['id']}_{n}")
                u = st.file_uploader("…or upload a clip", type=["wav", "mp3", "ogg", "flac", "m4a"],
                                     key=f"up_{s['id']}_{n}")
                clip = a or u
                if clip is not None:
                    try:
                        wav = load_audio_bytes(clip.getvalue())
                        if wav.size > 15 * SAMPLE_RATE:
                            raise ValueError("Keep each recording under 15 seconds.")
                        with st.spinner("Saving…"):
                            store.add_sample(s["id"], wav)
                        st.rerun()
                    except ValueError as e:
                        st.error(str(e))


def page_history():
    v = visitor()
    st.markdown('<h1 class="hello">History 🕒</h1><p class="sub">One line per event: repeated detections are '
                'grouped, with start, end, duration and count.</p>', unsafe_allow_html=True)
    with st.container(border=False, key="card_history"):
        c1, c2 = st.columns([3, 1])
        with c1:
            kind = st.segmented_control("Show", ["Alert sounds", "All sounds"], default="Alert sounds")
        with c2:
            if st.button("Clear history"):
                v["history"].clear()
                st.rerun()
        rows = v["history"].events(limit=500, kind="alert" if kind != "All sounds" else None)
        if not rows:
            st.write("No events yet. Analyse a recording or clip on the Home page.")
        for r in rows:
            r["summary"] = describe_event({"name": r["name"], "kind": r["kind"],
                                           "duration": r["duration"] or 0, "occurrences": r["occurrences"]})
            when = local_time(r["start_time"])
            where = {"recording": "Recording", "file": "File", "example": "Example"}.get(r["source"], r["source"])
            ev = {"key": r["sound"], "kind": r["kind"], "color": r["color"], "name": r["name"],
                  "occurrences": r["occurrences"], "summary": f'{r["summary"]} · peak {r["confidence"] * 100:.0f}% · '
                  f'{where}: {r["file_name"] or ""}'}
            ico = icon_for(r["sound"]) if r["kind"] == "alert" else "•"
            cnt = f'<span class="cnt">×{r["occurrences"]}</span>' if r["occurrences"] > 1 else ""
            st.markdown(
                f'<div class="ev" style="--c:{r["color"] or "#7C6FA8"}"><div class="i">{ico}</div>'
                f'<div><div class="n">{esc(r["name"])} {cnt}</div><div class="s">{esc(ev["summary"])}</div></div>'
                f'<div class="w">{when}<br>{fmt_dur(r["duration"] or 0)}'
                + (f' · at {r["file_offset"]:.1f} s' if r["file_offset"] is not None else "")
                + "</div></div>", unsafe_allow_html=True)


# ---------------------------------------------------------------- sidebar + routing
with st.sidebar:
    st.markdown('<div class="brand"><div class="logo">👂</div><div class="n">SoundAware</div>'
                '<div>Hear More. Live Better.</div></div>', unsafe_allow_html=True)
    page = st.radio("Menu", ["🏠 Home", "✨ Custom Sound", "🕒 History"], label_visibility="collapsed")
    st.markdown("---")
    st.markdown("An AI-powered assistant for hearing accessibility 💛")
    st.caption("Model: YAMNet (Google, TF Hub), unchanged. Not a replacement for a certified smoke alarm.")

visitor()  # loads the model on first visit
{"🏠 Home": page_home, "✨ Custom Sound": page_custom, "🕒 History": page_history}[page]()
