"""Small audio helpers: loading files, converting to 16 kHz mono."""
from __future__ import annotations

import io
import shutil
import subprocess
from math import gcd

import numpy as np
from scipy.signal import resample_poly

from .model import SAMPLE_RATE


def to_mono(audio: np.ndarray) -> np.ndarray:
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim == 2:
        audio = audio.mean(axis=1)
    return audio


def resample(audio: np.ndarray, sr_in: int, sr_out: int = SAMPLE_RATE) -> np.ndarray:
    """High-quality resampling with an anti-aliasing filter."""
    if sr_in == sr_out:
        return audio.astype(np.float32, copy=False)
    g = gcd(int(sr_in), int(sr_out))
    return resample_poly(audio, sr_out // g, int(sr_in) // g).astype(np.float32)


def load_audio_bytes(data: bytes) -> np.ndarray:
    """Decode an audio file (wav/flac/ogg/mp3...) to 16 kHz mono float32."""
    import soundfile as sf

    try:
        audio, sr = sf.read(io.BytesIO(data), dtype="float32", always_2d=False)
    except Exception:
        # Fallback for formats libsndfile can't read (e.g. m4a), if ffmpeg exists.
        if not shutil.which("ffmpeg"):
            raise ValueError("Could not read this audio file. Try a WAV file.")
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", "pipe:0", "-ac", "1", "-ar", str(SAMPLE_RATE),
             "-f", "f32le", "pipe:1"],
            input=data, capture_output=True, check=False)
        if proc.returncode != 0:
            raise ValueError("Could not read this audio file.")
        return np.frombuffer(proc.stdout, dtype=np.float32).copy()
    return resample(to_mono(audio), sr)


def load_audio_file(path: str) -> np.ndarray:
    with open(path, "rb") as f:
        return load_audio_bytes(f.read())


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if x.size else 0.0
