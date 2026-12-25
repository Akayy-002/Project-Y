"""Stage 6: Silent desktop PC worker node (y_node.py) with shared-secret auth and heartbeat."""

import argparse
import datetime
import hmac
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict

from tools import LocalToolExecutor


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG_PATH = os.path.join(ROOT_DIR, "config.json")


class YNodeHandler(BaseHTTPRequestHandler):
    """Auth-gated HTTP handler for remote allowlisted tool execution on the Worker PC."""

    executor: LocalToolExecutor = None  # type: ignore[assignment]
    expected_token: str = ""
    started_at: float = time.time()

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

    def _is_authorized(self) -> bool:
        if not self.expected_token:
            return False
        provided = self.headers.get("X-Y-Node-Token", "")
        if not provided:
            auth = self.headers.get("Authorization", "")
            if auth.lower().startswith("bearer "):
                provided = auth[7:].strip()
        if not provided:
            return False
        return hmac.compare_digest(provided.encode("utf-8"), self.expected_token.encode("utf-8"))

    def do_GET(self) -> None:
        if self.path == "/health":
            self._send_json(200, {
                "ok": True,
                "role": "pc_node",
                "uptime_s": round(time.time() - self.started_at, 1),
                "auth_required": True,
            })
            return
        self._send_json(404, {"error": "Not Found"})

    def do_POST(self) -> None:
        if not self._is_authorized():
            self._send_json(401, {"ok": False, "error": "Unauthorized"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"ok": False, "error": "Invalid Content-Length"})
            return

        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(400, {"ok": False, "error": "Invalid JSON"})
            return

        if self.path == "/heartbeat":
            self._send_json(200, {
                "ok": True,
                "role": "pc_node",
                "hostname": socket.gethostname(),
                "uptime_s": round(time.time() - self.started_at, 1),
                "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
            })
            return

        if self.path == "/tool":
            tool = payload.get("tool", "")
            args = payload.get("args", {})
            receipt = self.executor.execute(tool, args)
            self._send_json(200 if receipt.get("ok") else 400, receipt)
            return

        if self.path == "/shutdown":
            self._send_json(200, {"ok": True, "role": "pc_node", "shutting_down": True})
            def _stop() -> None:
                time.sleep(0.2)
                self.server.shutdown()
            threading.Thread(target=_stop, daemon=True).start()
            return

        self._send_json(404, {"error": "Not Found"})


def main() -> None:
    parser = argparse.ArgumentParser(description="Project Y Worker PC Node (y_node.py)")
    parser.add_argument("--config", default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--token-env", default=None, help="Read shared-secret token from an env var")
    args = parser.parse_args()

    cfg: Dict[str, Any] = {}
    if os.path.isfile(args.config):
        with open(args.config, "r", encoding="utf-8") as f:
            cfg = json.load(f)

    pc_cfg = cfg.get("pc_node", {})
    host = args.host or str(pc_cfg.get("bind_host") or "0.0.0.0")
    port = args.port or int(pc_cfg.get("port", 4710))
    token = os.environ.get(args.token_env, "") if args.token_env else str(pc_cfg.get("token", ""))

    if not token or token == "CHANGE-ME":
        print("WARNING: pc_node.token is unset or placeholder; set a real shared secret in config.json.", flush=True)

    YNodeHandler.executor = LocalToolExecutor(device_label="pc", config=cfg)
    YNodeHandler.expected_token = token
    YNodeHandler.started_at = time.time()

    httpd = ThreadingHTTPServer((host, port), YNodeHandler)
    print(f"Project Y Worker Node listening on http://{host}:{port} (auth enabled)", flush=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
