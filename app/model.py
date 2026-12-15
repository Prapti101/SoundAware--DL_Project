"""Loads Google's pretrained YAMNet model and runs it on audio.

YAMNet is a CNN (MobileNet v1) trained on AudioSet. It takes 16 kHz mono
audio and, for every 0.96 s patch, returns:
  * scores      - 521 numbers between 0 and 1, one per sound class
  * embeddings  - 1024 numbers that describe the sound (used for custom sounds)

We never train or change YAMNet. We only read its outputs.
"""
from __future__ import annotations

import csv
import os
import threading
from pathlib import Path

import numpy as np

SAMPLE_RATE = 16000
# 0.975 s = the smallest input that gives YAMNet exactly one 0.96 s patch.
WINDOW_SAMPLES = 15600

YAMNET_HANDLE = os.environ.get("YAMNET_MODEL", "https://tfhub.dev/google/yamnet/1")

_ROOT = Path(__file__).resolve().parent.parent
# Keep the downloaded model inside the project so it is only downloaded once.
os.environ.setdefault("TFHUB_CACHE_DIR", str(_ROOT / "models" / "tfhub_cache"))
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")


class YamnetModel:
    def __init__(self, handle: str = YAMNET_HANDLE):
        import warnings

        import tensorflow as tf  # imported here so the rest of the code loads fast

        warnings.filterwarnings("ignore", message="pkg_resources is deprecated")
        import tensorflow_hub as hub

        self._tf = tf
        self.model = hub.load(handle)
        class_map_path = self.model.class_map_path().numpy().decode("utf-8")
        with tf.io.gfile.GFile(class_map_path) as f:
            rows = list(csv.DictReader(f))
        self.class_names: list[str] = [r["display_name"] for r in rows]
        self.index = {name: i for i, name in enumerate(self.class_names)}
        self._lock = threading.Lock()
        # Warm-up call so the first real detection is not slow.
        self.run(np.zeros(WINDOW_SAMPLES, dtype=np.float32))

    def run(self, waveform: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """waveform: 1-D float32, 16 kHz mono, values in [-1, 1].

        Returns (scores [frames, 521], embeddings [frames, 1024]).
        """
        wav = np.asarray(waveform, dtype=np.float32).reshape(-1)
        if wav.size < WINDOW_SAMPLES:
            wav = np.pad(wav, (0, WINDOW_SAMPLES - wav.size))
        with self._lock:
            scores, embeddings, _ = self.model(wav)
        return scores.numpy(), embeddings.numpy()

    def label_indices(self, labels: list[str]) -> list[int]:
        """Map exact YAMNet display names to indices. Fails loudly on a typo."""
        missing = [l for l in labels if l not in self.index]
        if missing:
            raise ValueError(f"Not YAMNet class names: {missing}")
        return [self.index[l] for l in labels]


_model: YamnetModel | None = None
_model_lock = threading.Lock()


def get_model() -> YamnetModel:
    global _model
    with _model_lock:
        if _model is None:
            _model = YamnetModel()
        return _model
