"""Frameless side-screen launcher for Project Y (v1)."""

import argparse
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from typing import Dict, Optional, Tuple


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_URL = "http://127.0.0.1:4700/"


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", ctypes.c_ulong),
    ]


def get_secondary_monitor_bounds() -> Tuple[int, int, int, int]:
    """Return (x, y, width, height) of the first non-primary monitor, or primary if single."""
    monitors = []
    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.POINTER(RECT), ctypes.c_double
    )

    def _cb(_hmon, _hdc, _lprc, _data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        ctypes.windll.user32.GetMonitorInfoW(_hmon, ctypes.byref(info))
        r = info.rcWork
        monitors.append({
            "primary": bool(info.dwFlags & 1),
            "x": r.left,
            "y": r.top,
            "w": r.right - r.left,
            "h": r.bottom - r.top,
        })
        return 1

    ctypes.windll.user32.EnumDisplayMonitors(0, 0, MONITORENUMPROC(_cb), 0)
    for m in monitors:
        if not m["primary"]:
            return m["x"], m["y"], m["w"], m["h"]
    if monitors:
        m = monitors[0]
        return m["x"], m["y"], m["w"], m["h"]
    return 0, 0, 1280, 800


def ensure_server(url: str) -> Optional[subprocess.Popen]:
    """Return None if server is already up, otherwise start server.py."""
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/health", timeout=1.5) as resp:
            if resp.status == 200:
                return None
    except Exception:
        pass

    proc = subprocess.Popen([sys.executable, os.path.join(ROOT_DIR, "server.py")], cwd=ROOT_DIR)
    for _ in range(20):
        try:
            with urllib.request.urlopen(url.rstrip("/") + "/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return proc
        except Exception:
            time.sleep(0.25)
    return proc


def find_browser() -> Optional[str]:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description="Launch Project Y on secondary monitor.")
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--print-bounds", action="store_true", help="Print target monitor bounds and exit.")
    args = parser.parse_args()

    x, y, w, h = get_secondary_monitor_bounds()
    if args.print_bounds:
        print(json.dumps({"x": x, "y": y, "width": w, "height": h}))
        return

    ensure_server(args.url)

    try:
        import webview  # type: ignore
        webview.create_window("Project Y", args.url, x=x, y=y, width=w, height=h, frameless=True)
        webview.start()
        return
    except ImportError:
        pass

    browser = find_browser()
    if not browser:
        raise RuntimeError("Neither pywebview nor Chrome/Edge found.")

    profile_dir = os.path.join(tempfile.gettempdir(), "project-y-app-profile")
    os.makedirs(profile_dir, exist_ok=True)
    cmd = [
        browser,
        f"--app={args.url}",
        f"--window-position={x},{y}",
        f"--window-size={w},{h}",
        f"--user-data-dir={profile_dir}",
        "--new-window",
    ]
    subprocess.Popen(cmd)
    print(f"Launched {os.path.basename(browser)} --app on secondary monitor ({x},{y} {w}x{h})")


if __name__ == "__main__":
    main()
