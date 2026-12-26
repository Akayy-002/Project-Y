"""Hub HTTP server for Project Y (v1), bound strictly to 127.0.0.1."""

import json
import mimetypes
import os
import posixpath
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List
from urllib.parse import unquote, urlparse

from brain import BrainShelf
from hear import FINISH_MS, SILENCE_MS, EarEngine
from personality import (
    THEMES,
    get_quiz_questions,
    load_profile,
    reset_profile,
    save_profile,
    score_quiz,
    update_traits,
)
from voice import CACHE_DIR, VoiceEngine, chunk_text


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
VIEWER_DIR = os.path.join(ROOT_DIR, "viewer")
AVATARS_DIR = os.path.join(VIEWER_DIR, "avatars")
CONFIG_PATH = os.path.join(ROOT_DIR, "config.json")


def _is_blocked_path(url_path: str) -> bool:
    """Block config.json, .git/, dotfiles, memory/logs internals, and path traversal."""
    decoded = unquote(url_path)
    normalized = posixpath.normpath(decoded)
    parts = [p for p in normalized.split("/") if p]
    if not parts:
        return False
    first_lower = parts[0].lower()
    if first_lower in ("memory", "logs", "screenshots", "tools.py", "y_node.py"):
        return True
    for part in parts:
        if (
            part == ".."
            or part.startswith(".")
            or part.lower() in (
                "config.json",
                "personality_profile.json",
                "user_profile.md",
                "tool_audit.log",
                "tools.py",
                "y_node.py",
            )
        ):
            return True
    return False


def _discover_avatars() -> Dict[str, Any]:
    """List available Custom Expression Packs and Live2D model3.json rigs."""
    packs: List[Dict[str, Any]] = []
    live2d_models: List[Dict[str, str]] = []

    if os.path.isdir(AVATARS_DIR):
        for entry in sorted(os.listdir(AVATARS_DIR)):
            full = os.path.join(AVATARS_DIR, entry)
            if not os.path.isdir(full):
                continue
            pack_json = os.path.join(full, "pack.json")
            if os.path.isfile(pack_json):
                try:
                    with open(pack_json, "r", encoding="utf-8") as f:
                        meta = json.load(f)
                    packs.append({
                        "id": entry,
                        "name": meta.get("name", entry),
                        "base_url": f"/avatars/{entry}",
                        "expressions": meta.get("expressions", {}),
                    })
                except Exception:
                    pass

            for root, _dirs, files in os.walk(full):
                for fname in files:
                    if fname.endswith(".model3.json"):
                        rel = os.path.relpath(os.path.join(root, fname), VIEWER_DIR).replace("\\", "/")
                        live2d_models.append({"name": entry, "url": "/" + rel})

    return {"packs": packs, "live2d_models": live2d_models}


