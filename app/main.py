"""SoundAware web server (FastAPI).

Run with:  python run.py      then open http://localhost:8000
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from .audio_utils import load_audio_bytes
from .custom_sounds import CustomSoundStore
from .detector import Engine, StreamingDetector, describe, detect_clip
from .events import describe_event
from .history import EventRecorder, History
from .model import SAMPLE_RATE, get_model

STATIC = Path(__file__).resolve().parent.parent / "static"
MAX_FILE_SECONDS = 600
MAX_UPLOAD_BYTES = 60 * 1024 * 1024

state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("Loading YAMNet (first run downloads ~18 MB)...", flush=True)
    model = await run_in_threadpool(get_model)
    store = CustomSoundStore(model)
    state["engine"] = Engine(model, store)
    state["store"] = store
    state["history"] = History()
    print("Ready. Open http://localhost:8000", flush=True)
    yield


app = FastAPI(title="SoundAware", lifespan=lifespan)
APP_VERSION = "3"


@app.middleware("http")
async def no_stale_pages(request, call_next):
    # Make the browser re-check the page and scripts every time, so an updated
    # version is never hidden behind an old cached copy.
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def sound_list() -> list[dict]:
    engine: Engine = state["engine"]
    return [{"key": k, "name": v["name"], "color": v.get("color"),
             "threshold": v["threshold"], "tuned": bool(v.get("tuned")),
             "custom": bool(v.get("custom"))}
            for k, v in engine.all_sounds().items()]


@app.get("/api/status")
def status():
    return {"ready": "engine" in state, "version": APP_VERSION, "sounds": sound_list()}


async def read_upload(file: UploadFile) -> np.ndarray:
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is too large (max 60 MB).")
    try:
        wav = await run_in_threadpool(load_audio_bytes, data)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if wav.size == 0:
        raise HTTPException(400, "The file has no audio.")
    if wav.size > MAX_FILE_SECONDS * SAMPLE_RATE:
        raise HTTPException(400, "Please use a file shorter than 10 minutes.")
    return wav


# ---------- 1. File detection ----------
@app.post("/api/detect-file")
async def detect_file(file: UploadFile = File(...), save: bool = Form(True),
                      name: str = Form("")):
    wav = await read_upload(file)
    file_name = (name or file.filename or "audio file")[:120]
    windows, events = await run_in_threadpool(detect_clip, state["engine"], wav)
    alerts = [a for w in windows for a in w.alerts]
    for ev in events:
        ev["summary"] = describe_event(ev)
    if save:
        # Store alert events of the file (everyday sounds of demo files are not stored).
        rec = EventRecorder(state["history"], "file", file_name=file_name, save_sounds=False)
        rec.record([{"type": "end", "event": ev} for ev in events])
    # "What is this sound?": every one of YAMNet's 521 classes, best score in
    # any window of the file, and when that happened.
    all_scores = np.stack([w.all_scores for w in windows])          # [windows, 521]
    peak = all_scores.max(axis=0)
    peak_at = all_scores.argmax(axis=0)
    names = state["engine"].model.class_names
    best = describe(peak, names, n=8)
    guesses = [{"label": l, "score": sc,
                "t": round(float(windows[peak_at[names.index(l)]].t), 2),
                # share of the file where this sound scored at least 0.3
                "share": round(float((all_scores[:, names.index(l)] >= 0.3).mean()), 3)}
               for l, sc in best]
    silence = float(peak[names.index("Silence")]) if "Silence" in names else 0.0
    top = [(g["label"], g["score"]) for g in guesses[:5]]
    return {
        "duration": round(wav.size / SAMPLE_RATE, 2),
        "alerts": alerts,
        "events": events,
        "file_name": file_name,
        "top_labels": top,
        "guesses": guesses,
        "mostly_silent": bool(silence > 0.9 and (not guesses or guesses[0]["score"] < 0.2)),
        "timeline": [{"t": round(w.t, 2), "scores": {k: round(v, 3) for k, v in w.scores.items()}}
                     for w in windows],
        "sounds": sound_list(),
    }


# ---------- 2. Live microphone ----------
@app.websocket("/ws/listen")
async def listen(ws: WebSocket):
    await ws.accept()
    detector = recorder = None

    def finish():
        # Stream stopped or restarted: close the open events and save them.
        if detector is not None:
            recorder.record(detector.flush())

    try:
        while True:
            msg = await ws.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            if msg.get("text"):
                cfg = json.loads(msg["text"])
                sr = int(cfg.get("sampleRate", SAMPLE_RATE))
                if not 8000 <= sr <= 192000:
                    await ws.send_json({"type": "error", "message": "Bad sample rate"})
                    continue
                finish()
                detector = StreamingDetector(state["engine"], sr)
                recorder = EventRecorder(state["history"], "live")   # wall clock starts now
                await ws.send_json({"type": "started", "sampleRate": sr, "wall0": recorder.wall0})
            elif msg.get("bytes") is not None and detector is not None:
                chunk = np.frombuffer(msg["bytes"], dtype=np.float32)
                results, closed = await run_in_threadpool(detector.push, chunk)
                if closed:
                    recorder.record(closed)
                for w in results:
                    recorder.record(w.events)
                    for c in w.events:
                        c["event"]["summary"] = describe_event(c["event"])
                    await ws.send_json({
                        "type": "window", "t": round(w.t, 2), "level": round(w.level, 4),
                        "scores": {k: round(v, 3) for k, v in w.scores.items()},
                        "top": w.top, "alerts": w.alerts,
                        "events": closed + w.events if closed else w.events,
                    })
                    closed = []
    except WebSocketDisconnect:
        pass
    finally:
        await run_in_threadpool(finish)


# ---------- 3. Custom sounds ----------
@app.get("/api/custom")
def custom_list():
    return state["store"].list()


@app.post("/api/custom")
def custom_create(payload: dict):
    try:
        return state["store"].create(str(payload.get("name", "")))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/custom/{sid}/sample")
async def custom_add_sample(sid: str, file: UploadFile = File(...)):
    wav = await read_upload(file)
    if wav.size > 15 * SAMPLE_RATE:
        raise HTTPException(400, "Keep each recording under 15 seconds.")
    try:
        return await run_in_threadpool(state["store"].add_sample, sid, wav)
    except KeyError:
        raise HTTPException(404, "Unknown custom sound.")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/custom/{sid}")
def custom_delete(sid: str):
    state["store"].delete(sid)
    return {"ok": True}


# ---------- 4. History (events) ----------
@app.get("/api/events")
def events(limit: int = 300, kind: str = ""):
    rows = state["history"].events(limit=max(1, min(limit, 2000)), kind=kind or None)
    for r in rows:
        r["summary"] = describe_event({"name": r["name"], "kind": r["kind"],
                                       "duration": r["duration"] or 0, "occurrences": r["occurrences"]})
    return rows


@app.get("/api/history")
def history(limit: int = 200):
    """Alert events only (used by the 'Recent Alerts' card)."""
    return events(limit=limit, kind="alert")


@app.delete("/api/history")
def history_clear():
    state["history"].clear()
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
