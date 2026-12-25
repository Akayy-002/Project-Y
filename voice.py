"""Stage 4: Local Voice (TTS) with sentence-packed chunking, disk cache, warm-up, and CPU fallback."""

import hashlib
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(ROOT_DIR, "voice_cache")
EXPR_TAG_RE = re.compile(r"\[EXPR:[a-zA-Z0-9_-]+\]", re.IGNORECASE)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def strip_control_tags(text: str) -> str:
    """Strip [EXPR:...] tags before TTS synthesis."""
    cleaned = EXPR_TAG_RE.sub("", text or "")
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def chunk_text(text: str, max_chars: int = 170) -> List[str]:
    """Pack whole sentences into ~170-char chunks without splitting mid-sentence."""
    clean = strip_control_tags(text)
    if not clean:
        return []

    sentences = [s.strip() for s in SENTENCE_SPLIT_RE.split(clean) if s.strip()]
    chunks: List[str] = []
    current = ""

    for sent in sentences:
        if not current:
            current = sent
        elif len(current) + 1 + len(sent) <= max_chars:
            current = f"{current} {sent}"
        else:
            chunks.append(current)
            current = sent

    if current:
        chunks.append(current)
    return chunks


class VoiceEngine:
    """Local TTS client (VoiceStudio HTTP + Windows SAPI CPU fallback) with WAV cache."""

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        self.config = config or {}
        tts_cfg = self.config.get("tts", {})
        self.base_url: str = str(tts_cfg.get("base_url", "")).rstrip("/")
        self.cache_dir: str = CACHE_DIR
        os.makedirs(self.cache_dir, exist_ok=True)
        self._last_activity: float = time.time()
        self._warmup_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()

    def start_warmup_loop(self, interval_s: int = 600) -> None:
        """Start 10-minute idle warm-up ping daemon thread."""
        if self._warmup_thread and self._warmup_thread.is_alive():
            return

        def _loop() -> None:
            while not self._stop_event.wait(timeout=60):
                if time.time() - self._last_activity >= interval_s:
                    self.ping()
                    self._last_activity = time.time()

        self._warmup_thread = threading.Thread(target=_loop, daemon=True)
        self._warmup_thread.start()

    def ping(self) -> bool:
        """Ping local VoiceStudio HTTP endpoint if configured."""
        if not self.base_url:
            return False
        try:
            req = urllib.request.Request(self.base_url + "/health", method="GET")
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                return 200 <= resp.status < 300
        except Exception:
            return False

    def _cache_key(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]

    def _synth_voicestudio(self, text: str, out_path: str) -> bool:
        if not self.base_url:
            return False
        payload = json.dumps({"text": text}).encode("utf-8")
        req = urllib.request.Request(self.base_url + "/tts", data=payload, method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=15.0) as resp:
                data = resp.read()
            if data[:4] == b"RIFF":
                with open(out_path, "wb") as f:
                    f.write(data)
                return True
        except Exception:
            return False
        return False

    def _synth_windows_sapi(self, text: str, out_path: str) -> bool:
        """CPU-only Windows System.Speech WAV synthesis (0 MB VRAM)."""
        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = 1; "
            "$s.SetOutputToWaveFile($env:PY_TTS_OUT); "
            "$s.Speak($env:PY_TTS_TEXT); "
            "$s.Dispose()"
        )
        env = dict(os.environ)
        env["PY_TTS_OUT"] = out_path
        env["PY_TTS_TEXT"] = text
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                env=env,
                capture_output=True,
                timeout=20,
                check=False,
            )
            return res.returncode == 0 and os.path.isfile(out_path) and os.path.getsize(out_path) > 44
        except Exception:
            return False

    def synthesize_chunk(self, text: str) -> Dict[str, Any]:
        """Synthesize a single chunk to a cached WAV file."""
        self._last_activity = time.time()
        clean = strip_control_tags(text)
        if not clean:
            return {"error": "Empty text", "engine": "none"}

        key = self._cache_key(clean)
        filename = f"{key}.wav"
        out_path = os.path.join(self.cache_dir, filename)

        if os.path.isfile(out_path) and os.path.getsize(out_path) > 44:
            return {
                "url": f"/voice_cache/{filename}",
                "path": out_path,
                "cached": True,
                "engine": "cache",
            }

        if self._synth_voicestudio(clean, out_path):
            return {
                "url": f"/voice_cache/{filename}",
                "path": out_path,
                "cached": False,
                "engine": "voicestudio",
            }

        if self._synth_windows_sapi(clean, out_path):
            return {
                "url": f"/voice_cache/{filename}",
                "path": out_path,
                "cached": False,
                "engine": "sapi_cpu",
            }

        return {"url": None, "cached": False, "engine": "web_speech"}
