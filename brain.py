"""Brain Shelf client for Project Y (v1) using Python stdlib urllib."""

import datetime
import json
import os
import time
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from memory import MemoryEngine
from personality import PROFILE_PATH, load_profile
from tools import ToolBelt


DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


class BrainShelf:
    """Manages LLM backends (laptop_local, pc_offload, cloud) and short chat history."""

    def __init__(self, config_path: str = DEFAULT_CONFIG_PATH) -> None:
        self.config_path = config_path
        self.config = self._load_config()
        self.active_brain: str = ""
        self.history_max_turns: int = 6
        self.history: List[Dict[str, str]] = []
        self.system_prompt: str = ""
        self.memory = MemoryEngine()
        self.tools = ToolBelt(self.config)
        self.reload_config(self.config)
        self.reload_persona()

    def reload_config(self, cfg: Dict[str, Any]) -> None:
        """Apply updated config.json settings live without restarting server.py."""
        self.config = cfg
        self.active_brain = (
            self.config.get("boot_brain")
            or self.config.get("active_brain")
            or "laptop_local"
        )
        self.history_max_turns = int(self.config.get("history_max_turns", 6))

    def unload_model(self, model_name: str, cfg: Dict[str, Any], timeout_s: float = 4.0) -> bool:
        """Send keep_alive=0 to Ollama to free VRAM for the previous model immediately."""
        if not model_name or not self._is_ollama_backend(cfg):
            return False
        url = self._ollama_root(cfg["base_url"]) + "/api/generate"
        payload = json.dumps({
            "model": model_name,
            "prompt": "",
            "stream": False,
            "keep_alive": 0,
        }).encode("utf-8")
        req = urllib.request.Request(url, data=payload, method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                return 200 <= resp.status < 300
        except Exception:
            return False

    def list_models(self, brain_name: Optional[str] = None, timeout_s: float = 4.0) -> Dict[str, Any]:
        """Query the active brain's Ollama /api/tags (or /v1/models fallback) for installed models."""
        brains = list((self.config.get("brains") or {}).keys())
        try:
            name, cfg = self._get_brain_cfg(brain_name)
        except ValueError as exc:
            return {
                "ok": False,
                "active_brain": brain_name or self.active_brain,
                "current_model": "",
                "brains": brains,
                "models": [],
                "error": str(exc),
            }

        current_model = str(cfg.get("model", ""))
        if self._is_ollama_backend(cfg):
            url = self._ollama_root(cfg["base_url"]) + "/api/tags"
            req = urllib.request.Request(url, method="GET")
            try:
                with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                models = [
                    str(m.get("name"))
                    for m in (data.get("models") or [])
                    if isinstance(m, dict) and m.get("name")
                ]
                return {
                    "ok": True,
                    "active_brain": name,
                    "current_model": current_model,
                    "brains": brains,
                    "models": models,
                }
            except Exception as exc:
                return {
                    "ok": False,
                    "active_brain": name,
                    "current_model": current_model,
                    "brains": brains,
                    "models": [current_model] if current_model else [],
                    "error": f"Ollama unreachable ({type(exc).__name__})",
                }

        # Non-Ollama OpenAI-compatible fallback
        url = cfg["base_url"].rstrip("/") + "/models"
        req = urllib.request.Request(url, method="GET")
        api_key = cfg.get("api_key")
        if api_key:
            req.add_header("Authorization", f"Bearer {api_key}")
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            models = [str(m.get("id")) for m in (data.get("data") or []) if isinstance(m, dict) and m.get("id")]
            return {
                "ok": True,
                "active_brain": name,
                "current_model": current_model,
                "brains": brains,
                "models": models,
            }
        except Exception as exc:
            return {
                "ok": False,
                "active_brain": name,
                "current_model": current_model,
                "brains": brains,
                "models": [current_model] if current_model else [],
                "error": f"Backend unreachable ({type(exc).__name__})",
            }

    def reload_persona(self) -> None:
        """Load compiled system prompt from personality_profile.json if present."""
        profile = load_profile(PROFILE_PATH)
        self.system_prompt = (profile or {}).get("system_prompt", "").strip()

    def _load_config(self) -> Dict[str, Any]:
        with open(self.config_path, "r", encoding="utf-8-sig") as f:
            return json.load(f)

    def _get_brain_cfg(self, brain_name: Optional[str] = None) -> Tuple[str, Dict[str, Any]]:
        name = brain_name or self.active_brain
        brains = self.config.get("brains", {})
        if name not in brains:
            raise ValueError(f"Unknown brain '{name}'. Available: {list(brains.keys())}")
        cfg = brains[name]
        if not cfg.get("base_url") or not cfg.get("model"):
            raise ValueError(f"Brain '{name}' is not configured (missing base_url or model).")
        return name, cfg

    def health(self, brain_name: Optional[str] = None) -> Dict[str, Any]:
        """Check active brain reachability without exposing secrets."""
        try:
            name, cfg = self._get_brain_cfg(brain_name)
        except ValueError as exc:
            return {
                "active_brain": brain_name or self.active_brain,
                "reachable": False,
                "error": str(exc),
            }

        url = cfg["base_url"].rstrip("/") + "/models"
        req = urllib.request.Request(url, method="GET")
        api_key = cfg.get("api_key")
        if api_key:
            req.add_header("Authorization", f"Bearer {api_key}")

        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                reachable = 200 <= resp.status < 300
            return {
                "active_brain": name,
                "model": cfg["model"],
                "reachable": reachable,
                "latency_s": round(time.perf_counter() - t0, 3),
            }
        except Exception as exc:
            return {
                "active_brain": name,
                "model": cfg["model"],
                "reachable": False,
                "error": type(exc).__name__,
            }

    @staticmethod
    def _is_ollama_backend(cfg: Dict[str, Any]) -> bool:
        base_url = str(cfg.get("base_url", "")).rstrip("/")
        api_key = str(cfg.get("api_key", "")).lower()
        return api_key == "ollama" or ":11434" in base_url or base_url.endswith("/api")

    @staticmethod
    def _ollama_root(base_url: str) -> str:
        root = base_url.rstrip("/")
        for suffix in ("/v1", "/api"):
            if root.endswith(suffix):
                return root[: -len(suffix)]
        return root

    def _post_ollama_chat(
        self, cfg: Dict[str, Any], messages: List[Dict[str, str]], max_tokens: int
    ) -> str:
        url = self._ollama_root(cfg["base_url"]) + "/api/chat"
        payload: Dict[str, Any] = {
            "model": cfg["model"],
            "messages": messages,
            "stream": False,
            "think": False,
            "keep_alive": cfg.get("keep_alive", "30m"),
            "options": {"num_predict": max_tokens},
        }
        extra_body = cfg.get("extra_body")
        if isinstance(extra_body, dict):
            for k, v in extra_body.items():
                if k not in ("reasoning_effort", "think"):
                    payload[k] = v
        payload["think"] = False
        payload.setdefault("keep_alive", "30m")

        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=240.0) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return str((body.get("message") or {}).get("content") or "").strip()

    def _post_ollama_generate(
        self, cfg: Dict[str, Any], prompt: str, max_tokens: int
    ) -> str:
        url = self._ollama_root(cfg["base_url"]) + "/api/generate"
        payload: Dict[str, Any] = {
            "model": cfg["model"],
            "prompt": prompt,
            "stream": False,
            "think": False,
            "keep_alive": cfg.get("keep_alive", "30m"),
            "options": {"num_predict": max_tokens},
        }
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=240.0) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        return str(body.get("response") or "").strip()

    def _post_chat_completions(
        self, cfg: Dict[str, Any], messages: List[Dict[str, str]], max_tokens: int
    ) -> str:
        if self._is_ollama_backend(cfg):
            return self._post_ollama_chat(cfg, messages, max_tokens)

        url = cfg["base_url"].rstrip("/") + "/chat/completions"
        payload: Dict[str, Any] = {
            "model": cfg["model"],
            "messages": messages,
            "max_tokens": max_tokens,
        }
        extra_body = cfg.get("extra_body")
        if isinstance(extra_body, dict):
            payload.update(extra_body)

        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        api_key = cfg.get("api_key")
        if api_key:
            req.add_header("Authorization", f"Bearer {api_key}")

        with urllib.request.urlopen(req, timeout=240.0) as resp:
            body = json.loads(resp.read().decode("utf-8"))

        choices = body.get("choices") or []
        if not choices:
            return ""
        content = choices[0].get("message", {}).get("content")
        return (content or "").strip()

    def chat(self, message: str, brain_name: Optional[str] = None) -> Dict[str, Any]:
        """Send a user message, handle instant memory capture, retry once if empty."""
        capture = self.memory.try_capture(message)
        if capture:
            reply = f"[EXPR:happy] Got it—saved to your memory: {capture['note']}"
            self.history.append({"role": "user", "content": message})
            self.history.append({"role": "assistant", "content": reply})
            max_msgs = self.history_max_turns * 2
            if len(self.history) > max_msgs:
                self.history = self.history[-max_msgs:]
            return {
                "reply": reply,
                "brain": brain_name or self.active_brain,
                "model": "memory",
                "latency_s": 0.0,
                "retried": False,
                "captured": capture,
            }

        name, cfg = self._get_brain_cfg(brain_name)
        messages: List[Dict[str, str]] = []
        honesty_rule = (
            "HONESTY RULE: NEVER claim a device action succeeded unless a tool call actually ran "
            "and returned ok=True. If a tool isn't available or lacks admin privileges, say so plainly in one sentence."
        )
        sys_block = f"{self.system_prompt}\n{honesty_rule}".strip() if self.system_prompt else honesty_rule
        messages.append({"role": "system", "content": sys_block})
        messages.extend(self.history)

        mem_ctx = self.memory.retrieve_context(message)
        if mem_ctx:
            today = datetime.date.today().isoformat()
            user_content = f"[Date: {today}]\n[Memory]\n{mem_ctx}\n\n[User]\n{message}"
        else:
            user_content = message
        messages.append({"role": "user", "content": user_content})
        base_max_tokens = int(cfg.get("max_tokens", 512))

        t0 = time.perf_counter()
        retried = False
        reply = self._post_chat_completions(cfg, messages, base_max_tokens)
        if not reply:
            retried = True
            retry_budget = max(base_max_tokens * 2, 1024)
            reply = self._post_chat_completions(cfg, messages, retry_budget)

        latency_s = round(time.perf_counter() - t0, 3)

        clean_reply, tool_calls = self.tools.parse_tool_tags(reply)
        receipts: List[Dict[str, Any]] = []
        if tool_calls:
            for call in tool_calls:
                receipts.append(self.tools.execute(call["tool"], call["target"], call["args"]))
            summary = self.tools.format_receipt_summary(receipts)
            reply = f"{clean_reply} {summary}".strip() if clean_reply else summary
        else:
            reply = clean_reply

        self.history.append({"role": "user", "content": message})
        self.history.append({"role": "assistant", "content": reply})
        max_msgs = self.history_max_turns * 2
        if len(self.history) > max_msgs:
            self.history = self.history[-max_msgs:]

        out: Dict[str, Any] = {
            "reply": reply,
            "brain": name,
            "model": cfg["model"],
            "latency_s": latency_s,
            "retried": retried,
        }
        if receipts:
            out["tool_receipts"] = receipts
        return out
