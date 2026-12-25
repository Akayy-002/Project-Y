"""Stage 4: Local Ears (faster-whisper small.en int8 on CPU, 0 MB VRAM)."""

import io
import re
import time
import wave
from typing import Any, Dict, Tuple

import numpy as np


SILENCE_MS = 700
FINISH_MS = 900
INTERRUPT_RE = re.compile(r"\b(stop|wait)\b", re.IGNORECASE)


def _wav_bytes_to_float32_16k(wav_bytes: bytes) -> Tuple[np.ndarray, Dict[str, Any]]:
    """Decode PCM WAV bytes to 16 kHz mono float32 numpy array plus signal stats."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        nframes = wf.getnframes()
        frames = wf.readframes(nframes)

    if sampwidth == 2:
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    elif sampwidth == 1:
        audio = (np.frombuffer(frames, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif sampwidth == 4:
        audio = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"Unsupported sample width: {sampwidth}")

    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)

    duration_s = round(len(audio) / float(framerate), 3) if framerate > 0 else 0.0
    if framerate != 16000 and len(audio) > 0:
        target_len = max(1, int(round((len(audio) / float(framerate)) * 16000)))
        x_old = np.linspace(0.0, 1.0, num=len(audio), endpoint=False)
        x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
        audio = np.interp(x_new, x_old, audio).astype(np.float32)

    peak = float(np.max(np.abs(audio))) if len(audio) > 0 else 0.0
    rms = float(np.sqrt(np.mean(audio ** 2))) if len(audio) > 0 else 0.0
    meta: Dict[str, Any] = {
        "bytes": len(wav_bytes),
        "sample_rate": framerate,
        "channels": channels,
        "duration_s": duration_s,
        "peak": round(peak, 5),
        "rms": round(rms, 5),
    }
    return audio, meta


class EarEngine:
    """CPU-only faster-whisper STT with gentle VAD, quiet-mic fallback, and interrupt detection."""

    def __init__(self, model_size: str = "small.en") -> None:
        self.model_size = model_size
        self._model: Any = None

    def _ensure_model(self) -> Any:
        if self._model is None:
            from faster_whisper import WhisperModel  # type: ignore
            self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
        return self._model

    def preload(self) -> None:
        self._ensure_model()

    @staticmethod
    def is_interrupt(text: str) -> bool:
        return bool(INTERRUPT_RE.search(text or ""))

    def transcribe_wav_bytes(self, wav_bytes: bytes) -> Dict[str, Any]:
        """Transcribe 16 kHz mono WAV bytes on CPU with diagnostics and quiet-mic fallback."""
        t0 = time.perf_counter()
        audio, meta = _wav_bytes_to_float32_16k(wav_bytes)
        model = self._ensure_model()

        segments, _info = model.transcribe(
            audio,
            language="en",
            vad_filter=True,
            vad_parameters={
                "threshold": 0.3,
                "min_silence_duration_ms": 500,
                "speech_pad_ms": 250,
            },
            beam_size=1,
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()

        vad_fallback = False
        if not text and meta["peak"] >= 0.004 and len(audio) >= 1600:
            vad_fallback = True
            gain = min(0.5 / meta["peak"], 10.0)
            boosted = np.clip(audio * gain, -1.0, 1.0).astype(np.float32)
            fb_segments, _info2 = model.transcribe(
                boosted,
                language="en",
                vad_filter=False,
                beam_size=1,
            )
            text = " ".join(seg.text.strip() for seg in fb_segments).strip()

        latency_s = round(time.perf_counter() - t0, 3)
        meta["vad_fallback"] = vad_fallback
        return {
            "text": text,
            "interrupt": self.is_interrupt(text),
            "latency_s": latency_s,
            "model": self.model_size,
            "device": "cpu",
            "debug": meta,
        }
