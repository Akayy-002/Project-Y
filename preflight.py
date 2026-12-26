"""Stage 7: Project Y (v1) Live Preflight Harness & Sign-Off (zero mocks)."""

import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Tuple


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
VIEWER_DIR = os.path.join(ROOT_DIR, "viewer")
VENDOR_DIR = os.path.join(VIEWER_DIR, "vendor")
CONFIG_PATH = os.path.join(ROOT_DIR, "config.json")
VOICE_CACHE_DIR = os.path.join(ROOT_DIR, "voice_cache")
CAPTURES_DIR = os.path.join(ROOT_DIR, "memory", "captures")
BASE = "http://127.0.0.1:4700"

SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxoxb-[A-Za-z0-9-]{20,}\b"),
    re.compile(r"Bearer\s+[A-Za-z0-9._-]{24,}"),
]

CDN_RE = re.compile(
    r"(?:cdn\.jsdelivr\.net|unpkg\.com|cdnjs\.cloudflare\.com|fonts\.googleapis\.com|fonts\.gstatic\.com|ajax\.googleapis\.com|code\.jquery\.com)",
    re.IGNORECASE,
)
URL_RE = re.compile(r"https?://[^\s'\"`<>)]+", re.IGNORECASE)


def http_req(
    path: str,
    data: Optional[Any] = None,
    raw_bytes: Optional[bytes] = None,
    timeout: float = 120.0,
) -> Tuple[int, bytes]:
    url = BASE + path
    headers: Dict[str, str] = {}
    body: Optional[bytes] = None
    if raw_bytes is not None:
        body = raw_bytes
        method = "POST"
    elif data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
        method = "POST"
    else:
        method = "GET"

    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()


def http_json(path: str, data: Optional[Any] = None, timeout: float = 120.0) -> Tuple[int, Dict[str, Any]]:
    st, raw = http_req(path, data=data, timeout=timeout)
    try:
        return st, json.loads(raw.decode("utf-8"))
    except Exception:
        return st, {}


def collect_secrets(cfg: Dict[str, Any]) -> List[str]:
    secrets: List[str] = []
    pc_tok = str(cfg.get("pc_node", {}).get("token", "")).strip()
    if pc_tok and pc_tok != "CHANGE-ME" and len(pc_tok) >= 6:
        secrets.append(pc_tok)
    for bcfg in (cfg.get("brains") or {}).values():
        key = str((bcfg or {}).get("api_key", "")).strip()
        if key and key.lower() != "ollama" and len(key) >= 8:
            secrets.append(key)
    return secrets


