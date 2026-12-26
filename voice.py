"""Stage 4+: Local Voice (TTS) with optional VoiceStudio OpenAI-compatible engine and sapi_cpu fallback."""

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

DEFAULT_VOICESTUDIO_URL = "http://127.0.0.1:3900"
DEFAULT_VOICESTUDIO_VOICE = "default"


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
    """Local TTS client: defaults to sapi_cpu, optional VoiceStudio OpenAI-compatible speech API."""

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        self.cache_dir: str = CACHE_DIR
        os.makedirs(self.cache_dir, exist_ok=True)
        self._last_activity: float = time.time()
        self._warmup_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.last_fallback_reason: str = ""
        self._last_logged_fallback: str = ""
        self.reload_config(config or {})

    def reload_config(self, config: Dict[str, Any]) -> None:
        """Apply updated config.json settings live without restarting server.py."""
        self.config = config or {}
        tts_cfg = self.config.get("tts", {}) if isinstance(self.config.get("tts"), dict) else {}

        self.active_engine = str(
            self.config.get("tts_engine")
            or tts_cfg.get("engine")
            or "sapi_cpu"
        ).strip().lower()

        self.voicestudio_url = str(
            self.config.get("voicestudio_url")
            or tts_cfg.get("voicestudio_url")
            or tts_cfg.get("base_url")
            or DEFAULT_VOICESTUDIO_URL
        ).strip().rstrip("/")

        top_voice = str(self.config.get("voicestudio_voice") or "").strip()
        nested_voice = str(tts_cfg.get("voicestudio_voice") or "").strip()
        self.voicestudio_voice = top_voice or nested_voice or DEFAULT_VOICESTUDIO_VOICE

        self._voicestudio_api_key = str(
            self.config.get("voicestudio_api_key")
            or tts_cfg.get("voicestudio_api_key")
            or ""
        ).strip()

        raw_timeout = (
            self.config.get("voicestudio_timeout_s")
            if self.config.get("voicestudio_timeout_s") is not None
            else tts_cfg.get("voicestudio_timeout_s")
        )
        try:
            self.voicestudio_timeout_s = max(1.0, float(raw_timeout)) if raw_timeout is not None else 30.0
        except (TypeError, ValueError):
            self.voicestudio_timeout_s = 30.0

        self.base_url = self.voicestudio_url

    def start_warmup_loop(self, interval_s: int = 600) -> None:
        """Start 10-minute idle warm-up ping daemon thread."""
        if self._warmup_thread and self._warmup_thread.is_alive():
            return

        def _loop() -> None:
            while not self._stop_event.wait(timeout=60):
                if time.time() - self._last_activity >= interval_s:
                    if self.active_engine == "voicestudio":
                        self.ping()
                    self._last_activity = time.time()

        self._warmup_thread = threading.Thread(target=_loop, daemon=True)
        self._warmup_thread.start()

    def _auth_headers(self) -> Dict[str, str]:
        headers: Dict[str, str] = {}
        if self._voicestudio_api_key:
            headers["Authorization"] = f"Bearer {self._voicestudio_api_key}"
        return headers

    def ping(self) -> bool:
        """Ping VoiceStudio endpoint if reachable."""
        if not self.voicestudio_url:
            return False
        for path in ("/v1/audio/voices", "/health"):
            try:
                req = urllib.request.Request(
                    self.voicestudio_url + path,
                    headers=self._auth_headers(),
                    method="GET",
                )
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    if 200 <= resp.status < 300:
                        return True
            except Exception:
                continue
        return False

    def list_voices(self, timeout_s: float = 2.5) -> Dict[str, Any]:
        """Proxy GET {voicestudio_url}/v1/audio/voices without leaking API keys."""
        if not self.voicestudio_url:
            return {"ok": False, "source": "voicestudio", "voices": [], "error": "voicestudio_url not configured"}

        url = self.voicestudio_url + "/v1/audio/voices"
        req = urllib.request.Request(url, headers=self._auth_headers(), method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            voices = body.get("voices") if isinstance(body, dict) else body
            if not isinstance(voices, list):
                voices = body.get("data", []) if isinstance(body, dict) else []
            return {
                "ok": True,
                "source": "voicestudio",
                "url": self.voicestudio_url,
                "active_engine": self.active_engine,
                "voices": voices,
            }
        except urllib.error.HTTPError as exc:
            return {
                "ok": False,
                "source": "voicestudio",
                "active_engine": self.active_engine,
                "voices": [],
                "error": f"HTTP {exc.code}",
            }
        except Exception:
            return {
                "ok": False,
                "source": "voicestudio",
                "active_engine": self.active_engine,
                "voices": [],
                "error": "VoiceStudio offline or unreachable",
            }

    def _cache_key(self, text: str, engine: str = "sapi_cpu") -> str:
        raw = f"{engine}|{self.voicestudio_voice}|{text}" if engine == "voicestudio" else text
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def _record_fallback(self, reason: str) -> None:
        self.last_fallback_reason = reason
        if reason and reason != self._last_logged_fallback:
            self._last_logged_fallback = reason
            print(f"[TTS] VoiceStudio fallback to sapi_cpu: {reason}", flush=True)

    def _synth_voicestudio(self, text: str, out_path: str) -> bool:
        """Synthesize via OpenAI-compatible POST /v1/audio/speech with clear fallback logging."""
        if not self.voicestudio_url:
            self._record_fallback("voicestudio_url is empty")
            return False
        url = self.voicestudio_url + "/v1/audio/speech"
        voice_id = self.voicestudio_voice or DEFAULT_VOICESTUDIO_VOICE
        payload = json.dumps({
            "model": "tts-1",
            "voice": voice_id,
            "input": text,
            "response_format": "wav",
        }).encode("utf-8")
        headers = {"Content-Type": "application/json", **self._auth_headers()}
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.voicestudio_timeout_s) as resp:
                data = resp.read()
                ctype = resp.headers.get("Content-Type", "")
            if data[:4] == b"RIFF" and len(data) > 44:
                with open(out_path, "wb") as f:
                    f.write(data)
                self.last_fallback_reason = ""
                self._last_logged_fallback = ""
                return True
            self._record_fallback(f"invalid WAV response (bytes={len(data)}, content-type={ctype!r}, voice={voice_id})")
            return False
        except urllib.error.HTTPError as exc:
            try:
                err_body = exc.read().decode("utf-8", "ignore").strip()[:160]
            except Exception:
                err_body = ""
            self._record_fallback(f"HTTP {exc.code} (voice={voice_id}) {err_body}".strip())
            return False
        except Exception as exc:
            self._record_fallback(f"{type(exc).__name__}: {exc} (url={url}, voice={voice_id})")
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
        """Synthesize a single chunk to a cached WAV file (sapi_cpu default; optional VoiceStudio with fallback)."""
        self._last_activity = time.time()
        clean = strip_control_tags(text)
        if not clean:
            return {"error": "Empty text", "engine": "none"}

        # Optional VoiceStudio path (only attempted when explicitly switched on)
        fallback_reason = ""
        if self.active_engine == "voicestudio":
            vs_key = self._cache_key(clean, engine="voicestudio")
            vs_file = f"{vs_key}.wav"
            vs_path = os.path.join(self.cache_dir, vs_file)
            if os.path.isfile(vs_path) and os.path.getsize(vs_path) > 44:
                return {"url": f"/voice_cache/{vs_file}", "path": vs_path, "cached": True, "engine": "cache"}
            if self._synth_voicestudio(clean, vs_path):
                return {"url": f"/voice_cache/{vs_file}", "path": vs_path, "cached": False, "engine": "voicestudio"}
            fallback_reason = self.last_fallback_reason

        key = self._cache_key(clean, engine="sapi_cpu")
        filename = f"{key}.wav"
        out_path = os.path.join(self.cache_dir, filename)

        if os.path.isfile(out_path) and os.path.getsize(out_path) > 44:
            res: Dict[str, Any] = {
                "url": f"/voice_cache/{filename}",
                "path": out_path,
                "cached": True,
                "engine": "cache",
            }
            if fallback_reason:
                res["fallback_reason"] = fallback_reason
            return res

        if self._synth_windows_sapi(clean, out_path):
            res = {
                "url": f"/voice_cache/{filename}",
                "path": out_path,
                "cached": False,
                "engine": "sapi_cpu",
            }
            if fallback_reason:
                res["fallback_reason"] = fallback_reason
            return res

        return {"url": None, "cached": False, "engine": "web_speech"}
