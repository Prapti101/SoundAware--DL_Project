"""Custom sounds taught by the user (e.g. a musical doorbell).

No retraining. For each recording we keep YAMNet embeddings of its loud
part. New audio is compared with cosine similarity.

How matching works:
  * Each recording becomes one "prototype" (average embedding of its loud windows).
  * Embeddings are centred by subtracting the average embedding of many
    everyday sounds (background bank from ESC-50). This makes similarity
    focus on what is special about the sound.
  * Score of a new window = mean of its 3 best similarities to the prototypes.
  * Threshold is set automatically: slightly below how similar your
    recordings are to each other (leave-one-out), and always above how
    similar everyday sounds (background bank) are to them.
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path

import numpy as np

from .audio_utils import rms
from .model import SAMPLE_RATE, WINDOW_SAMPLES
from .sounds import CUSTOM_COLOR

ROOT = Path(__file__).resolve().parent.parent
STORE_DIR = ROOT / "data" / "custom_sounds"
BANK_PATH = ROOT / "app" / "assets" / "background_embeddings.npy"

MIN_SAMPLES = 5
MAX_SAMPLES = 10
SILENCE_RMS = 0.002  # about -54 dBFS: quieter windows never match
TOP_K = 3
POS_MARGIN = 0.10  # how far below your own recordings a match may be (chosen on synthetic chimes)


def _norm(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.maximum(n, 1e-9)


class CustomSoundStore:
    def __init__(self, engine_model, store_dir: Path = STORE_DIR):
        self.model = engine_model
        self.dir = store_dir
        self.dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.version = 0
        if BANK_PATH.exists():
            bank = np.load(BANK_PATH).astype(np.float32)
            self.center = bank.mean(axis=0)
            self.bank = _norm(bank - self.center)
        else:
            self.center = np.zeros(1024, dtype=np.float32)
            self.bank = None
        self.sounds: dict[str, dict] = {}
        self._load_all()

    # ---------- storage ----------
    def _load_all(self):
        for meta_path in self.dir.glob("*/meta.json"):
            meta = json.loads(meta_path.read_text())
            emb_path = meta_path.parent / "prototypes.npy"
            meta["prototypes"] = np.load(emb_path) if emb_path.exists() else np.zeros((0, 1024), np.float32)
            self.sounds[meta["id"]] = meta
        self._refresh()

    def _save(self, sid: str):
        meta = {k: v for k, v in self.sounds[sid].items()
                if k != "prototypes" and not k.startswith("_")}
        folder = self.dir / sid
        folder.mkdir(exist_ok=True)
        (folder / "meta.json").write_text(json.dumps(meta, indent=2))
        np.save(folder / "prototypes.npy", self.sounds[sid]["prototypes"])

    def _refresh(self):
        # Pre-compute centred, normalised prototypes for fast matching.
        for s in self.sounds.values():
            p = s["prototypes"]
            s["_proto_n"] = _norm(p - self.center) if len(p) else p
        self.version += 1

    # ---------- public API ----------
    def list(self) -> list[dict]:
        return [{k: v for k, v in s.items() if not k.startswith("_") and k != "prototypes"}
                for s in self.sounds.values()]

    def create(self, name: str) -> dict:
        name = re.sub(r"\s+", " ", name).strip()[:40]
        if not name:
            raise ValueError("Please give the sound a name.")
        sid = "custom_" + uuid.uuid4().hex[:8]
        with self.lock:
            self.sounds[sid] = {"id": sid, "name": name, "created": time.time(),
                                "n_samples": 0, "threshold": None, "ready": False,
                                "separation": None,
                                "prototypes": np.zeros((0, 1024), np.float32)}
            self._save(sid)
            self._refresh()
        return self.list_one(sid)

    def list_one(self, sid: str) -> dict:
        return next(s for s in self.list() if s["id"] == sid)

    def delete(self, sid: str):
        import shutil
        with self.lock:
            self.sounds.pop(sid, None)
            shutil.rmtree(self.dir / sid, ignore_errors=True)
            self._refresh()

    def _clip_embeddings(self, wav16k: np.ndarray) -> np.ndarray:
        """Embeddings of the loud windows of one recording."""
        wav = np.asarray(wav16k, np.float32)
        if wav.size < WINDOW_SAMPLES:
            wav = np.pad(wav, (0, WINDOW_SAMPLES - wav.size))
        hop = SAMPLE_RATE // 4
        ends = range(WINDOW_SAMPLES, wav.size + 1, hop)
        wins = [wav[e - WINDOW_SAMPLES:e] for e in ends]
        levels = np.array([rms(w) for w in wins])
        if levels.max() < SILENCE_RMS:
            raise ValueError("The recording is almost silent. Move closer to the sound and try again.")
        keep = levels >= max(SILENCE_RMS, 0.3 * levels.max())
        embs = [self.model.run(w)[1].mean(axis=0) for w, k in zip(wins, keep) if k]
        return np.stack(embs).astype(np.float32)

    def add_sample(self, sid: str, wav16k: np.ndarray) -> dict:
        if sid not in self.sounds:
            raise KeyError(sid)
        if self.sounds[sid]["n_samples"] >= MAX_SAMPLES:
            raise ValueError(f"Already have {MAX_SAMPLES} recordings.")
        proto = self._clip_embeddings(wav16k).mean(axis=0, keepdims=True)
        with self.lock:
            s = self.sounds[sid]
            s["prototypes"] = np.concatenate([s["prototypes"], proto])
            s["n_samples"] = len(s["prototypes"])
            self._calibrate(s)
            self._save(sid)
            self._refresh()
            # Save the audio too, so the user can re-check later.
            import soundfile as sf
            sf.write(self.dir / sid / f"sample_{s['n_samples']}.wav", wav16k, SAMPLE_RATE)
        return self.list_one(sid)

    def _score(self, emb_n: np.ndarray, proto_n: np.ndarray) -> np.ndarray:
        """emb_n: [N,1024] centred+normalised. Returns [N] scores."""
        if proto_n.shape[0] == 0:
            return np.zeros(emb_n.shape[0], dtype=np.float32)
        sims = emb_n @ proto_n.T
        k = min(TOP_K, proto_n.shape[0])
        return np.sort(sims, axis=1)[:, -k:].mean(axis=1)

    def _calibrate(self, s: dict):
        n = len(s["prototypes"])
        if n < MIN_SAMPLES:
            s["ready"], s["threshold"] = False, None
            return
        p = _norm(s["prototypes"] - self.center)
        # Leave-one-out: how similar is each recording to the OTHER recordings?
        pos = np.array([self._score(p[i:i + 1], np.delete(p, i, axis=0))[0] for i in range(n)])
        pos_low = float(np.min(pos))
        if self.bank is not None:
            neg = self._score(self.bank, p)
            neg_high = float(np.quantile(neg, 0.995))
            if pos_low > neg_high:
                # Just below how similar your recordings are to each other,
                # but always above everyday sounds.
                thr = max(pos_low - POS_MARGIN, neg_high + 0.02)
            else:
                # Hard to tell apart from everyday sounds: favour fewer false alerts.
                thr = neg_high + 0.02
            s["separation"] = round(pos_low - neg_high, 3)
        else:
            thr = pos_low - POS_MARGIN
        s["threshold"] = round(float(thr), 3)
        s["ready"] = True

    def sound_settings(self) -> dict[str, dict]:
        """Settings in the same format as built-in sounds (for the detector)."""
        return {sid: {"name": s["name"], "threshold": s["threshold"], "need": 2, "of": 3,
                      "burst_gap_s": 1.0, "merge_gap_s": 60, "color": CUSTOM_COLOR, "custom": True}
                for sid, s in self.sounds.items() if s.get("ready")}

    def similarities(self, emb: np.ndarray, level: float) -> dict[str, float]:
        out = {}
        if level < SILENCE_RMS:
            return {sid: 0.0 for sid, s in self.sounds.items() if s.get("ready")}
        e = _norm((emb - self.center)[None, :])
        for sid, s in self.sounds.items():
            if s.get("ready"):
                out[sid] = round(float(self._score(e, s["_proto_n"])[0]), 4)
        return out