class HubHandler(BaseHTTPRequestHandler):
    """Handles static viewer/ files, GET /health, GET /api/avatars, and POST /chat."""

    brain_shelf: BrainShelf = None  # type: ignore[assignment]
    voice_engine: VoiceEngine = None  # type: ignore[assignment]
    ear_engine: EarEngine = None  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        return

    def handle(self) -> None:
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def finish(self) -> None:
        try:
            super().finish()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        req_path = parsed.path

        if _is_blocked_path(req_path):
            self._send_json(403, {"error": "Forbidden"})
            return

        if req_path == "/favicon.ico":
            fav = os.path.join(VIEWER_DIR, "favicon.svg")
            if os.path.isfile(fav):
                with open(fav, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/svg+xml")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(204)
                self.end_headers()
            return

        if req_path == "/health":
            health = self.brain_shelf.health()
            pc_hb = self.brain_shelf.tools.pc_heartbeat(timeout_s=1.0)
            health["pc_node"] = {"online": pc_hb.get("online", False), "host": pc_hb.get("host")}
            self._send_json(200, health)
            return

        if req_path == "/api/tools/health":
            self._send_json(200, {
                "pc_node": self.brain_shelf.tools.pc_heartbeat(timeout_s=2.0),
                "tools": [
                    "web_search", "apps", "media", "stats", "files",
                    "get_system_time", "sync_system_time", "open_app", "list_apps",
                    "set_volume", "toggle_mute", "lock_screen",
                    "get_clipboard", "set_clipboard", "take_screenshot", "list_running_apps",
                ],
                "targets": ["laptop", "pc", "both"],
            })
            return

        if req_path == "/api/tools/audit":
            self._send_json(200, {"entries": self.brain_shelf.tools.recent_audit(limit=20)})
            return

        if req_path == "/api/avatars":
            self._send_json(200, _discover_avatars())
            return

        if req_path == "/api/personality":
            self._send_json(200, {
                "questions": get_quiz_questions(),
                "profile": load_profile(),
                "themes": THEMES,
            })
            return

        if req_path == "/api/voice/config":
            self._send_json(200, {
                "silence_ms": SILENCE_MS,
                "finish_ms": FINISH_MS,
                "chunk_chars": 170,
                "stt_model": "small.en",
                "stt_device": "cpu",
                "tts_engine": self.voice_engine.active_engine,
                "voicestudio_url": self.voice_engine.voicestudio_url,
                "voicestudio_voice": self.voice_engine.voicestudio_voice,
                "voicestudio_timeout_s": self.voice_engine.voicestudio_timeout_s,
                "last_fallback_reason": self.voice_engine.last_fallback_reason,
            })
            return

        if req_path == "/api/tts/voices":
            self._send_json(200, self.voice_engine.list_voices())
            return

        if req_path == "/api/brain/models":
            self._send_json(200, self.brain_shelf.list_models())
            return

        if req_path == "/api/memory/summary":
            self._send_json(200, {"indexed_entries": len(self.brain_shelf.memory._index)})
            return

        if req_path.startswith("/voice_cache/"):
            fname = os.path.basename(req_path)
            target = os.path.abspath(os.path.join(CACHE_DIR, fname))
            cache_abs = os.path.abspath(CACHE_DIR)
            if not target.startswith(cache_abs + os.sep) or not os.path.isfile(target):
                self._send_json(404, {"error": "Not Found"})
                return
            with open(target, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        rel_path = "index.html" if req_path == "/" else req_path.lstrip("/")
        target = os.path.abspath(os.path.join(VIEWER_DIR, rel_path))
        viewer_abs = os.path.abspath(VIEWER_DIR)
        if not (target == viewer_abs or target.startswith(viewer_abs + os.sep)):
            self._send_json(403, {"error": "Forbidden"})
            return

        if not os.path.isfile(target):
            self._send_json(404, {"error": "Not Found"})
            return

        mime_type, _ = mimetypes.guess_type(target)
        if target.endswith(".svg"):
            mime_type = "image/svg+xml"
        with open(target, "rb") as f:
            data = f.read()

        self.send_response(200)
        self.send_header("Content-Type", mime_type or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _handle_save_voice_config(self, payload: Dict[str, Any]) -> None:
        client_ip = self.client_address[0] if self.client_address else ""
        if client_ip not in ("127.0.0.1", "::1"):
            self._send_json(403, {"ok": False, "error": "Forbidden: loopback only"})
            return

        with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)

        if "tts_engine" in payload:
            eng = str(payload["tts_engine"]).strip().lower()
            if eng not in ("sapi_cpu", "voicestudio"):
                self._send_json(400, {"ok": False, "error": "tts_engine must be 'sapi_cpu' or 'voicestudio'"})
                return
            cfg["tts_engine"] = eng

        if "voicestudio_url" in payload:
            url = str(payload["voicestudio_url"]).strip().rstrip("/")
            if url and not (url.startswith("http://") or url.startswith("https://")):
                self._send_json(400, {"ok": False, "error": "voicestudio_url must start with http:// or https://"})
                return
            cfg["voicestudio_url"] = url or "http://127.0.0.1:3900"

        if "voicestudio_voice" in payload:
            voice_id = str(payload["voicestudio_voice"]).strip()
            cfg["voicestudio_voice"] = voice_id or "default"

        if "voicestudio_timeout_s" in payload:
            try:
                timeout_s = float(payload["voicestudio_timeout_s"])
            except (TypeError, ValueError):
                self._send_json(400, {"ok": False, "error": "voicestudio_timeout_s must be a number"})
                return
            cfg["voicestudio_timeout_s"] = max(1.0, min(180.0, timeout_s))

        # Write UTF-8 without BOM, preserving all other keys (including pc_node.token)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)

        self.brain_shelf.config = cfg
        self.voice_engine.reload_config(cfg)
        self._send_json(200, {
            "ok": True,
            "tts_engine": self.voice_engine.active_engine,
            "voicestudio_url": self.voice_engine.voicestudio_url,
            "voicestudio_voice": self.voice_engine.voicestudio_voice,
            "voicestudio_timeout_s": self.voice_engine.voicestudio_timeout_s,
            "last_fallback_reason": self.voice_engine.last_fallback_reason,
        })

    def _handle_save_brain_config(self, payload: Dict[str, Any]) -> None:
        client_ip = self.client_address[0] if self.client_address else ""
        if client_ip not in ("127.0.0.1", "::1"):
            self._send_json(403, {"ok": False, "error": "Forbidden: loopback only"})
            return

        with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
            cfg = json.load(f)

        brains = cfg.get("brains") or {}
        target_brain = str(
            payload.get("boot_brain")
            or cfg.get("boot_brain")
            or cfg.get("active_brain")
            or self.brain_shelf.active_brain
        ).strip()
        if target_brain not in brains:
            self._send_json(400, {"ok": False, "error": f"Unknown brain '{target_brain}'"})
            return

        prev_brain = self.brain_shelf.active_brain
        prev_cfg = dict(brains.get(prev_brain, {}))
        prev_model = str(prev_cfg.get("model", ""))

        if "boot_brain" in payload:
            cfg["boot_brain"] = target_brain

        if "model" in payload:
            new_model = str(payload["model"]).strip()
            if not new_model:
                self._send_json(400, {"ok": False, "error": "Field 'model' cannot be empty"})
                return
            brains[target_brain]["model"] = new_model

        if "reasoning_effort" in payload:
            re_val = str(payload["reasoning_effort"]).strip()
            extra = brains[target_brain].get("extra_body")
            if not isinstance(extra, dict):
                extra = {}
            extra["reasoning_effort"] = re_val
            brains[target_brain]["extra_body"] = extra

        cfg["brains"] = brains

        # Write UTF-8 without BOM, preserving all other keys (including pc_node.token)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)

        new_model = str(brains[target_brain].get("model", ""))
        unloaded_model = None
        if prev_brain == "laptop_local" and prev_model and (prev_model != new_model or target_brain != prev_brain):
            if self.brain_shelf.unload_model(prev_model, prev_cfg):
                unloaded_model = prev_model

        self.brain_shelf.reload_config(cfg)
        self._send_json(200, {
            "ok": True,
            "active_brain": self.brain_shelf.active_brain,
            "model": new_model,
            "unloaded": unloaded_model,
        })

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path not in ("/api/voice/config", "/api/brain/config"):
            self._send_json(404, {"error": "Not Found"})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length"})
            return
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "Invalid JSON"})
            return
        if parsed.path == "/api/brain/config":
            self._handle_save_brain_config(payload)
        else:
            self._handle_save_voice_config(payload)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        req_path = parsed.path

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length"})
            return

        raw = self.rfile.read(length) if length > 0 else b"{}"

        if req_path == "/api/stt":
            if not raw:
                self._send_json(400, {"error": "Empty audio payload"})
                return
            try:
                res = self.ear_engine.transcribe_wav_bytes(raw)
                dbg = res.get("debug", {})
                print(
                    f"[STT] bytes={dbg.get('bytes', len(raw))} sr={dbg.get('sample_rate')} "
                    f"dur={dbg.get('duration_s')}s peak={dbg.get('peak')} rms={dbg.get('rms')} "
                    f"vad_fb={dbg.get('vad_fallback')} lat={res.get('latency_s')}s text={res.get('text')!r}",
                    flush=True,
                )
                self._send_json(200, res)
            except Exception as exc:
                print(f"[STT] ERROR bytes={len(raw)} err={type(exc).__name__}: {exc}", flush=True)
                self._send_json(500, {"error": f"STT failed: {type(exc).__name__}"})
            return

        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "Invalid JSON"})
            return

        if req_path == "/api/voice/config":
            self._handle_save_voice_config(payload)
            return

        if req_path == "/api/brain/config":
            self._handle_save_brain_config(payload)
            return

        if req_path == "/api/tts":
            text = payload.get("text", "")
            chunks = chunk_text(text, max_chars=int(payload.get("max_chars", 170)))
            self._send_json(200, {"chunks": chunks})
            return

        if req_path == "/api/tts/chunk":
            text = payload.get("text", "")
            res = self.voice_engine.synthesize_chunk(text)
            self._send_json(200, res)
            return

        if req_path == "/api/memory/reflect":
            msgs = payload.get("messages")
            if not isinstance(msgs, list):
                msgs = self.brain_shelf.history
            res = self.brain_shelf.memory.reflect_session(msgs)
            self._send_json(200, res)
            return

        if req_path == "/api/tools/run":
            tool = payload.get("tool", "")
            target = payload.get("target", "laptop")
            args = payload.get("args", {})
            receipt = self.brain_shelf.tools.execute(tool, target, args)
            self._send_json(200 if receipt.get("ok") else 400, receipt)
            return

        if req_path == "/api/system/shutdown":
            client_ip = self.client_address[0] if self.client_address else ""
            if client_ip not in ("127.0.0.1", "::1"):
                self._send_json(403, {"ok": False, "error": "Forbidden: loopback only"})
                return
            stop_pc = bool(payload.get("shutdown_pc_node", False))
            pc_res = None
            if stop_pc:
                pc_res = self.brain_shelf.tools.pc_shutdown(timeout_s=3.0)
            self._send_json(200, {
                "ok": True,
                "shutting_down": True,
                "pc_node": pc_res,
            })

            def _shutdown_hub() -> None:
                time.sleep(0.25)
                self.server.shutdown()

            threading.Thread(target=_shutdown_hub, daemon=True).start()
            return

        if req_path == "/api/personality/quiz":
            answers = payload.get("answers")
            if not isinstance(answers, list):
                self._send_json(400, {"error": "Field 'answers' must be a list of 50 integers (0..3)"})
                return
            try:
                profile = score_quiz(answers, theme_id=payload.get("theme"))
                save_profile(profile)
                self.brain_shelf.reload_persona()
                self._send_json(200, {"profile": profile})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if req_path == "/api/personality/traits":
            traits = payload.get("traits", {})
            if not isinstance(traits, dict):
                self._send_json(400, {"error": "Field 'traits' must be an object"})
                return
            try:
                profile = update_traits(traits, theme_id=payload.get("theme"))
                self.brain_shelf.reload_persona()
                self._send_json(200, {"profile": profile})
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
            return

        if req_path == "/api/personality/reset":
            reset_profile()
            self.brain_shelf.reload_persona()
            self._send_json(200, {"reset": True})
            return

        if req_path != "/chat":
            self._send_json(404, {"error": "Not Found"})
            return

        message = payload.get("message")
        if not isinstance(message, str) or not message.strip():
            self._send_json(400, {"error": "Field 'message' must be a non-empty string"})
            return

        brain_name = payload.get("brain")
        try:
            result = self.brain_shelf.chat(message.strip(), brain_name=brain_name)
            self._send_json(200, result)
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except Exception as exc:
            self._send_json(502, {"error": f"Brain request failed: {type(exc).__name__}"})


def main() -> None:
    shelf = BrainShelf(CONFIG_PATH)
    voice = VoiceEngine(shelf.config)
    voice.start_warmup_loop(interval_s=600)
    ears = EarEngine(model_size="small.en")

    HubHandler.brain_shelf = shelf
    HubHandler.voice_engine = voice
    HubHandler.ear_engine = ears
    host = "127.0.0.1"
    port = int(shelf.config.get("hub_port") or shelf.config.get("server", {}).get("port", 4700))

    httpd = ThreadingHTTPServer((host, port), HubHandler)
    print(f"Project Y Hub Server listening on http://{host}:{port}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
