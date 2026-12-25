"""Hub HTTP server for Project Y (v1), bound strictly to 127.0.0.1."""

import json
import mimetypes
import os
import posixpath
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List
from urllib.parse import unquote, urlparse

from brain import BrainShelf
from personality import (
    THEMES,
    get_quiz_questions,
    load_profile,
    reset_profile,
    save_profile,
    score_quiz,
    update_traits,
)


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
VIEWER_DIR = os.path.join(ROOT_DIR, "viewer")
AVATARS_DIR = os.path.join(VIEWER_DIR, "avatars")
CONFIG_PATH = os.path.join(ROOT_DIR, "config.json")


def _is_blocked_path(url_path: str) -> bool:
    """Block config.json, .git/, dotfiles, and path traversal."""
    decoded = unquote(url_path)
    normalized = posixpath.normpath(decoded)
    parts = [p for p in normalized.split("/") if p]
    for part in parts:
        if (
            part == ".."
            or part.startswith(".")
            or part.lower() in ("config.json", "personality_profile.json")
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

    def log_message(self, format: str, *args: Any) -> None:
        return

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

        if req_path == "/health":
            self._send_json(200, self.brain_shelf.health())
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

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        req_path = parsed.path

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
    HubHandler.brain_shelf = shelf
    host = "127.0.0.1"
    port = int(shelf.config.get("hub_port") or shelf.config.get("server", {}).get("port", 4700))

    httpd = ThreadingHTTPServer((host, port), HubHandler)
    print(f"Project Y Hub Server listening on http://{host}:{port}", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
