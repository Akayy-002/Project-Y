"""Stage 6: Unified 2-Device Tool Belt (laptop | pc | both) with strict allowlists and Receipts-Only rule."""

import ctypes
import datetime
import glob
import html.parser
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Tuple


ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(ROOT_DIR, "logs")
AUDIT_LOG_PATH = os.path.join(LOG_DIR, "tool_audit.log")

VALID_TOOLS = (
    "web_search",
    "apps",
    "media",
    "stats",
    "files",
    "get_system_time",
    "sync_system_time",
    "open_app",
    "list_apps",
    "set_volume",
    "toggle_mute",
    "lock_screen",
    "get_clipboard",
    "set_clipboard",
    "take_screenshot",
    "list_running_apps",
)
VALID_TARGETS = ("laptop", "pc", "both")

# Strict app allowlist (no raw shell execution)
DEFAULT_APP_ALLOWLIST: Dict[str, Dict[str, Any]] = {
    "notepad": {"exe": "notepad.exe", "proc": "notepad.exe"},
    "calculator": {"exe": "calc.exe", "proc": "CalculatorApp.exe"},
    "calc": {"exe": "calc.exe", "proc": "CalculatorApp.exe"},
    "explorer": {"exe": "explorer.exe", "proc": "explorer.exe"},
    "edge": {
        "exe": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        "candidates": [
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        ],
        "proc": "msedge.exe",
    },
    "chrome": {
        "exe": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "candidates": [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        ],
        "proc": "chrome.exe",
    },
    "terminal": {"exe": "wt.exe", "proc": "WindowsTerminal.exe"},
    "taskmgr": {"exe": "taskmgr.exe", "proc": "Taskmgr.exe"},
    "obs": {
        "exe": "obs64.exe",
        "candidates": [r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"],
        "proc": "obs64.exe",
    },
    "obs64": {
        "exe": "obs64.exe",
        "candidates": [r"C:\Program Files\obs-studio\bin\64bit\obs64.exe"],
        "proc": "obs64.exe",
    },
    "resolve": {
        "exe": "Resolve.exe",
        "candidates": [r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"],
        "proc": "Resolve.exe",
    },
    "davinci": {
        "exe": "Resolve.exe",
        "candidates": [r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"],
        "proc": "Resolve.exe",
    },
    "code": {
        "exe": "code.cmd",
        "candidates": [
            r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
            r"C:\Program Files\Microsoft VS Code\Code.exe",
        ],
        "proc": "Code.exe",
    },
    "vscode": {
        "exe": "code.cmd",
        "candidates": [
            r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe",
            r"C:\Program Files\Microsoft VS Code\Code.exe",
        ],
        "proc": "Code.exe",
    },
    "discord": {
        "exe": "Discord.exe",
        "candidates": [r"%LOCALAPPDATA%\Discord\app-*\Discord.exe"],
        "proc": "Discord.exe",
    },
    "steam": {
        "exe": "steam.exe",
        "candidates": [
            r"C:\Program Files (x86)\Steam\steam.exe",
            r"C:\Program Files\Steam\steam.exe",
        ],
        "proc": "steam.exe",
    },
    "spotify": {
        "exe": "Spotify.exe",
        "candidates": [
            r"%APPDATA%\Spotify\Spotify.exe",
            r"%LOCALAPPDATA%\Microsoft\WindowsApps\Spotify.exe",
        ],
        "proc": "Spotify.exe",
    },
}

SCREENSHOTS_DIR = os.path.join(ROOT_DIR, "screenshots")

MEDIA_VK: Dict[str, int] = {
    "play_pause": 0xB3,
    "next": 0xB0,
    "prev": 0xB1,
    "volume_up": 0xAF,
    "volume_down": 0xAE,
    "mute": 0xAD,
}

# Bracket tag: [TOOL:name {json}] or [TOOL:name key=val ...]
TOOL_TAG_RE = re.compile(r"\[TOOL:([a-zA-Z0-9_]+)(?:\s+([^\]]+))?\]")
KV_RE = re.compile(r'([a-zA-Z0-9_]+)=(?:"([^"]*)"|\'([^\']*)\'|([^\s]+))')

# Win32 SHFileOperationW flags for Recycle Bin ONLY (zero permanent delete)
FO_DELETE = 0x0003
FOF_SILENT = 0x0004
FOF_NOCONFIRMATION = 0x0010
FOF_ALLOWUNDO = 0x0040
FOF_NOERRORUI = 0x0400


def _receipt(
    ok: bool,
    tool: str,
    target: str,
    action: str,
    data: Optional[Dict[str, Any]] = None,
    error: Optional[str] = None,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "ok": ok,
        "tool": tool,
        "target": target,
        "action": action,
        "receipt_id": f"rcpt-{uuid.uuid4().hex[:10]}",
        "timestamp": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    if status:
        out["status"] = status
    if data is not None:
        out["data"] = data
    if error:
        out["error"] = error
    return out


def _default_allowed_roots() -> List[str]:
    home = os.path.expanduser("~")
    candidates = [
        os.path.join(ROOT_DIR, "sandbox_files"),
        os.path.join(home, "Downloads"),
        os.path.join(home, "Documents"),
        os.path.join(home, "Desktop"),
        os.path.join(home, "Pictures"),
    ]
    return [os.path.realpath(p) for p in candidates]


def _is_path_allowed(path: str, allowed_roots: List[str]) -> Tuple[bool, str]:
    if not path or not isinstance(path, str):
        return False, "Missing or invalid path"
    if "\x00" in path:
        return False, "Invalid character in path"

    resolved = os.path.realpath(os.path.abspath(os.path.expandvars(path)))
    base = os.path.basename(resolved).lower()
    if base in ("config.json", "personality_profile.json") or base.startswith("."):
        return False, f"Blocked sensitive file: {base}"

    parts_lower = [p.lower() for p in resolved.split(os.sep)]
    if ".git" in parts_lower or "windows" in parts_lower[:3] and resolved.lower().startswith(r"c:\windows"):
        return False, "Blocked system or .git path"

    for root in allowed_roots:
        root_real = os.path.realpath(root)
        try:
            if os.path.commonpath([resolved, root_real]) == root_real:
                return True, resolved
        except ValueError:
            continue
    return False, f"Path outside allowlisted folders: {path}"


def _recycle_file_win32(path: str) -> Tuple[bool, int]:
    """Send file/folder to Windows Recycle Bin via SHFileOperationW (FOF_ALLOWUNDO). Zero permanent delete."""
    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", ctypes.c_void_p),
            ("wFunc", ctypes.c_uint),
            ("pFrom", ctypes.c_wchar_p),
            ("pTo", ctypes.c_wchar_p),
            ("fFlags", ctypes.c_ushort),
            ("fAnyOperationsAborted", ctypes.c_int),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", ctypes.c_wchar_p),
        ]

    op = SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = FO_DELETE
    op.pFrom = os.path.abspath(path) + "\x00\x00"
    op.pTo = None
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return (res == 0 and not op.fAnyOperationsAborted), int(res)


class _DDGHtmlParser(html.parser.HTMLParser):
    """Compact extractor for DuckDuckGo HTML fallback results."""

    def __init__(self) -> None:
        super().__init__()
        self.results: List[Dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._curr_title: List[str] = []
        self._curr_url = ""
        self._curr_snippet: List[str] = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        ad = dict(attrs)
        cls = ad.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._in_title = True
            self._curr_title = []
            self._curr_url = ad.get("href") or ""
        elif tag in ("a", "div") and "result__snippet" in cls:
            self._in_snippet = True
            self._curr_snippet = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
        elif tag in ("a", "div") and self._in_snippet:
            self._in_snippet = False
            title = "".join(self._curr_title).strip()
            snippet = "".join(self._curr_snippet).strip()
            if title and len(self.results) < 3:
                self.results.append({"title": title, "snippet": snippet[:180], "url": self._curr_url})

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self._curr_title.append(data)
        elif self._in_snippet:
            self._curr_snippet.append(data)


def _get_cpu_percent() -> Optional[float]:
    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

    def _ft_val(ft: FILETIME) -> int:
        return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

    def _sample() -> Tuple[int, int, int]:
        idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return _ft_val(idle), _ft_val(kernel), _ft_val(user)

    try:
        i1, k1, u1 = _sample()
        time.sleep(0.12)
        i2, k2, u2 = _sample()
        total = (k2 - k1) + (u2 - u1)
        if total <= 0:
            return 0.0
        busy = total - (i2 - i1)
        return round((busy / total) * 100.0, 1)
    except Exception:
        return None


def _get_ram_stats() -> Dict[str, Any]:
    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    try:
        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        total_gb = round(st.ullTotalPhys / (1024 ** 3), 2)
        used_gb = round((st.ullTotalPhys - st.ullAvailPhys) / (1024 ** 3), 2)
        return {"used_gb": used_gb, "total_gb": total_gb, "percent": int(st.dwMemoryLoad)}
    except Exception:
        return {"error": "unavailable"}


def _get_battery_stats() -> Dict[str, Any]:
    class SYSTEM_POWER_STATUS(ctypes.Structure):
        _fields_ = [
            ("ACLineStatus", ctypes.c_byte),
            ("BatteryFlag", ctypes.c_byte),
            ("BatteryLifePercent", ctypes.c_byte),
            ("SystemStatusFlag", ctypes.c_byte),
            ("BatteryLifeTime", ctypes.c_ulong),
            ("BatteryFullLifeTime", ctypes.c_ulong),
        ]

    try:
        st = SYSTEM_POWER_STATUS()
        ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st))
        if st.BatteryFlag == 128 or st.BatteryLifePercent == 255:
            return {"present": False, "status": "AC / no battery"}
        return {
            "present": True,
            "percent": int(st.BatteryLifePercent),
            "ac_online": st.ACLineStatus == 1,
        }
    except Exception:
        return {"present": False, "status": "unavailable"}


def _get_gpu_stats() -> Dict[str, Any]:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=3.0,
            stderr=subprocess.DEVNULL,
        ).strip()
        if not out:
            return {"available": False}
        line = out.splitlines()[0]
        parts = [p.strip() for p in line.split(",")]
        return {
            "available": True,
            "name": parts[0],
            "util_pct": int(parts[1]),
            "vram_used_mib": int(parts[2]),
            "vram_total_mib": int(parts[3]),
            "temp_c": int(parts[4]),
        }
    except Exception:
        return {"available": False, "note": "nvidia-smi unavailable"}


class LocalToolExecutor:
    """Executes the 5 allowlisted tools strictly on the local machine (laptop or y_node PC)."""

    def __init__(self, device_label: str = "laptop", config: Optional[Dict[str, Any]] = None) -> None:
        self.device_label = device_label
        tools_cfg = (config or {}).get("tools", {})
        self.app_allowlist: Dict[str, Dict[str, Any]] = dict(DEFAULT_APP_ALLOWLIST)
        for name, spec in tools_cfg.get("apps", {}).items():
            if isinstance(spec, dict) and spec.get("exe"):
                self.app_allowlist[name.lower()] = spec

        configured_roots = tools_cfg.get("allowed_roots")
        if isinstance(configured_roots, list) and configured_roots:
            self.allowed_roots = [os.path.realpath(p) for p in configured_roots]
        else:
            self.allowed_roots = _default_allowed_roots()

        self._pending_confirms: Dict[str, Dict[str, Any]] = {}

    def execute(self, tool: str, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        args = args if isinstance(args, dict) else {}
        tool = (tool or "").lower().strip()
        if tool == "web_search":
            return self._web_search(args)
        if tool == "apps":
            return self._apps(args)
        if tool == "media":
            return self._media(args)
        if tool == "stats":
            return self._stats()
        if tool == "files":
            return self._files(args)
        if tool == "get_system_time":
            return self._get_system_time()
        if tool == "sync_system_time":
            return self._sync_system_time()
        if tool == "open_app":
            return self._apps({"action": "launch", "app": args.get("name") or args.get("app", "")})
        if tool == "list_apps":
            return self._list_apps()
        if tool == "set_volume":
            return self._set_volume(args)
        if tool == "toggle_mute":
            return self._media({"action": "mute"})
        if tool == "lock_screen":
            return self._lock_screen()
        if tool == "get_clipboard":
            return self._get_clipboard()
        if tool == "set_clipboard":
            return self._set_clipboard(args)
        if tool == "take_screenshot":
            return self._take_screenshot()
        if tool == "list_running_apps":
            return self._list_running_apps()
        return _receipt(False, tool, self.device_label, "unknown", error=f"Unknown tool '{tool}'")

    @staticmethod
    def _resolve_app_exe(spec: Dict[str, Any]) -> Optional[str]:
        exe = spec.get("exe", "")
        if exe:
            expanded = os.path.expandvars(exe)
            if os.path.isabs(expanded):
                if os.path.isfile(expanded):
                    return expanded
            else:
                found = shutil.which(expanded)
                if found:
                    return found
        for cand in spec.get("candidates") or []:
            exp = os.path.expandvars(cand)
            if "*" in exp:
                matches = sorted(glob.glob(exp), reverse=True)
                for m in matches:
                    if os.path.isfile(m):
                        return m
            elif os.path.isfile(exp):
                return exp
        return None

    def _lock_screen(self) -> Dict[str, Any]:
        """Lock the Windows workstation via Win32 LockWorkStation."""
        try:
            if hasattr(ctypes, "windll"):
                ok = bool(ctypes.windll.user32.LockWorkStation())
                return _receipt(
                    ok,
                    "lock_screen",
                    self.device_label,
                    "lock",
                    data={"locked": ok},
                    error=None if ok else "LockWorkStation returned false",
                )
            return _receipt(False, "lock_screen", self.device_label, "lock", error="Win32 user32 unavailable")
        except Exception as exc:
            return _receipt(False, "lock_screen", self.device_label, "lock", error=f"Lock failed: {type(exc).__name__}")

    def _get_clipboard(self) -> Dict[str, Any]:
        """Read text-only clipboard contents via PowerShell Get-Clipboard."""
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
                capture_output=True,
                text=True,
                timeout=4.0,
                shell=False,
                check=False,
            )
            if res.returncode != 0:
                return _receipt(False, "get_clipboard", self.device_label, "read", error=(res.stderr or "Clipboard read failed").strip())
            text = res.stdout.rstrip("\r\n")
            return _receipt(True, "get_clipboard", self.device_label, "read", data={"text": text, "length": len(text)})
        except Exception as exc:
            return _receipt(False, "get_clipboard", self.device_label, "read", error=f"Clipboard read failed: {type(exc).__name__}")

    def _set_clipboard(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Write text-only content to the clipboard safely via env var (zero shell interpolation)."""
        text = args.get("text")
        if not isinstance(text, str):
            return _receipt(False, "set_clipboard", self.device_label, "write", error="Field 'text' must be a string")
        env = dict(os.environ)
        env["PY_CLIP_TEXT"] = text
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value $env:PY_CLIP_TEXT"],
                env=env,
                capture_output=True,
                text=True,
                timeout=4.0,
                shell=False,
                check=False,
            )
            if res.returncode != 0:
                return _receipt(False, "set_clipboard", self.device_label, "write", error=(res.stderr or "Clipboard write failed").strip())
            return _receipt(True, "set_clipboard", self.device_label, "write", data={"length": len(text), "written": True})
        except Exception as exc:
            return _receipt(False, "set_clipboard", self.device_label, "write", error=f"Clipboard write failed: {type(exc).__name__}")

    def _take_screenshot(self) -> Dict[str, Any]:
        """Capture a timestamped PNG screenshot into screenshots/."""
        os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
        fname = datetime.datetime.now().strftime("leo_%Y%m%d_%H%M%S.png")
        out_path = os.path.join(SCREENSHOTS_DIR, fname)
        ps_script = (
            "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
            "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
            "$bmp = New-Object System.Drawing.Bitmap($b.Width, $b.Height); "
            "$g = [System.Drawing.Graphics]::FromImage($bmp); "
            "$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); "
            "$bmp.Save($env:PY_SHOT_OUT, [System.Drawing.Imaging.ImageFormat]::Png); "
            "$g.Dispose(); $bmp.Dispose()"
        )
        env = dict(os.environ)
        env["PY_SHOT_OUT"] = out_path
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                env=env,
                capture_output=True,
                text=True,
                timeout=8.0,
                shell=False,
                check=False,
            )
            if res.returncode == 0 and os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
                return _receipt(
                    True,
                    "take_screenshot",
                    self.device_label,
                    "capture",
                    data={"path": out_path, "filename": fname, "size_bytes": os.path.getsize(out_path)},
                )
            return _receipt(False, "take_screenshot", self.device_label, "capture", error=(res.stderr or "Screenshot failed").strip())
        except Exception as exc:
            return _receipt(False, "take_screenshot", self.device_label, "capture", error=f"Screenshot failed: {type(exc).__name__}")

    def _list_running_apps(self) -> Dict[str, Any]:
        """List visible windowed process names."""
        ps_script = (
            "Get-Process | Where-Object { $_.MainWindowHandle -ne 0 } | "
            "Select-Object -ExpandProperty ProcessName -Unique | Sort-Object"
        )
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=5.0,
                shell=False,
                check=False,
            )
            if res.returncode != 0:
                return _receipt(False, "list_running_apps", self.device_label, "list", error=(res.stderr or "Process listing failed").strip())
            apps = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
            return _receipt(True, "list_running_apps", self.device_label, "list", data={"apps": apps, "count": len(apps)})
        except Exception as exc:
            return _receipt(False, "list_running_apps", self.device_label, "list", error=f"List running apps failed: {type(exc).__name__}")

    def _get_system_time(self) -> Dict[str, Any]:
        """Return exact local OS date, time, and Windows timezone (tzutil /g)."""
        now = datetime.datetime.now().astimezone()
        tz_name = ""
        try:
            res = subprocess.run(
                ["tzutil", "/g"],
                capture_output=True,
                text=True,
                timeout=3.0,
                shell=False,
                check=False,
            )
            if res.returncode == 0:
                tz_name = res.stdout.strip()
        except Exception:
            tz_name = ""
        return _receipt(
            True,
            "get_system_time",
            self.device_label,
            "read",
            data={
                "date": now.strftime("%Y-%m-%d"),
                "time": now.strftime("%H:%M:%S"),
                "iso": now.isoformat(timespec="seconds"),
                "windows_timezone": tz_name or str(now.tzinfo or "unknown"),
                "utc_offset": now.strftime("%z"),
            },
        )

    def _sync_system_time(self) -> Dict[str, Any]:
        """Run Windows time sync (w32tm /resync) and return real success/error output."""
        try:
            res = subprocess.run(
                ["w32tm", "/resync"],
                capture_output=True,
                text=True,
                timeout=10.0,
                shell=False,
                check=False,
            )
            stdout = (res.stdout or "").strip()
            stderr = (res.stderr or "").strip()
            ok = res.returncode == 0
            err_msg = None if ok else (stderr or stdout or f"w32tm exited with code {res.returncode} (may require administrator privileges or Windows Time service).")
            return _receipt(
                ok,
                "sync_system_time",
                self.device_label,
                "resync",
                data={"returncode": res.returncode, "output": stdout or stderr},
                error=err_msg,
            )
        except Exception as exc:
            return _receipt(
                False,
                "sync_system_time",
                self.device_label,
                "resync",
                error=f"Time sync unavailable: {type(exc).__name__}",
            )

    def _list_apps(self) -> Dict[str, Any]:
        """Return the allowlisted app names available for open_app."""
        return _receipt(
            True,
            "list_apps",
            self.device_label,
            "list",
            data={"apps": sorted(self.app_allowlist.keys())},
        )

    def _set_volume(self, args: Dict[str, Any]) -> Dict[str, Any]:
        """Set Windows master speaker volume (0-100) via Win32 Core Audio COM."""
        raw_level = args.get("level")
        try:
            level = int(raw_level)
        except (TypeError, ValueError):
            return _receipt(False, "set_volume", self.device_label, "set", error="Field 'level' must be an integer 0-100")
        level = max(0, min(100, level))
        scalar = round(level / 100.0, 4)
        ps_script = (
            "Add-Type -TypeDefinition @'\n"
            "using System;\n"
            "using System.Runtime.InteropServices;\n"
            "[Guid(\"5CDF2C82-841E-4546-9722-0CF74078229A\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
            "interface IAudioEndpointVolume {\n"
            "  int f1(); int f2(); int f3(); int f4();\n"
            "  int SetMasterVolumeLevelScalar(float fLevel, ref Guid pguidEventContext);\n"
            "  int f5(); int GetMasterVolumeLevelScalar(out float pfLevel);\n"
            "}\n"
            "[Guid(\"D666063F-1587-4E43-81F1-B948E807363F\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
            "interface IMMDevice { int Activate(ref Guid iid, int clsCtx, IntPtr p, out IAudioEndpointVolume vol); }\n"
            "[Guid(\"A95664D2-9614-4F35-A746-DE8DB63617E6\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
            "interface IMMDeviceEnumerator { int f1(); int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice dev); }\n"
            "[ComImport, Guid(\"BCDE0395-E52F-467C-8E3D-C4579291692E\")] class MMDeviceEnumerator {}\n"
            "public class AudioVol {\n"
            "  public static float Set(float v) {\n"
            "    var e = (IMMDeviceEnumerator)new MMDeviceEnumerator();\n"
            "    IMMDevice d; e.GetDefaultAudioEndpoint(0, 1, out d);\n"
            "    var iid = typeof(IAudioEndpointVolume).GUID;\n"
            "    IAudioEndpointVolume vol; d.Activate(ref iid, 23, IntPtr.Zero, out vol);\n"
            "    Guid g = Guid.Empty; vol.SetMasterVolumeLevelScalar(v, ref g);\n"
            "    float cur; vol.GetMasterVolumeLevelScalar(out cur); return cur;\n"
            "  }\n"
            "}\n"
            "'@; "
            f"$cur = [AudioVol]::Set({scalar}); Write-Output ([math]::Round($cur * 100))"
        )
        try:
            res = subprocess.run(
                ["powershell", "-NoProfile", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=8.0,
                shell=False,
                check=False,
            )
            if res.returncode == 0:
                actual = (res.stdout or "").strip()
                return _receipt(
                    True,
                    "set_volume",
                    self.device_label,
                    "set",
                    data={"requested_level": level, "actual_level": int(float(actual)) if actual else level},
                )
            return _receipt(
                False,
                "set_volume",
                self.device_label,
                "set",
                error=(res.stderr or res.stdout or "Volume control failed").strip(),
            )
        except Exception as exc:
            return _receipt(False, "set_volume", self.device_label, "set", error=f"Volume control failed: {type(exc).__name__}")

    def _web_search(self, args: Dict[str, Any]) -> Dict[str, Any]:
        query = str(args.get("query", "")).strip()
        if not query:
            return _receipt(False, "web_search", self.device_label, "search", error="Missing query")

        q_enc = urllib.parse.quote_plus(query)
        results: List[Dict[str, str]] = []
        source_used = "none"

        # 1. DuckDuckGo Instant Answer API
        try:
            url = f"https://api.duckduckgo.com/?q={q_enc}&format=json&no_html=1&skip_disambig=1"
            req = urllib.request.Request(url, headers={"User-Agent": "ProjectY/1.0"})
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                raw = resp.read().decode("utf-8", "ignore").strip()
            if raw:
                data = json.loads(raw)
                abstract = (data.get("AbstractText") or "").strip()
                heading = (data.get("Heading") or "").strip()
                if abstract:
                    results.append({"title": heading or query, "snippet": abstract[:220], "url": data.get("AbstractURL", "")})
                for rt in (data.get("RelatedTopics") or [])[:4]:
                    if isinstance(rt, dict) and rt.get("Text"):
                        results.append({"title": rt["Text"][:60], "snippet": rt["Text"][:180], "url": rt.get("FirstURL", "")})
                    if len(results) >= 3:
                        break
                if results:
                    source_used = "ddg_api"
        except Exception:
            pass

        # 2. DuckDuckGo HTML fallback
        if not results:
            try:
                h_url = f"https://html.duckduckgo.com/html/?q={q_enc}"
                h_req = urllib.request.Request(h_url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(h_req, timeout=6.0) as h_resp:
                    parser = _DDGHtmlParser()
                    parser.feed(h_resp.read().decode("utf-8", "ignore"))
                    results = parser.results
                if results:
                    source_used = "ddg_html"
            except Exception:
                pass

        # 3. Wikipedia OpenSearch JSON fallback (compact read-only summary)
        if not results:
            try:
                w_url = f"https://en.wikipedia.org/w/api.php?action=opensearch&search={q_enc}&limit=3&format=json"
                w_req = urllib.request.Request(w_url, headers={"User-Agent": "ProjectY/1.0"})
                with urllib.request.urlopen(w_req, timeout=6.0) as w_resp:
                    w_data = json.loads(w_resp.read().decode("utf-8", "ignore"))
                if isinstance(w_data, list) and len(w_data) >= 4:
                    titles, descs, urls = w_data[1], w_data[2], w_data[3]
                    for t, d, u in zip(titles, descs, urls):
                        results.append({"title": str(t), "snippet": str(d)[:180], "url": str(u)})
                if results:
                    source_used = "wikipedia"
            except Exception:
                pass

        if not results:
            return _receipt(
                False,
                "web_search",
                self.device_label,
                "search",
                data={"query": query, "source": source_used},
                error=f"No search results returned for '{query}'",
            )

        summary = "; ".join(
            f"{r['title']}: {r['snippet']}" if r.get("snippet") else r["title"]
            for r in results[:3]
        )[:450]
        return _receipt(
            True,
            "web_search",
            self.device_label,
            "search",
            data={"query": query, "source": source_used, "summary": summary, "results": results[:3]},
        )

    def _apps(self, args: Dict[str, Any]) -> Dict[str, Any]:
        action = str(args.get("action", "launch")).lower().strip()
        app_name = str(args.get("app", "")).lower().strip()
        if action not in ("launch", "focus", "close"):
            return _receipt(False, "apps", self.device_label, action, error=f"Unsupported apps action '{action}'")
        if app_name not in self.app_allowlist:
            return _receipt(
                False,
                "apps",
                self.device_label,
                action,
                status="rejected_allowlist",
                error=f"App '{app_name}' is not in allowlist: {sorted(self.app_allowlist.keys())}",
            )

        spec = self.app_allowlist[app_name]
        exe = spec["exe"]
        proc_name = spec.get("proc") or os.path.basename(exe)

        if action == "launch":
            resolved_exe = self._resolve_app_exe(spec)
            if not resolved_exe:
                return _receipt(
                    False,
                    "apps",
                    self.device_label,
                    "launch",
                    status="not_installed",
                    error=f"App '{app_name}' is not installed or not found on PATH/standard locations.",
                )
            try:
                cwd = os.path.dirname(resolved_exe) if os.path.isabs(resolved_exe) else None
                proc = subprocess.Popen([resolved_exe], cwd=cwd, shell=False)
                return _receipt(True, "apps", self.device_label, "launch", data={"app": app_name, "exe": resolved_exe, "pid": proc.pid})
            except Exception as exc:
                return _receipt(False, "apps", self.device_label, "launch", error=f"Launch failed: {type(exc).__name__}")

        if action == "focus":
            # Focus first visible window matching process image via PowerShell AppActivate (no raw LLM input)
            ps = (
                "$p = Get-Process -Name $env:PY_PROC -ErrorAction SilentlyContinue | Select-Object -First 1; "
                "if ($p -and $p.MainWindowHandle -ne 0) { "
                "$ws = New-Object -ComObject WScript.Shell; "
                "if ($ws.AppActivate($p.Id)) { Write-Output ('FOCUSED:' + $p.Id) } else { Write-Output 'FAILED' } "
                "} else { Write-Output 'NOT_FOUND' }"
            )
            env = dict(os.environ)
            env["PY_PROC"] = os.path.splitext(proc_name)[0]
            try:
                out = subprocess.check_output(["powershell", "-NoProfile", "-Command", ps], env=env, text=True, timeout=4.0).strip()
                if out.startswith("FOCUSED:"):
                    return _receipt(True, "apps", self.device_label, "focus", data={"app": app_name, "pid": int(out.split(":")[1])})
                return _receipt(False, "apps", self.device_label, "focus", error=f"Window not focusable ({out})")
            except Exception as exc:
                return _receipt(False, "apps", self.device_label, "focus", error=f"Focus failed: {type(exc).__name__}")

        # action == "close"
        try:
            res = subprocess.run(
                ["taskkill", "/IM", proc_name],
                capture_output=True,
                text=True,
                timeout=4.0,
                shell=False,
                check=False,
            )
            ok = res.returncode == 0
            return _receipt(
                ok,
                "apps",
                self.device_label,
                "close",
                data={"app": app_name, "process": proc_name, "returncode": res.returncode},
                error=None if ok else (res.stderr.strip() or res.stdout.strip() or "Process not running"),
            )
        except Exception as exc:
            return _receipt(False, "apps", self.device_label, "close", error=f"Close failed: {type(exc).__name__}")

    def _media(self, args: Dict[str, Any]) -> Dict[str, Any]:
        action = str(args.get("action", "play_pause")).lower().strip()
        if action not in MEDIA_VK:
            return _receipt(
                False,
                "media",
                self.device_label,
                action,
                status="rejected_allowlist",
                error=f"Unsupported media action '{action}'. Allowed: {sorted(MEDIA_VK.keys())}",
            )
        vk = MEDIA_VK[action]
        try:
            if hasattr(ctypes, "windll"):
                ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
                ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
                return _receipt(True, "media", self.device_label, action, data={"vk": hex(vk), "sent": True})
            return _receipt(False, "media", self.device_label, action, error="Win32 user32 unavailable")
        except Exception as exc:
            return _receipt(False, "media", self.device_label, action, error=f"Media key failed: {type(exc).__name__}")

    def _stats(self) -> Dict[str, Any]:
        disk_total = disk_used = disk_free = 0.0
        try:
            du = shutil.disk_usage("C:\\")
            disk_total = round(du.total / (1024 ** 3), 2)
            disk_used = round(du.used / (1024 ** 3), 2)
            disk_free = round(du.free / (1024 ** 3), 2)
        except Exception:
            pass

        gpu = _get_gpu_stats()
        data = {
            "cpu_pct": _get_cpu_percent(),
            "ram": _get_ram_stats(),
            "gpu": gpu,
            "vram_used_mib": gpu.get("vram_used_mib"),
            "vram_total_mib": gpu.get("vram_total_mib"),
            "gpu_temp_c": gpu.get("temp_c"),
            "disk_c": {"used_gb": disk_used, "free_gb": disk_free, "total_gb": disk_total},
            "battery": _get_battery_stats(),
        }
        return _receipt(True, "stats", self.device_label, "read", data=data)

    def _files(self, args: Dict[str, Any]) -> Dict[str, Any]:
        action = str(args.get("action", "list")).lower().strip()
        raw_path = str(args.get("path", "")).strip()

        if action == "list":
            if not raw_path:
                existing = [r for r in self.allowed_roots if os.path.isdir(r)]
                return _receipt(True, "files", self.device_label, "list", data={"allowed_roots": existing})
            allowed, resolved = _is_path_allowed(raw_path, self.allowed_roots)
            if not allowed:
                return _receipt(False, "files", self.device_label, "list", status="rejected_allowlist", error=resolved)
            if not os.path.isdir(resolved):
                return _receipt(False, "files", self.device_label, "list", error="Directory not found")
            items = []
            for name in sorted(os.listdir(resolved))[:50]:
                full = os.path.join(resolved, name)
                items.append({
                    "name": name,
                    "is_dir": os.path.isdir(full),
                    "size_bytes": os.path.getsize(full) if os.path.isfile(full) else 0,
                })
            return _receipt(True, "files", self.device_label, "list", data={"path": resolved, "items": items})

        if action in ("preview_move", "move"):
            raw_dest = str(args.get("dest", "")).strip()
            ok_src, src = _is_path_allowed(raw_path, self.allowed_roots)
            if not ok_src:
                return _receipt(False, "files", self.device_label, action, status="rejected_allowlist", error=src)
            ok_dst, dst = _is_path_allowed(raw_dest, self.allowed_roots)
            if not ok_dst:
                return _receipt(False, "files", self.device_label, action, status="rejected_allowlist", error=dst)
            if not os.path.exists(src):
                return _receipt(False, "files", self.device_label, action, error=f"Source not found: {src}")

            if action == "preview_move":
                cid = f"cfm-{uuid.uuid4().hex[:8]}"
                size = os.path.getsize(src) if os.path.isfile(src) else 0
                self._pending_confirms[cid] = {"op": "move", "src": src, "dst": dst, "ts": time.time()}
                return _receipt(
                    True,
                    "files",
                    self.device_label,
                    "preview_move",
                    status="preview",
                    data={"confirm_id": cid, "src": src, "dest": dst, "size_bytes": size},
                )

            confirm_id = str(args.get("confirm_id", "")).strip()
            pending = self._pending_confirms.get(confirm_id)
            if not pending or pending["op"] != "move" or pending["src"] != src or pending["dst"] != dst:
                cid = f"cfm-{uuid.uuid4().hex[:8]}"
                size = os.path.getsize(src) if os.path.isfile(src) else 0
                self._pending_confirms[cid] = {"op": "move", "src": src, "dst": dst, "ts": time.time()}
                return _receipt(
                    False,
                    "files",
                    self.device_label,
                    "move",
                    status="preview_required",
                    data={"confirm_id": cid, "src": src, "dest": dst, "size_bytes": size},
                    error="Preview confirmation required before moving files.",
                )

            self._pending_confirms.pop(confirm_id, None)
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.move(src, dst)
                return _receipt(True, "files", self.device_label, "move", data={"src": src, "dest": dst, "moved": True})
            except Exception as exc:
                return _receipt(False, "files", self.device_label, "move", error=f"Move failed: {type(exc).__name__}")

        if action in ("preview_recycle", "recycle"):
            ok_src, src = _is_path_allowed(raw_path, self.allowed_roots)
            if not ok_src:
                return _receipt(False, "files", self.device_label, action, status="rejected_allowlist", error=src)
            if not os.path.exists(src):
                return _receipt(False, "files", self.device_label, action, error=f"Target not found: {src}")

            if action == "preview_recycle":
                cid = f"cfm-{uuid.uuid4().hex[:8]}"
                size = os.path.getsize(src) if os.path.isfile(src) else 0
                self._pending_confirms[cid] = {"op": "recycle", "src": src, "ts": time.time()}
                return _receipt(
                    True,
                    "files",
                    self.device_label,
                    "preview_recycle",
                    status="preview",
                    data={"confirm_id": cid, "path": src, "size_bytes": size, "mode": "recycle_bin_only"},
                )

            confirm_id = str(args.get("confirm_id", "")).strip()
            pending = self._pending_confirms.get(confirm_id)
            if not pending or pending["op"] != "recycle" or pending["src"] != src:
                cid = f"cfm-{uuid.uuid4().hex[:8]}"
                size = os.path.getsize(src) if os.path.isfile(src) else 0
                self._pending_confirms[cid] = {"op": "recycle", "src": src, "ts": time.time()}
                return _receipt(
                    False,
                    "files",
                    self.device_label,
                    "recycle",
                    status="preview_required",
                    data={"confirm_id": cid, "path": src, "size_bytes": size, "mode": "recycle_bin_only"},
                    error="Preview confirmation required before sending to Recycle Bin.",
                )

            self._pending_confirms.pop(confirm_id, None)
            ok, code = _recycle_file_win32(src)
            if ok and not os.path.exists(src):
                return _receipt(
                    True,
                    "files",
                    self.device_label,
                    "recycle",
                    data={"path": src, "recycled": True, "mode": "recycle_bin_only"},
                )
            return _receipt(False, "files", self.device_label, "recycle", error=f"Recycle Bin operation failed (code={code})")

        # Explicitly reject any attempt at permanent deletion
        if action in ("delete", "rm", "remove", "unlink", "perm_delete"):
            return _receipt(
                False,
                "files",
                self.device_label,
                action,
                status="rejected_policy",
                error="Permanent delete is forbidden. Use preview_recycle + recycle (Recycle Bin only).",
            )

        return _receipt(False, "files", self.device_label, action, error=f"Unsupported files action '{action}'")


class ToolBelt:
    """Hub-side router for laptop | pc | both with audit logging and graceful offline PC handling."""

    def __init__(self, config: Optional[Dict[str, Any]] = None, audit_path: str = AUDIT_LOG_PATH) -> None:
        self.config = config or {}
        pc_cfg = self.config.get("pc_node", {})
        self.pc_host: str = str(pc_cfg.get("host", "192.168.29.200"))
        self.pc_port: int = int(pc_cfg.get("port", 4710))
        self._pc_token: str = str(pc_cfg.get("token", ""))  # Never logged or exposed
        self.local = LocalToolExecutor(device_label="laptop", config=self.config)
        self.audit_path = audit_path
        os.makedirs(os.path.dirname(self.audit_path), exist_ok=True)

    def _audit(self, entry: Dict[str, Any]) -> None:
        """Append sanitized receipt to tool_audit.log (no tokens/secrets)."""
        safe = {
            "timestamp": entry.get("timestamp") or datetime.datetime.now().isoformat(timespec="seconds"),
            "receipt_id": entry.get("receipt_id"),
            "tool": entry.get("tool"),
            "target": entry.get("target"),
            "action": entry.get("action"),
            "ok": entry.get("ok"),
            "status": entry.get("status"),
            "error": entry.get("error"),
        }
        if entry.get("tool") == "web_search" and isinstance(entry.get("data"), dict):
            safe["query"] = entry["data"].get("query")
        try:
            with open(self.audit_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(safe) + "\n")
        except OSError:
            pass

    def recent_audit(self, limit: int = 20) -> List[Dict[str, Any]]:
        if not os.path.isfile(self.audit_path):
            return []
        try:
            with open(self.audit_path, "r", encoding="utf-8") as f:
                lines = [ln.strip() for ln in f if ln.strip()]
            out = []
            for ln in lines[-limit:]:
                try:
                    out.append(json.loads(ln))
                except json.JSONDecodeError:
                    continue
            return out
        except OSError:
            return []

    def pc_heartbeat(self, timeout_s: float = 2.5) -> Dict[str, Any]:
        """Check desktop PC y_node.py health without leaking secrets."""
        url = f"http://{self.pc_host}:{self.pc_port}/heartbeat"
        req = urllib.request.Request(url, data=b"{}", method="POST")
        req.add_header("Content-Type", "application/json")
        if self._pc_token:
            req.add_header("X-Y-Node-Token", self._pc_token)

        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            return {
                "online": bool(body.get("ok")),
                "host": self.pc_host,
                "port": self.pc_port,
                "latency_s": round(time.perf_counter() - t0, 3),
                "uptime_s": body.get("uptime_s"),
                "hostname": body.get("hostname"),
            }
        except urllib.error.HTTPError as exc:
            return {
                "online": False,
                "host": self.pc_host,
                "port": self.pc_port,
                "status": "auth_error" if exc.code in (401, 403) else "http_error",
                "error": f"HTTP {exc.code}",
            }
        except Exception:
            return {
                "online": False,
                "host": self.pc_host,
                "port": self.pc_port,
                "status": "pc_offline",
                "error": "PC offline",
            }

    def pc_shutdown(self, timeout_s: float = 3.0) -> Dict[str, Any]:
        """Send authenticated shutdown signal to desktop PC y_node.py without leaking secrets."""
        url = f"http://{self.pc_host}:{self.pc_port}/shutdown"
        req = urllib.request.Request(url, data=b"{}", method="POST")
        req.add_header("Content-Type", "application/json")
        if self._pc_token:
            req.add_header("X-Y-Node-Token", self._pc_token)

        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            return {
                "ok": bool(body.get("ok")),
                "shutting_down": bool(body.get("shutting_down")),
                "host": self.pc_host,
                "port": self.pc_port,
            }
        except urllib.error.HTTPError as exc:
            return {
                "ok": False,
                "host": self.pc_host,
                "port": self.pc_port,
                "status": "auth_error" if exc.code in (401, 403) else "http_error",
                "error": f"HTTP {exc.code}",
            }
        except Exception:
            return {
                "ok": False,
                "host": self.pc_host,
                "port": self.pc_port,
                "status": "pc_offline",
                "error": "PC offline",
            }

    def _call_pc(self, tool: str, args: Dict[str, Any], timeout_s: float = 8.0) -> Dict[str, Any]:
        url = f"http://{self.pc_host}:{self.pc_port}/tool"
        payload = json.dumps({"tool": tool, "args": args}).encode("utf-8")
        req = urllib.request.Request(url, data=payload, method="POST")
        req.add_header("Content-Type", "application/json")
        if self._pc_token:
            req.add_header("X-Y-Node-Token", self._pc_token)

        try:
            with urllib.request.urlopen(req, timeout=timeout_s) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                err_body = json.loads(exc.read().decode("utf-8"))
            except Exception:
                err_body = {}
            if exc.code in (401, 403):
                return _receipt(
                    False,
                    tool,
                    "pc",
                    str(args.get("action", "call")),
                    status="auth_rejected",
                    error=err_body.get("error") or f"HTTP {exc.code}",
                )
            if isinstance(err_body, dict) and "receipt_id" in err_body and "ok" in err_body:
                return err_body
            return _receipt(
                False,
                tool,
                "pc",
                str(args.get("action", "call")),
                status="pc_error",
                error=err_body.get("error") or f"HTTP {exc.code}",
            )
        except Exception:
            return _receipt(
                False,
                tool,
                "pc",
                str(args.get("action", "call")),
                status="pc_offline",
                error="PC offline (y_node unreachable)",
            )

    def execute(self, tool: str, target: str = "laptop", args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        args = dict(args) if isinstance(args, dict) else {}
        tool = (tool or "").lower().strip()
        target = (target or "laptop").lower().strip()

        if tool not in VALID_TOOLS:
            r = _receipt(False, tool, target, "unknown", error=f"Unknown tool '{tool}'")
            self._audit(r)
            return r
        if target not in VALID_TARGETS:
            r = _receipt(False, tool, target, "invalid_target", error=f"Invalid target '{target}'")
            self._audit(r)
            return r

        if target == "laptop":
            r = self.local.execute(tool, args)
            self._audit(r)
            return r

        if target == "pc":
            r = self._call_pc(tool, args)
            self._audit(r)
            return r

        # target == "both"
        laptop_r = self.local.execute(tool, args)
        pc_r = self._call_pc(tool, args)
        self._audit(laptop_r)
        self._audit(pc_r)
        combined = _receipt(
            bool(laptop_r.get("ok") and pc_r.get("ok")),
            tool,
            "both",
            str(args.get("action", laptop_r.get("action", "run"))),
            status="ok" if (laptop_r.get("ok") and pc_r.get("ok")) else "partial_or_failed",
            data={"results": {"laptop": laptop_r, "pc": pc_r}},
            error=None if (laptop_r.get("ok") and pc_r.get("ok")) else (pc_r.get("error") or laptop_r.get("error")),
        )
        return combined

    @staticmethod
    def parse_tool_tags(text: str) -> Tuple[str, List[Dict[str, Any]]]:
        """Parse and strip [TOOL:name ...] tags deterministically from LLM output."""
        calls: List[Dict[str, Any]] = []

        def _repl(match: re.Match) -> str:
            tool = match.group(1).lower().strip()
            raw_args = (match.group(2) or "").strip()
            args: Dict[str, Any] = {}
            target = "laptop"
            if raw_args.startswith("{") and raw_args.endswith("}"):
                try:
                    parsed = json.loads(raw_args)
                    if isinstance(parsed, dict):
                        target = str(parsed.pop("target", "laptop"))
                        args = parsed
                except json.JSONDecodeError:
                    pass
            elif raw_args:
                for kv in KV_RE.finditer(raw_args):
                    k = kv.group(1)
                    v = kv.group(2) if kv.group(2) is not None else (kv.group(3) if kv.group(3) is not None else kv.group(4))
                    if k == "target":
                        target = v
                    elif v.lower() == "true":
                        args[k] = True
                    elif v.lower() == "false":
                        args[k] = False
                    else:
                        args[k] = v
            calls.append({"tool": tool, "target": target, "args": args})
            return ""

        clean = TOOL_TAG_RE.sub(_repl, text or "")
        clean = re.sub(r"\s{2,}", " ", clean).strip()
        return clean, calls

    @staticmethod
    def format_receipt_summary(receipts: List[Dict[str, Any]]) -> str:
        """Receipts-only summary line appended to replies; never claims success unless ok=True."""
        parts: List[str] = []
        for r in receipts:
            tid = r.get("receipt_id", "none")
            tool = r.get("tool")
            target = r.get("target")
            if r.get("ok"):
                if tool == "web_search" and isinstance(r.get("data"), dict):
                    parts.append(f"[Receipt {tid}: {tool}@{target} OK — {r['data'].get('summary', '')[:160]}]")
                elif tool == "stats" and isinstance(r.get("data"), dict):
                    d = r["data"]
                    ram = d.get("ram", {})
                    parts.append(
                        f"[Receipt {tid}: stats@{target} OK — CPU {d.get('cpu_pct')}%, "
                        f"RAM {ram.get('percent')}% ({ram.get('used_gb')}/{ram.get('total_gb')} GB), "
                        f"VRAM {d.get('vram_used_mib')}/{d.get('vram_total_mib')} MiB]"
                    )
                elif tool == "get_system_time" and isinstance(r.get("data"), dict):
                    d = r["data"]
                    parts.append(
                        f"[Receipt {tid}: time@{target} OK — {d.get('date')} {d.get('time')} ({d.get('windows_timezone')})]"
                    )
                elif tool == "list_apps" and isinstance(r.get("data"), dict):
                    parts.append(f"[Receipt {tid}: list_apps@{target} OK — {', '.join(r['data'].get('apps', []))}]")
                elif tool == "set_volume" and isinstance(r.get("data"), dict):
                    parts.append(f"[Receipt {tid}: set_volume@{target} OK — {r['data'].get('actual_level')}%]")
                elif tool == "take_screenshot" and isinstance(r.get("data"), dict):
                    parts.append(f"[Receipt {tid}: screenshot@{target} OK — {r['data'].get('path')}]")
                elif tool == "list_running_apps" and isinstance(r.get("data"), dict):
                    parts.append(f"[Receipt {tid}: running_apps@{target} OK — {r['data'].get('count')} apps]")
                else:
                    parts.append(f"[Receipt {tid}: {tool}@{target} {r.get('action')} OK]")
            else:
                parts.append(f"[Receipt {tid}: {tool}@{target} FAILED — {r.get('error', 'error')}]")
        return " ".join(parts)