def ensure_server() -> Optional[subprocess.Popen]:
    try:
        st, _ = http_json("/api/voice/config", timeout=2.0)
        if st == 200:
            return None
    except Exception:
        pass

    proc = subprocess.Popen(
        [sys.executable, os.path.join(ROOT_DIR, "server.py")],
        cwd=ROOT_DIR,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        try:
            st, _ = http_json("/api/voice/config", timeout=2.0)
            if st == 200:
                return proc
        except Exception:
            time.sleep(0.2)
    raise RuntimeError("Failed to start server.py on 127.0.0.1:4700")


def cleanup_capture_marker(marker: str) -> None:
    date_str = datetime.datetime.now().strftime("%Y-%m-%d")
    fpath = os.path.join(CAPTURES_DIR, f"{date_str}.md")
    if not os.path.isfile(fpath):
        return
    with open(fpath, "r", encoding="utf-8") as f:
        lines = f.readlines()
    kept = [ln for ln in lines if marker not in ln]
    has_entries = any(ln.lstrip().startswith("- ") for ln in kept)
    if has_entries:
        with open(fpath, "w", encoding="utf-8") as f:
            f.writelines(kept)
    else:
        try:
            os.remove(fpath)
        except OSError:
            pass


def main() -> int:
    counts = {"PASS": 0, "FAIL": 0, "WARN": 0}
    hear_s = 0.0
    think_s = 0.0
    speak_s = 0.0

    def report(level: str, name: str, detail: str) -> None:
        counts[level] += 1
        print(f"[{level}] {name}: {detail}", flush=True)

    with open(CONFIG_PATH, "r", encoding="utf-8-sig") as f:
        cfg = json.load(f)

    srv = ensure_server()
    created_wav_path: Optional[str] = None
    marker = f"PF-{uuid.uuid4().hex[:8]}"

    try:
        print("=== Project Y (v1) Stage 7 Preflight Harness ===", flush=True)

        # 1. Server health
        st, health = http_json("/health", timeout=10.0)
        if st == 200 and "active_brain" in health:
            report("PASS", "server_health", f"active_brain={health.get('active_brain')} reachable={health.get('reachable')}")
        else:
            report("FAIL", "server_health", f"HTTP {st} body={health}")

        # 2. Privacy 403s
        protected = [
            "/config.json",
            "/personality_profile.json",
            "/memory/user_profile.md",
            "/logs/tool_audit.log",
            "/tools.py",
            "/y_node.py",
            "/.git/HEAD",
        ]
        bad_priv = {}
        for p in protected:
            pst, _ = http_req(p, timeout=5.0)
            if pst != 403:
                bad_priv[p] = pst
        if not bad_priv:
            report("PASS", "privacy_403s", f"all {len(protected)} sensitive paths returned 403")
        else:
            report("FAIL", "privacy_403s", f"unexpected statuses: {bad_priv}")

        # 3. No CDN references check under viewer/
        versions_ok = os.path.isfile(os.path.join(VENDOR_DIR, "VERSIONS.txt"))
        vendor_files = [
            fn for fn in os.listdir(VENDOR_DIR) if fn.endswith(".js")
        ] if os.path.isdir(VENDOR_DIR) else []
        cdn_hits: List[str] = []
        for root, _dirs, files in os.walk(VIEWER_DIR):
            is_vendor = os.path.abspath(root).startswith(os.path.abspath(VENDOR_DIR))
            for fn in files:
                if fn == "VERSIONS.txt":
                    continue
                if not fn.endswith((".html", ".css", ".js", ".json", ".svg")):
                    continue
                fp = os.path.join(root, fn)
                rel = os.path.relpath(fp, ROOT_DIR)
                with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                if CDN_RE.search(txt):
                    cdn_hits.append(f"{rel} (CDN host)")
                if not is_vendor:
                    for m in URL_RE.finditer(txt):
                        u = m.group(0)
                        if "w3.org/2000/svg" in u or u.startswith(("http://127.0.0.1", "http://localhost")):
                            continue
                        cdn_hits.append(f"{rel} ({u[:50]})")
        if not cdn_hits and versions_ok and vendor_files:
            report("PASS", "no_cdn_and_vendor", f"0 external/CDN refs; {len(vendor_files)} vendored JS libs + VERSIONS.txt")
        else:
            report("FAIL", "no_cdn_and_vendor", f"hits={cdn_hits} versions_txt={versions_ok} vendor_js={vendor_files}")

        # 4. Secret/token grep under viewer/
        config_secrets = collect_secrets(cfg)
        secret_hits: List[str] = []
        for root, _dirs, files in os.walk(VIEWER_DIR):
            for fn in files:
                if not fn.endswith((".html", ".css", ".js", ".json", ".svg", ".txt")):
                    continue
                fp = os.path.join(root, fn)
                rel = os.path.relpath(fp, ROOT_DIR)
                with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read()
                for sec in config_secrets:
                    if sec in txt:
                        secret_hits.append(f"{rel} (config secret match)")
                for pat in SECRET_PATTERNS:
                    if pat.search(txt):
                        secret_hits.append(f"{rel} (pattern {pat.pattern[:16]}...)")
        if not secret_hits:
            report("PASS", "secret_grep_viewer", "0 secret/token matches under viewer/")
        else:
            report("FAIL", "secret_grep_viewer", f"matches: {secret_hits}")

        # 5. Ollama model availability
        active_name = cfg.get("boot_brain") or cfg.get("active_brain") or "laptop_local"
        bcfg = (cfg.get("brains") or {}).get(active_name, {})
        base_url = str(bcfg.get("base_url", "")).rstrip("/")
        model_name = str(bcfg.get("model", ""))
        try:
            with urllib.request.urlopen(base_url + "/models", timeout=5.0) as r:
                models_data = json.loads(r.read().decode("utf-8"))
            ids = [m.get("id") for m in models_data.get("data", [])]
            if model_name in ids:
                report("PASS", "ollama_model", f"model={model_name} available on {active_name}")
            else:
                report("FAIL", "ollama_model", f"model={model_name} missing; found={ids}")
        except Exception as exc:
            report("FAIL", "ollama_model", f"unreachable: {type(exc).__name__}")

        # 6. Live POST /chat (think latency)
        t0 = time.perf_counter()
        st, chat_res = http_json("/chat", {"message": "Reply in one short sentence: confirm systems are ready."}, timeout=240.0)
        think_s = float(chat_res.get("latency_s") or (time.perf_counter() - t0))
        reply = (chat_res.get("reply") or "").strip()
        if st == 200 and reply:
            report("PASS", "post_chat", f"latency={think_s:.3f}s reply={reply[:80]!r}")
        else:
            report("FAIL", "post_chat", f"HTTP {st} res={chat_res}")

        # 7. Live TTS WAV generation (speak latency — force fresh synthesis)
        phrase = "Preflight check ready. Everything sounds crisp and clear."
        cache_key = hashlib.sha256(phrase.encode("utf-8")).hexdigest()[:24]
        expected_wav = os.path.join(VOICE_CACHE_DIR, f"{cache_key}.wav")
        if os.path.isfile(expected_wav):
            os.remove(expected_wav)
        t0 = time.perf_counter()
        st, tts_res = http_json("/api/tts/chunk", {"text": phrase}, timeout=30.0)
        speak_s = round(time.perf_counter() - t0, 3)
        wav_bytes = b""
        if st == 200 and tts_res.get("url"):
            wst, wav_bytes = http_req(tts_res["url"], timeout=15.0)
            if wst == 200 and wav_bytes[:4] == b"RIFF" and len(wav_bytes) > 44:
                created_wav_path = expected_wav
                report("PASS", "tts_wav", f"engine={tts_res.get('engine')} bytes={len(wav_bytes)} latency={speak_s:.3f}s")
            else:
                report("FAIL", "tts_wav", f"bad wav HTTP {wst} bytes={len(wav_bytes)}")
        else:
            report("FAIL", "tts_wav", f"HTTP {st} res={tts_res}")

        # 8. Live TTS -> faster-whisper loopback (hear latency)
        if wav_bytes:
            st, stt_raw = http_req("/api/stt", raw_bytes=wav_bytes, timeout=120.0)
            try:
                stt_res = json.loads(stt_raw.decode("utf-8"))
            except Exception:
                stt_res = {}
            hear_s = float(stt_res.get("latency_s") or 0.0)
            transcript = (stt_res.get("text") or "").lower()
            if st == 200 and any(k in transcript for k in ("preflight", "ready", "crisp", "clear")):
                report("PASS", "tts_whisper_loopback", f"device={stt_res.get('device')} latency={hear_s:.3f}s text={stt_res.get('text')!r}")
            else:
                report("FAIL", "tts_whisper_loopback", f"HTTP {st} res={stt_res}")
        else:
            report("FAIL", "tts_whisper_loopback", "skipped: no WAV bytes from TTS check")

        # 9. Live memory capture & recall (with cleanup)
        st_cap, cap_res = http_json("/chat", {"message": f"Remember that preflight marker is {marker}."})
        cap_ok = st_cap == 200 and bool(cap_res.get("captured", {}).get("captured"))
        # Verify capture hit disk AND live recall via POST /chat (no restart)
        date_str = datetime.datetime.now().strftime("%Y-%m-%d")
        cap_file = os.path.join(CAPTURES_DIR, f"{date_str}.md")
        on_disk = os.path.isfile(cap_file) and marker in open(cap_file, "r", encoding="utf-8").read()
        st_rec, rec_res = http_json("/chat", {"message": "What is my preflight marker? Reply with the exact code only."}, timeout=240.0)
        recalled = st_rec == 200 and marker.lower() in (rec_res.get("reply") or "").lower()
        if cap_ok and on_disk and recalled:
            report("PASS", "memory_capture_recall", f"marker captured, indexed, and recalled without restart ({rec_res.get('latency_s')}s)")
        else:
            report("FAIL", "memory_capture_recall", f"cap_ok={cap_ok} on_disk={on_disk} recalled={recalled} reply={rec_res.get('reply')!r}")

        # 10. PC node heartbeat status (WARN if offline, never fake PASS)
        st_th, th = http_json("/api/tools/health", timeout=6.0)
        pc = th.get("pc_node", {})
        if st_th == 200 and pc.get("online"):
            report("PASS", "pc_node_heartbeat", f"online host={pc.get('host')}:{pc.get('port')} latency={pc.get('latency_s')}s")
        else:
            report("WARN", "pc_node_heartbeat", f"offline host={pc.get('host')}:{pc.get('port')} status={pc.get('status', 'pc_offline')} (y_node.py not reachable)")

        if str(cfg.get("pc_node", {}).get("token", "")) in ("", "CHANGE-ME"):
            report("WARN", "pc_node_token", "pc_node.token is still placeholder 'CHANGE-ME' — replace before LAN deployment")

        # 11. Wi-Fi-off / local-only core drill
        local_routes = [
            "/health",
            "/",
            "/styles/app.css",
            "/app.js",
            "/vendor/pixi.min.js",
            "/vendor/pixi-live2d-display-cubism4.min.js",
            "/vendor/VERSIONS.txt",
            "/api/avatars",
            "/api/personality",
            "/api/voice/config",
            "/api/memory/summary",
            "/api/tools/health",
        ]
        failed_routes = {}
        for lr in local_routes:
            lst, _ = http_req(lr, timeout=10.0)
            if lst != 200:
                failed_routes[lr] = lst
        if not failed_routes and not cdn_hits:
            report("PASS", "wifi_off_local_core", f"all {len(local_routes)} local 127.0.0.1 routes returned 200 with zero CDN deps (web_search is online-optional)")
        else:
            report("FAIL", "wifi_off_local_core", f"failed_routes={failed_routes} cdn_hits={cdn_hits}")

    finally:
        cleanup_capture_marker(marker)
        if created_wav_path and os.path.isfile(created_wav_path):
            try:
                os.remove(created_wav_path)
            except OSError:
                pass
        if srv is not None:
            srv.terminate()
            srv.wait()

    total_s = round(hear_s + think_s + speak_s, 3)
    print(f"LATENCY BUDGET: hear {hear_s:.3f}s + think {think_s:.3f}s + speak {speak_s:.3f}s = {total_s:.3f}s", flush=True)
    print(f"SUMMARY: {counts['PASS']} pass, {counts['FAIL']} fail, {counts['WARN']} warn", flush=True)
    return 1 if counts["FAIL"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
