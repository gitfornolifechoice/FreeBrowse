"""Hermes Skybar — minimal Liquid Glass floating capsule inspired by OpenAI Skydive.

Zero third-party dependencies (Python stdlib tkinter + ctypes Win32/DWM).
Always runs in DRIVER mode using qwen3-vl-skybar:8b at 1024x640 (fast inline thought-first JSON),
with invisible hard safety invariants:
  - Esc anywhere = instant emergency stop
  - Cursor to top-left (0, 0) = instant failsafe stop
  - Temporary hide-and-restore when clicking behind Skybar
  - Optional confirmation gate via safety.CONFIRM_RISKY_ACTIONS (currently False for test bench)
  - Normal Windows user permissions (never elevated/admin)
  - Max 30 steps per run + LoopGuard + JSONL audit log in sandbox/
"""

from __future__ import annotations

from collections import OrderedDict
import ctypes
from ctypes import wintypes
import gc
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont

import glass_icons
import hermes_bridge
import ollama_client
import uia_bridge
from safety import (
    AuditLogger,
    DEFAULT_MAX_STEPS,
    DRIVER_COUNTDOWN_SECONDS,
    LoopGuard,
    MODE_DRIVER,
    POINTER_ACTIONS,
    check_action_safety,
    format_action_summary,
    format_history_action,
    is_corner_failsafe,
)
from win_screen import (
    capture_screen_frame,
    enable_dpi_awareness,
    exclude_from_capture,
    execute_action,
    find_app_shortcut,
    fingerprint_diff,
    get_cursor_pos,
    get_screen_size,
    get_top_level_hwnd,
    is_escape_pressed,
    norm_to_px,
    open_app,
    set_click_through,
    set_tool_window,
    wait_for_tab_confirm,
)

dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)

# DWM attributes (Windows 11)
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMWCP_ROUND = 2
DWMSBT_TRANSIENTWINDOW = 3  # Acrylic frosted glass

# Undocumented Windows 10/11 Acrylic blur helper
class ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_uint32),
        ("AnimationId", ctypes.c_int),
    ]


class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]


WCA_ACCENT_POLICY = 19
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4

# Liquid Glass color tokens (pure neutral R=G=B — zero pink/purple tint!)
GLASS_BG = "#161616"
GLASS_RIM = "#6A6A6A"
GLASS_RIM_TOP = "#D2D2D2"
GLASS_RIM_ACTIVE = "#8BE9FD"
GLASS_BUBBLE = "#161616"
GLASS_BUBBLE_RIM = "#5E5E5E"
GLASS_BTN_BG = "#2A2A2A"
GLASS_BTN_HOVER = "#424242"
FG = "#F2F2F2"
FG_SOFT = "#D4D4D4"
FG_MUTED = "#9E9E9E"
ACCENT_BLUE = "#3574F0"
ACCENT_BLUE_HOVER = "#4A86F7"
ACCENT_BLUE_RIM = "#6BA0FF"
ACCENT_STOP = "#DC3B3B"
ACCENT_STOP_HOVER = "#EF4F4F"
ACCENT_STOP_RIM = "#FF7D7D"
ACCENT_CYAN = "#7CE8FF"
ACCENT_AMBER = "#FBBF24"
ACCENT_GREEN = "#34D399"
ACCENT_RED = "#F87171"
TRANSPARENT_KEY = "#010203"

PILL_W_IDLE = 310     # Compact floating pill when resting (includes Think toggle)
PILL_W_FOCUS = 400    # Immediately widens when clicked/focused
PILL_W_MAX = 578      # Expands horizontally up to here, then grows downwards!
PILL_H_MIN = 44
PILL_H_MAX = 200
PILL_RADIUS = 22      # Full stadium semicircle ends at 44px height
CHIP_W = 56
CHIP_H = 22
THINK_ON_LEVEL = "medium"
DEBUG_LOGS = True     # True = real-time verbose logs in popover + sandbox/skybar_live.log
LIVE_LOG_MAX_BYTES = 2 * 1024 * 1024  # 2 MB cap (rotates to skybar_live.log.old)
MAX_LOG_LINES = 500                   # Cap Tk Text memory on long runs
BG_CACHE_MAX = 48                     # Bounded LRU for SDF pill background PhotoImages
CORNER_FAILSAFE_TICKS = 7             # 7 * 50ms = 0.35s hold prevents accidental tab-#1 stops
APPROVAL_TIMEOUT_SECONDS = 60.0       # Unanswered risky-action prompt auto-denies (fail-closed)

POPOVER_GAP = 10
POPOVER_W = 540 if DEBUG_LOGS else 420
POPOVER_H = 380 if DEBUG_LOGS else 300
POPOVER_RADIUS = 18

PROMPT_FONT = ("Segoe UI Variable Text", 9)
UI_FONT = "Segoe UI Variable Text"
UI_DISPLAY_FONT = "Segoe UI Variable Display"
DEFAULT_PROFILE = "Fast"
PLACEHOLDER = "Control computer"

# --- Zero-button auto-router: Web (Hermes Browser Connect) vs Desktop (windows-use) ---

_URL_OR_DOMAIN_RE = re.compile(
    r"(?:https?://|www\.|\blocalhost:\d+\b|\b127\.0\.0\.1(?::\d+)?\b|\b[a-z0-9-]+\.(?:com|org|net|io|dev|edu|gov|ai|co|app|in|uk|rs|sh|xyz|gg|me)\b)",
    re.IGNORECASE,
)
_SEARCH_WEB_RE = re.compile(
    r"\b(?:search\s+(?:the\s+)?(?:web|google|youtube|reddit|bing|duckduckgo|github|wikipedia)\b|"
    r"google\s+(?:for|about)\b|look\s+up\b|browse\s+to\b|download\s+\S+\s+from\b)",
    re.IGNORECASE,
)
_WEB_SIGNAL_RE = re.compile(
    r"\b(?:brave|chrome|chromium|edge|safari|firefox|zen(?:\s+browser)?|waterfox|librewolf|"
    r"browser\s+tab|new\s+tab|this\s+tab|current\s+tab|"
    r"open\s+tab|switch\s+(?:to\s+)?(?:the\s+)?tab|close\s+tab|next\s+tab|prev(?:ious)?\s+tab|"
    r"url|website|webpage|web\s+page|youtube|coursera|github|gmail|reddit|twitter|linkedin|"
    r"wikipedia|amazon|chatgpt|telegram\s+web|whatsapp\s+web|discord\s+web|slack\s+web)\b",
    re.IGNORECASE,
)
_GECKO_BROWSER_RE = re.compile(r"\b(?:zen(?:\s+browser)?|firefox|waterfox|librewolf)\b", re.IGNORECASE)
_CHROMIUM_BROWSER_RE = re.compile(r"\b(?:brave|chrome|chromium|edge)\b", re.IGNORECASE)
_DESKTOP_APP_RE = re.compile(
    r"\b(?:ms\s*paint|mspaint|paint|notepad\+?\+?|calculator|calc|file\s+explorer|windows\s+explorer|"
    r"explorer|task\s+manager|control\s+panel|device\s+manager|registry\s+editor|regedit|"
    r"windows\s+settings|system\s+settings|settings\s+app|powershell|cmd|command\s+prompt|"
    r"windows\s+terminal|vs\s*code|vscode|microsoft\s+word|ms\s+word|excel|powerpoint|"
    r"snipping\s+tool|obs(?:\s+studio)?|blender|vlc|spotify|telegram\s+desktop|"
    r"telegram\s+app|whatsapp\s+desktop|whatsapp\s+app|discord\s+desktop|discord\s+app|"
    r"wordpad|sticky\s+notes|clock\s+app|photos\s+app|camera\s+app|microsoft\s+store)\b",
    re.IGNORECASE,
)
_DESKTOP_ACTION_RE = re.compile(
    r"\b(?:draw|sketch|doodle|canvas|volume|mute|unmute|brightness|wi-?fi|bluetooth|"
    r"airplane\s+mode|dark\s+mode|light\s+mode|wallpaper|recycle\s+bin|taskbar|start\s+menu|"
    r"minimize|maximize|unmaximize|restore\s+window|resize\s+(?:the\s+)?(?:window|\w+)|"
    r"move\s+(?:the\s+)?window|snap\s+(?:the\s+)?window|close\s+(?:the\s+)?window|"
    r"alt\s*\+\s*tab|win\s*\+\s*[a-z]|take\s+(?:a\s+)?screenshot|snip\s+(?:the\s+)?screen|"
    r"create\s+(?:a\s+)?folder|rename\s+(?:the\s+)?file|delete\s+(?:the\s+)?file|"
    r"move\s+(?:the\s+)?file|downloads\s+folder|documents\s+folder|on\s+(?:the\s+)?desktop|"
    r"save\s+as\b|open\s+settings\b|change\s+settings\b|go\s+to\s+settings\b)\b",
    re.IGNORECASE,
)
_MSG_INTENT_RE = re.compile(
    r"\b(?:message|msg|dm|text|ping|reply\s+to|send\s+(?:a\s+)?(?:message|msg|dm|text)\s+to)\b",
    re.IGNORECASE,
)
_DESKTOP_LAUNCH_VERB_RE = re.compile(
    r"\b(?:open|launch|start|run|switch\s+to|focus|use|in|close|minimize|maximize|resize|save)\b",
    re.IGNORECASE,
)
_EXPLICIT_BROWSER_OPEN_RE = re.compile(
    r"\b(?:open|launch|start|switch\s+to|focus|use|in)\s+(?:brave|chrome|chromium|edge|firefox|zen(?:\s+browser)?)\b",
    re.IGNORECASE,
)
_SCREEN_REF_RE = re.compile(
    r"\b(?:current\s+browser|this\s+browser|my\s+browser|active\s+browser|same\s+browser|"
    r"current\s+tab|this\s+tab|active\s+tab|open\s+tab|same\s+tab|no\s+new\s+tab|don'?t\s+open\s+(?:a\s+)?new\s+tab|"
    r"on\s+(?:my|your|ur|the)\s+screen|on\s+screen|visible\s+screen|as\s+seen\s+on|already\s+open|"
    r"in\s+my\s+zen|open\s+in\s+zen|in\s+my\s+firefox|open\s+in\s+firefox)\b",
    re.IGNORECASE,
)
_BROWSER_PROCS = {
    "zen": "zen",
    "firefox": "firefox",
    "librewolf": "librewolf",
    "waterfox": "waterfox",
    "brave": "brave",
    "chrome": "chrome",
    "msedge": "edge",
    "chromium": "chromium",
}
_GECKO_KEYS = {"zen", "firefox", "librewolf", "waterfox"}
_BROWSER_LABELS = {
    "zen": "Zen Browser",
    "firefox": "Firefox",
    "librewolf": "LibreWolf",
    "waterfox": "Waterfox",
    "brave": "Brave",
    "chrome": "Chrome",
    "edge": "Edge",
    "chromium": "Chromium",
}
_WINDOW_MGMT_RE = re.compile(
    r"\b(?:minimize|maximize|unmaximize|restore\s+(?:the\s+)?(?:\w+\s+)?window|resize\s+(?:the\s+)?(?:window|\w+)|"
    r"move\s+(?:the\s+)?(?:\w+\s+)?window|snap\s+(?:the\s+)?(?:\w+\s+)?window|close\s+(?:the\s+)?(?:\w+\s+)?(?:window|app)|"
    r"alt\s*\+\s*tab|win\s*\+\s*[a-z])\b",
    re.IGNORECASE,
)

_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_GWL_EXSTYLE_AB = -20
_WS_EX_TOOLWINDOW_AB = 0x00000080
_DWMWA_CLOAKED = 14


def detect_active_browser(exclude_hwnds: set[int] | None = None) -> tuple[str, str, int] | None:
    """Return (browser_key, window_title, hwnd) for the topmost visible browser window on screen."""
    excl = {h for h in (exclude_hwnds or set()) if h}
    found: list[tuple[str, str, int]] = []
    kernel32 = ctypes.windll.kernel32
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, _lparam):
        if hwnd in excl:
            return True
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        ex = user32.GetWindowLongW(hwnd, _GWL_EXSTYLE_AB)
        if ex & _WS_EX_TOOLWINDOW_AB:
            return True
        cloaked = wintypes.DWORD(0)
        dwmapi.DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if cloaked.value:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return True
        hproc = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return True
        try:
            buf = ctypes.create_unicode_buffer(512)
            sz = wintypes.DWORD(512)
            if not kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(sz)):
                return True
            stem = Path(buf.value).stem.lower()
        finally:
            kernel32.CloseHandle(hproc)
        bkey = _BROWSER_PROCS.get(stem)
        if not bkey:
            return True
        tbuf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, tbuf, length + 1)
        title = tbuf.value.strip()
        if title:
            found.append((bkey, title, int(hwnd)))
            return False  # Topmost visible browser in Z-order wins
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(_cb), 0)
    except Exception:
        return None
    return found[0] if found else None


_ISOLATED_GECKO_RE = re.compile(
    r"\b(?:isolated|clean\s+profile|fresh\s+profile|headless|separate\s+(?:zen|firefox|browser|window)|new\s+profile)\b",
    re.IGNORECASE,
)


def _is_isolated_mcp_gecko_cmd(cmd: str) -> bool:
    cl = (cmd or "").lower()
    return (".firefox-mcp" in cl) or ("firefox_mcp_profile" in cl) or ("-no-remote" in cl and "--marionette" in cl)


def _parse_gecko_proc_lines(lines: list[str], browser_key: str | None = None) -> tuple[str | None, bool]:
    """Return (running_gecko_key, has_marionette) for the user's REAL Gecko browser.

    Ignores isolated @mozilla/firefox-mcp (--autoProfile / .firefox-mcp / -no-remote) windows
    so an orphaned MCP window never tricks classify_backend into spawning another blank profile.
    """
    allowed = {browser_key} if (browser_key in _GECKO_KEYS) else _GECKO_KEYS
    for line in lines:
        if "|" not in line:
            continue
        name, cmd = line.split("|", 1)
        key = name.strip().lower().removesuffix(".exe")
        if key not in allowed:
            continue
        if _is_isolated_mcp_gecko_cmd(cmd):
            continue
        return key, ("--marionette" in cmd.lower())
    return None, False


def gecko_process_state(browser_key: str | None = None) -> tuple[str | None, bool]:
    """Return (running_gecko_key, has_marionette) for the user's real Gecko browser."""
    keys = [browser_key] if (browser_key in _GECKO_KEYS) else ["zen", "firefox", "librewolf", "waterfox"]
    flt = " OR ".join(f"Name='{k}.exe'" for k in keys)
    try:
        out = subprocess.check_output(
            [
                "powershell", "-NoProfile", "-Command",
                f"Get-CimInstance Win32_Process -Filter \"{flt}\" | "
                "Where-Object { $_.CommandLine -notlike '*-contentproc*' } | "
                "ForEach-Object { \"$($_.Name)|$($_.CommandLine)\" }",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return _parse_gecko_proc_lines(out.splitlines(), browser_key=browser_key)
    except Exception:
        pass
    return None, False


def is_gecko_bidi_attached(browser_key: str) -> bool:
    """True only if the running Gecko browser process was started with --marionette (BiDi attachable)."""
    if browser_key not in _GECKO_KEYS:
        return False
    running, has_m = gecko_process_state(browser_key)
    return bool(running and has_m)


def classify_browser_engine(goal: str, active_browser: str | None = None) -> str:
    """Pick the Hermes browser toolset with ZERO hardcoded Brave bias.

    - Explicit browser names in the prompt always win.
    - Otherwise follows whichever browser is visibly active/topmost on screen.
    """
    g = goal.strip()
    has_gecko = bool(_GECKO_BROWSER_RE.search(g))
    has_chromium = bool(_CHROMIUM_BROWSER_RE.search(g))
    if has_gecko and has_chromium:
        return "both"
    if has_gecko:
        return "firefox"
    if has_chromium:
        return "chromium"
    # No browser named: follow the real active browser on screen instead of biasing Brave
    if active_browser and active_browser in _GECKO_KEYS:
        return "firefox"
    return "chromium"


def classify_backend(
    goal: str,
    has_hermes: bool = True,
    has_wu: bool = True,
    active_browser: str | None = None,
    gecko_bidi_live: bool = False,
    gecko_running: bool = False,
) -> str:
    """Pick the best backend for a prompt with zero extra UI buttons and zero browser bias.

    - 'hermes': Web/browser tasks via Chromium CDP (Brave/Chrome) or WebDriver BiDi MCP (Zen/Firefox
      only when no non-Marionette Zen/Firefox window is already open, preventing duplicate blank windows).
    - 'windows-use': Native Windows apps, window management, AND reusing an already-open personal
      Zen/Firefox window that wasn't launched with --marionette.
    - 'driver': Legacy screen-loop fallback when neither Hermes nor windows-use is available.
    """
    if not has_hermes and not has_wu:
        return "driver"
    if not has_wu:
        return "hermes"
    if not has_hermes:
        return "windows-use"

    g = goal.strip()
    if not g:
        return "hermes"

    has_url = bool(_URL_OR_DOMAIN_RE.search(g))
    has_search_web = bool(_SEARCH_WEB_RE.search(g))
    has_web = bool(_WEB_SIGNAL_RE.search(g))
    has_desktop_app = bool(_DESKTOP_APP_RE.search(g))
    has_desktop_action = bool(_DESKTOP_ACTION_RE.search(g))
    has_msg = bool(_MSG_INTENT_RE.search(g))
    has_explicit_browser = bool(_EXPLICIT_BROWSER_OPEN_RE.search(g))
    has_gecko = bool(_GECKO_BROWSER_RE.search(g))
    has_chromium = bool(_CHROMIUM_BROWSER_RE.search(g))
    refs_screen = bool(_SCREEN_REF_RE.search(g))

    # Window management ("minimize zen window", "maximize brave", "resize firefox", "snap chrome") always uses windows-use.
    if _WINDOW_MGMT_RE.search(g) and not has_url and not has_search_web:
        return "windows-use"

    # Explicit native desktop launch (e.g. "open zen and open notepad", "open vscode").
    _explicit_desktop_launch = bool(
        has_desktop_app
        and re.search(
            r"\b(?:open|launch|start|switch\s+to|focus|use|in|close|minimize|maximize|resize)\s+(?:the\s+)?"
            + _DESKTOP_APP_RE.pattern,
            g,
            re.IGNORECASE,
        )
    )
    if _explicit_desktop_launch and not has_search_web:
        return "windows-use"

    # NEVER spawn a duplicate blank --autoProfile Zen/Firefox window when the user's real
    # Zen/Firefox window is already open without --marionette, OR when the user explicitly
    # refers to what is on their screen / current tab! Route straight to windows-use so it
    # stays inside the EXISTING logged-in window instead of opening a blank MCP profile.
    screen_is_gecko = bool(active_browser and active_browser in _GECKO_KEYS)
    wants_isolated = bool(_ISOLATED_GECKO_RE.search(g))
    if (
        not has_chromium
        and not wants_isolated
        and (
            (refs_screen and (screen_is_gecko or has_gecko or gecko_running))
            or (
                not gecko_bidi_live
                and (
                    (screen_is_gecko and (has_web or has_url or has_search_web or has_msg or refs_screen or not has_desktop_app))
                    or (has_gecko and (gecko_running or refs_screen))
                )
            )
        )
    ):
        return "windows-use"

    if has_gecko and not has_desktop_app:
        return "hermes"

    # Pure web searches / URL downloads win over incidental app words (e.g. "search youtube for paint tutorials").
    if (has_search_web or (has_url and not has_desktop_app)) and not has_desktop_action:
        return "hermes"

    # Explicit native app requests (e.g. "open paint and draw a circle", "open notepad", "open telegram desktop").
    # Guard against web prompts that merely mention an app (e.g. "open youtube and watch blender tutorial").
    if has_desktop_app and not has_explicit_browser and not has_search_web:
        if has_url and not _DESKTOP_LAUNCH_VERB_RE.search(re.sub(r"\b(?:download|fetch|check|read|view|find)\b", "", g, flags=re.IGNORECASE)):
            return "hermes"
        if has_web and not re.search(
            r"\b(?:open|launch|start|switch\s+to|focus|use|in|close|minimize|maximize|resize)\s+(?:the\s+)?"
            + _DESKTOP_APP_RE.pattern,
            g,
            re.IGNORECASE,
        ):
            return "hermes"
        return "windows-use"

    # Explicit OS/desktop actions (volume, dark mode, window resize, draw, folders, screenshots) without web target.
    if has_desktop_action and not has_url and not has_web and not has_search_web:
        return "windows-use"

    # Abstract messaging ("message Alex...") defaults to Hermes Brave DOM/CDP (Telegram Web default).
    if has_msg and not has_desktop_app:
        return "hermes"

    # Any remaining explicit web/browser cue or default fallback -> Hermes Browser Connect.
    if has_web or has_url or has_search_web:
        return "hermes"

    # Standalone short desktop words like "settings" or "paint"
    if re.fullmatch(r"(?:settings|paint|mspaint|notepad|calc|calculator|explorer|terminal|cmd|powershell|spotify|vlc|blender|obs)", g, re.IGNORECASE):
        return "windows-use"

    return "hermes"


def _format_wu_tool_call(tool: str, params: dict) -> str:
    """Turn raw windows-use tool calls into clean, compact popover bullets."""
    p = params or {}
    t = tool.lower()
    if t == "open_url":
        u = str(p.get("url", "")).strip()
        if len(u) > 36:
            u = u[:33] + "..."
        return f"Open {u}" if u else "Open URL"
    if t == "done_tool":
        return ""
    if t == "app_tool":
        mode = str(p.get("mode", "launch")).lower()
        name = str(p.get("name", "")).strip()
        if mode == "switch":
            return f"Switch to {name}" if name else "Switch window"
        if mode == "resize":
            return f"Resize {name}" if name else "Resize window"
        return f"Open {name}" if name else "Open app"
    if t == "click_tool":
        lbl = p.get("label")
        if lbl is not None and str(lbl).strip() != "":
            return f"Click [{lbl}]"
        return "Click"
    if t == "type_tool":
        txt = str(p.get("text", "")).strip().replace("\n", " ")
        if len(txt) > 36:
            txt = txt[:33] + "..."
        return f'Type "{txt}"' if txt else "Type"
    if t == "shortcut_tool":
        sc = str(p.get("shortcut", "")).strip()
        return f"Press {sc}" if sc else "Shortcut"
    if t == "move_tool":
        return "Drag" if p.get("drag") else "Move cursor"
    if t == "scroll_tool":
        d = str(p.get("direction", "")).strip()
        return f"Scroll {d}" if d else "Scroll"
    if t == "shell_tool":
        return "Run command"
    if t == "file_tool":
        mode = str(p.get("mode", "")).strip()
        return f"File {mode}".strip()
    if t == "wait_tool":
        dur = p.get("duration", "")
        return f"Wait {dur}s" if dur else "Wait"
    if t == "scrape_tool":
        return "Read page"
    if t == "multi_edit_tool":
        return "Fill fields"
    if t == "multi_select_tool":
        return "Select items"
    if t == "desktop_tool":
        return "Manage desktop"
    return t.replace("_tool", "").replace("_", " ").capitalize()


def apply_rounded_region(hwnd: int, width: int, height: int, radius: int) -> None:
    """Clip a Win32 window to true smooth rounded capsule edges."""
    if not hwnd or width < 2 or height < 2:
        return
    try:
        r = max(1, min(radius, min(width, height) // 2))
        d = r * 2
        rgn = gdi32.CreateRoundRectRgn(0, 0, int(width) + 1, int(height) + 1, d, d)
        if rgn:
            # Windows owns the HRGN after a successful SetWindowRgn call
            user32.SetWindowRgn(wintypes.HWND(hwnd), rgn, True)
    except Exception:
        pass


def _rounded_rect_points(x1: float, y1: float, x2: float, y2: float, r: float) -> list[float]:
    r = max(1.0, min(r, (x2 - x1) / 2.0, (y2 - y1) / 2.0))
    return [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]


def apply_liquid_glass(hwnd: int, alpha_tint_abgr: int = 0x33121212, width: int = 0, height: int = 0, radius: int = PILL_RADIUS) -> None:
    """Apply hardware-AA Windows 11 rounded corners, neutral glass rim, and transparent acrylic blur.

    Intentionally avoids binary 1-bit SetWindowRgn so outer corners stay silky anti-aliased via DWM.
    """
    if not hwnd:
        return
    h = wintypes.HWND(hwnd)
    try:
        dark = ctypes.c_int(1)
        dwmapi.DwmSetWindowAttribute(h, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark), ctypes.sizeof(dark))
        corner = ctypes.c_int(DWMWCP_ROUND)
        dwmapi.DwmSetWindowAttribute(h, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner))
        # Pure neutral silver specular border (COLORREF = 0x00BBGGRR — R=G=B, zero pink!)
        border = ctypes.c_uint32(0x00888888)
        dwmapi.DwmSetWindowAttribute(h, DWMWA_BORDER_COLOR, ctypes.byref(border), ctypes.sizeof(border))
        backdrop = ctypes.c_int(DWMSBT_TRANSIENTWINDOW)
        dwmapi.DwmSetWindowAttribute(h, DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(backdrop), ctypes.sizeof(backdrop))
    except Exception:
        pass
    try:
        accent = ACCENT_POLICY()
        accent.AccentState = ACCENT_ENABLE_ACRYLICBLURBEHIND
        accent.AccentFlags = 2
        accent.GradientColor = alpha_tint_abgr
        data = WINDOWCOMPOSITIONATTRIBDATA()
        data.Attribute = WCA_ACCENT_POLICY
        data.Data = ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p)
        data.SizeOfData = ctypes.sizeof(accent)
        user32.SetWindowCompositionAttribute(h, ctypes.byref(data))
    except Exception:
        pass


class TargetCursorOverlay:
    """Click-through oversized crisp browser pointer cursor (tip exactly at x, y)."""

    def __init__(self, root: tk.Tk) -> None:
        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.attributes("-transparentcolor", TRANSPARENT_KEY)
        self.win.configure(bg=TRANSPARENT_KEY)
        w, h = get_screen_size()
        self.win.geometry(f"{w}x{h}+0+0")
        self.canvas = tk.Canvas(self.win, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.win.update_idletasks()
        self._hwnd = get_top_level_hwnd(self.win)
        set_click_through(self._hwnd)
        exclude_from_capture(self._hwnd)
        self.win.withdraw()

    def _ensure_flags(self) -> None:
        hwnd = get_top_level_hwnd(self.win)
        if hwnd:
            self._hwnd = hwnd
            set_click_through(self._hwnd)
            exclude_from_capture(self._hwnd)

    def show_target(self, x: int, y: int, color: str = FG) -> None:
        self.canvas.delete("all")
        # Offset tip by +2px so the overlay polygon never sits directly beneath pixel (x, y)
        ox, oy = x + 2, y + 2
        pts = [
            ox, oy,
            ox, oy + 32,
            ox + 8, oy + 24,
            ox + 14, oy + 36,
            ox + 19, oy + 33,
            ox + 13, oy + 21,
            ox + 24, oy + 21,
        ]
        shadow = [v + 2 for v in pts]
        self.canvas.create_polygon(shadow, fill="#000000", outline="#000000", width=1)
        self.canvas.create_polygon(pts, fill=color, outline="#111116", width=2)
        self.win.deiconify()
        self.win.lift()
        self._ensure_flags()

    def hide(self) -> None:
        self.canvas.delete("all")
        self.win.withdraw()


class SkybarApp:
    def __init__(self) -> None:
        enable_dpi_awareness()
        if getattr(sys, "frozen", False):
            self.base_dir = Path(sys.executable).resolve().parent
        else:
            self.base_dir = Path(__file__).resolve().parent
        self.sandbox_dir = self.base_dir / "sandbox"
        self.audit = AuditLogger(self.sandbox_dir)

        self.root = tk.Tk()
        self.root.title("Hermes Skybar")
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-transparentcolor", TRANSPARENT_KEY)
        self.root.attributes("-alpha", 0.84)
        self.root.configure(bg=TRANSPARENT_KEY)

        self.screen_w, self.screen_h = get_screen_size()
        self.pill_w = PILL_W_IDLE
        self.pill_h = PILL_H_MIN
        self.center_x = self.screen_w // 2
        self._active_rim = False
        self._is_focused = False
        # Spring-physics animation state (Dynamic Island feel)
        self._cur_w = float(self.pill_w)
        self._cur_h = float(self.pill_h)
        self._tgt_w = float(self.pill_w)
        self._tgt_h = float(self.pill_h)
        self._vel_w = 0.0
        self._vel_h = 0.0
        self._anim_after_id: str | None = None
        self._drain_after_id: str | None = None
        self._anim_last_t = 0.0
        self.pos_x = max(0, self.center_x - self.pill_w // 2)
        self.pos_y = 22
        self._drag_origin = (0, 0)

        self.model = ollama_client.DEFAULT_MODEL
        self.running = False
        self.popover_visible = False
        self.cancel_event = threading.Event()
        self.confirm_event = threading.Event()
        self.hide_ack_event = threading.Event()
        self.overlay_ack_event = threading.Event()
        self.confirm_choice = "deny"
        self.approval_timeout_s = APPROVAL_TIMEOUT_SECONDS
        self._approval_lock = threading.Lock()
        self._approval_seq = 0
        self._approval_active_id = 0
        self._approval_event = threading.Event()
        self._approval_choice = "deny"
        self._approval_prompt_shown = False
        self._current_step_text = "Ready"
        self._final_answer_text = ""
        self.ui_queue: queue.Queue = queue.Queue()
        self._thinking_cache: dict[str, bool] = {}
        self._prefs_path = self.sandbox_dir / "skybar_prefs.json"
        self.reasoning_level = self._load_reasoning_pref()
        self._chip_hover = False

        # Multi-engine zero-button auto-router:
        #   - Hermes Browser Connect (Chromium DOM/CDP on Brave Default profile) for default/Brave/Chrome web tasks
        #   - Hermes @mozilla/firefox-mcp (WebDriver BiDi, --autoProfile) for explicit Zen/Firefox web tasks
        #   - windows-use 0.8.1 (.venv-wu, UIA + Set-of-Mark) for native Windows desktop apps & window management
        self.hermes = hermes_bridge.HermesRunner()
        self._use_hermes_browser = bool(hermes_bridge.find_hermes_exe())
        self._wu_python = self.base_dir / ".venv-wu" / "Scripts" / "python.exe"
        self._wu_script = self.base_dir / "wu_worker.py"
        self._wu_proc: subprocess.Popen | None = None
        self._wu_stderr_fh = None
        self._wu_lock = threading.Lock()
        self._wu_ready = threading.Event()
        self._use_wu = self._wu_python.is_file() and self._wu_script.is_file()
        self._active_backend = ""
        self._stop_reason = ""
        self._run_gen = 0
        self._live_log_fh = None
        self._live_log_lock = threading.Lock()

        self.cursor_overlay = TargetCursorOverlay(self.root)
        self._build_pill()
        self._build_popover()
        self._apply_pill_geometry()

        self.root.update_idletasks()
        self._hwnd = get_top_level_hwnd(self.root)
        set_tool_window(self._hwnd)
        exclude_from_capture(self._hwnd)

        threading.Thread(target=self._resolve_model_bg, daemon=True).start()
        self._drain_queue()
        self._start_failsafe_watcher()

    # --- UI construction ---

    def _build_pill(self) -> None:
        # Pre-render silky SDF anti-aliased button icons (zero jagged Windows GDI ovals!)
        self._icons = {
            "close": tk.PhotoImage(data=glass_icons.render_circle_button(22, GLASS_BTN_BG, GLASS_RIM, GLASS_BG, "close", FG_MUTED, 1.0)),
            "close_h": tk.PhotoImage(data=glass_icons.render_circle_button(22, GLASS_BTN_HOVER, GLASS_RIM_TOP, GLASS_BG, "close", FG, 1.0)),
            "send": tk.PhotoImage(data=glass_icons.render_circle_button(28, ACCENT_BLUE, ACCENT_BLUE_RIM, GLASS_BG, "arrow", "#FFFFFF", 0.9)),
            "send_h": tk.PhotoImage(data=glass_icons.render_circle_button(28, ACCENT_BLUE_HOVER, "#99C0FF", GLASS_BG, "arrow", "#FFFFFF", 0.9)),
            "stop": tk.PhotoImage(data=glass_icons.render_circle_button(28, ACCENT_STOP, ACCENT_STOP_RIM, GLASS_BG, "stop", "#FFFFFF", 0.9)),
            "stop_h": tk.PhotoImage(data=glass_icons.render_circle_button(28, ACCENT_STOP_HOVER, "#FFA0A0", GLASS_BG, "stop", "#FFFFFF", 0.9)),
        }
        # Keyed by (think_on, hovered)
        self._chip_icons: dict[tuple[bool, bool], tk.PhotoImage] = {
            (False, False): tk.PhotoImage(data=glass_icons.render_pill_chip(CHIP_W, CHIP_H, "#252525", "#5C5C5C", GLASS_BG, "#7A7A7A")),
            (False, True):  tk.PhotoImage(data=glass_icons.render_pill_chip(CHIP_W, CHIP_H, "#353535", "#A0A0A0", GLASS_BG, "#B0B0B0")),
            (True, False):  tk.PhotoImage(data=glass_icons.render_pill_chip(CHIP_W, CHIP_H, "#1D365A", "#60A5FA", GLASS_BG, "#60A5FA")),
            (True, True):   tk.PhotoImage(data=glass_icons.render_pill_chip(CHIP_W, CHIP_H, "#254673", "#93C5FD", GLASS_BG, "#93C5FD")),
        }
        self._bg_cache: OrderedDict[tuple[int, int, bool], tk.PhotoImage] = OrderedDict()

        # Full-bleed Canvas holds smooth anti-aliased floating stadium pill PNG (cut-out corners!)
        self.pill_canvas = tk.Canvas(self.root, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        self.pill_canvas.pack(fill="both", expand=True)
        self.pill_canvas.bind("<ButtonPress-1>", self._drag_start)
        self.pill_canvas.bind("<B1-Motion>", self._drag_move)

        # Inner container placed neatly inside the rounded stadium ends
        self.pill = tk.Frame(self.pill_canvas, bg=GLASS_BG, bd=0)
        self._pill_win_id = self.pill_canvas.create_window(
            12, 5, anchor="nw", window=self.pill, width=self.pill_w - 24, height=self.pill_h - 10
        )
        self.pill.bind("<ButtonPress-1>", self._drag_start)
        self.pill.bind("<B1-Motion>", self._drag_move)

        # Anti-aliased circular neutral close button on the left
        self.close_canvas = tk.Label(self.pill, image=self._icons["close"], bg=GLASS_BG, bd=0, highlightthickness=0, cursor="hand2")
        self.close_canvas.pack(side="left", padx=(0, 7), anchor="n", pady=(5, 0))
        self.close_canvas.bind("<Button-1>", lambda _e: self._on_close())
        self.close_canvas.bind("<Enter>", lambda _e: self.close_canvas.configure(image=self._icons["close_h"]))
        self.close_canvas.bind("<Leave>", lambda _e: self.close_canvas.configure(image=self._icons["close"]))

        # Anti-aliased circular send/stop button — pack BEFORE expanding tk.Text!
        self._action_hover = False
        self.action_btn = tk.Label(
            self.pill, image=self._icons["send"], bg=GLASS_BG, bd=0, highlightthickness=0, cursor="hand2"
        )
        self.action_btn.pack(side="right", padx=(6, 0), anchor="n", pady=(2, 0))
        self.action_btn.bind("<Button-1>", lambda _e: self._on_action_btn())
        self.action_btn.bind("<Enter>", lambda _e: self._set_action_hover(True))
        self.action_btn.bind("<Leave>", lambda _e: self._set_action_hover(False))

        # Simple 1-click Liquid Glass Think mode toggle (Off <-> On)
        self.reason_chip = tk.Canvas(
            self.pill, width=CHIP_W, height=CHIP_H, bg=GLASS_BG, bd=0, highlightthickness=0, cursor="hand2"
        )
        self.reason_chip.pack(side="right", padx=(4, 0), anchor="n", pady=(5, 0))
        self.reason_chip.bind("<Button-1>", lambda _e: self._toggle_think())
        self.reason_chip.bind("<Enter>", lambda _e: self._set_chip_hover(True))
        self.reason_chip.bind("<Leave>", lambda _e: self._set_chip_hover(False))
        self._draw_reason_chip()

        # Auto-expanding downward multi-line prompt input — pack LAST so it fills remaining width
        self.has_placeholder = True
        self._resizing = False
        self.prompt_entry = tk.Text(
            self.pill, bg=GLASS_BG, fg=FG_MUTED, insertbackground=FG,
            relief="flat", bd=0, highlightthickness=0, wrap="word",
            font=PROMPT_FONT, height=1, undo=True, maxundo=20,
            spacing1=1, spacing2=2, spacing3=1,
        )
        self.prompt_entry.pack(side="left", fill="both", expand=True, padx=(1, 2), pady=(6, 4))
        self.prompt_entry.insert("1.0", PLACEHOLDER)
        self.prompt_entry.edit_modified(False)
        self.prompt_entry.bind("<FocusIn>", self._on_focus_in)
        self.prompt_entry.bind("<FocusOut>", self._on_focus_out)
        self.prompt_entry.bind("<Return>", self._on_enter_key)
        self.prompt_entry.bind("<Shift-Return>", self._on_shift_enter)
        self.prompt_entry.bind("<Escape>", lambda _e: self._on_escape_key())
        self.prompt_entry.bind("<KeyRelease>", lambda _e: self._resize_pill_to_content())
        self.prompt_entry.bind("<<Modified>>", self._on_text_modified)
        self.prompt_entry.bind("<<Paste>>", lambda _e: self.root.after(10, self._resize_pill_to_content))

        self._draw_pill_glass()

    def _load_reasoning_pref(self) -> str:
        try:
            data = json.loads(self._prefs_path.read_text(encoding="utf-8"))
            lvl = str(data.get("reasoning", "none")).strip().lower()
            return THINK_ON_LEVEL if lvl in ("low", "medium", "high", "on", "true") else "none"
        except Exception:
            return "none"

    def _save_reasoning_pref(self) -> None:
        try:
            self.sandbox_dir.mkdir(parents=True, exist_ok=True)
            self._prefs_path.write_text(json.dumps({"reasoning": self.reasoning_level}), encoding="utf-8")
        except Exception:
            pass

    @property
    def _think_on(self) -> bool:
        return self.reasoning_level != "none"

    def _set_chip_hover(self, hover: bool) -> None:
        self._chip_hover = hover
        self._draw_reason_chip()

    def _draw_reason_chip(self) -> None:
        on = self._think_on
        img = self._chip_icons[(on, self._chip_hover)]
        c = self.reason_chip
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=img)
        txt_color = "#FFFFFF" if (on or self._chip_hover) else FG_SOFT
        c.create_text(33, CHIP_H // 2, text="Think", fill=txt_color, font=(UI_FONT, 7), anchor="center")

    def _toggle_think(self) -> None:
        self.reasoning_level = "none" if self._think_on else THINK_ON_LEVEL
        self._save_reasoning_pref()
        self._draw_reason_chip()

    def _set_action_hover(self, hover: bool) -> None:
        self._action_hover = hover
        self._draw_action_btn()

    def _draw_action_btn(self) -> None:
        key = ("stop_h" if self._action_hover else "stop") if self.running else ("send_h" if self._action_hover else "send")
        self.action_btn.configure(image=self._icons[key])

    def _draw_pill_glass(self) -> None:
        w, h = self.pill_w, self.pill_h
        key = (w, h, self._active_rim)
        img = self._bg_cache.get(key)
        if img is not None:
            self._bg_cache.move_to_end(key)
        else:
            rim = GLASS_RIM_ACTIVE if self._active_rim else GLASS_RIM
            hi = "#B7F4FF" if self._active_rim else GLASS_RIM_TOP
            # True floating stadium pill (radius = 21px capped at h/2, invisible outer corners!)
            rad = min(PILL_RADIUS, h // 2 - 0.5)
            png = glass_icons.render_glass_pill_bg(w, h, GLASS_BG, rim, hi, radius=rad, key_hex=TRANSPARENT_KEY)
            img = tk.PhotoImage(data=png)
            self._bg_cache[key] = img
            while len(self._bg_cache) > BG_CACHE_MAX:
                self._bg_cache.popitem(last=False)
        c = self.pill_canvas
        c.delete("glass")
        c.create_image(0, 0, anchor="nw", image=img, tags="glass")
        c.itemconfigure(self._pill_win_id, width=max(80, w - 24), height=max(28, h - 10))
        c.tag_lower("glass")

    def _get_prompt_text(self) -> str:
        if self.has_placeholder:
            return ""
        return self.prompt_entry.get("1.0", "end-1c")

    def _count_display_lines(self) -> int:
        if self.has_placeholder:
            return 1
        text = self._get_prompt_text()
        if not text:
            return 1
        try:
            self.prompt_entry.update_idletasks()
            cnt = self.prompt_entry.count("1.0", "end-1c", "displaylines")
            if cnt and cnt[0] is not None:
                return max(1, int(cnt[0]) + (1 if text.endswith("\n") else 0))
        except Exception:
            pass
        return max(1, sum(max(1, (len(ln) // 60) + 1) for ln in text.split("\n")))

    def _on_text_modified(self, _e=None) -> None:
        if self.prompt_entry.edit_modified():
            self.prompt_entry.edit_modified(False)
            self.root.after_idle(self._resize_pill_to_content)

    def _compute_target_size(self) -> tuple[int, int]:
        """3-stage Dynamic Island morph using exact font pixel metrics (zero stale Tk cache!):
        1) Idle/unfocused + empty -> compact pill (250 x 44)
        2) Focused/typing -> widens smoothly centered (340 -> 520)
        3) Past max width (520) or newlines -> locks width at 520, grows downward (44 -> 200)
        """
        text = self._get_prompt_text()
        if not text:
            w = PILL_W_FOCUS if self._is_focused else PILL_W_IDLE
            return (w, PILL_H_MIN)

        f = tkfont.Font(font=self.prompt_entry.cget("font"))
        lines = text.split("\n")
        # Horizontal chrome around tk.Text: 24 (canvas inset) + 22 (close) + 7 + 50 (chip) + 4 + 28 (send) + 9 = 144px
        chrome_w = 150
        longest_px = max(f.measure(ln) for ln in lines)
        raw_w = longest_px + chrome_w
        target_w = max(PILL_W_FOCUS, min(PILL_W_MAX, ((raw_w + 19) // 20) * 20))
        if len(lines) > 1:
            target_w = PILL_W_MAX

        if target_w < PILL_W_MAX and len(lines) == 1:
            return (target_w, PILL_H_MIN)

        # Exact deterministic word-wrap line count at the final text box width (424px at max width)
        avail_w = max(120, target_w - chrome_w - 8)
        wrapped = 0
        for ln in lines:
            if not ln:
                wrapped += 1
                continue
            cur = ""
            for word in ln.split(" "):
                cand = f"{cur} {word}" if cur else word
                if f.measure(cand) <= avail_w:
                    cur = cand
                else:
                    if cur:
                        wrapped += 1
                    # Handle a single very long token wider than avail_w
                    if f.measure(word) > avail_w:
                        chunk = ""
                        for ch in word:
                            if f.measure(chunk + ch) <= avail_w:
                                chunk += ch
                            else:
                                wrapped += 1
                                chunk = ch
                        cur = chunk
                    else:
                        cur = word
            wrapped += 1

        line_h = int(f.metrics("linespace")) + 4  # matches spacing1=1 + spacing2=2 + spacing3=1
        target_h = max(PILL_H_MIN, min(PILL_H_MAX, 22 + wrapped * line_h))
        return (target_w, target_h)

    def _set_size_now(self, w: int, h: int) -> None:
        self.pill_w = max(PILL_W_IDLE - 20, w)
        self.pill_h = max(PILL_H_MIN - 2, h)
        self.pos_x = max(0, min(self.screen_w - self.pill_w, self.center_x - self.pill_w // 2))
        self.pill_canvas.configure(width=self.pill_w, height=self.pill_h)
        self._apply_pill_geometry()
        self._draw_pill_glass()

    def _animate_step(self) -> None:
        self._anim_after_id = None
        now = time.perf_counter()
        dt = min(0.032, max(0.008, now - self._anim_last_t))
        self._anim_last_t = now

        # Slightly underdamped Dynamic-Island spring (~4% soft organic overshoot!)
        k = 300.0   # stiffness
        c = 21.0    # damping (zeta ~ 0.60)

        dw = self._tgt_w - self._cur_w
        dh = self._tgt_h - self._cur_h
        aw = k * dw - c * self._vel_w
        ah = k * dh - c * self._vel_h
        self._vel_w += aw * dt
        self._vel_h += ah * dt
        self._cur_w += self._vel_w * dt
        self._cur_h += self._vel_h * dt

        settled = (
            abs(dw) < 0.6 and abs(dh) < 0.6
            and abs(self._vel_w) < 6.0 and abs(self._vel_h) < 6.0
        )
        if settled:
            self._cur_w, self._cur_h = self._tgt_w, self._tgt_h
            self._vel_w = self._vel_h = 0.0
            self._set_size_now(int(round(self._tgt_w)), int(round(self._tgt_h)))
            if self.pill_h < PILL_H_MAX:
                self.prompt_entry.yview_moveto(0.0)
            return

        # Keep visual size smooth at 60fps; cap redraw floor slightly above 0
        rw = int(round(max(float(PILL_W_IDLE - 10), self._cur_w)))
        rh = int(round(max(float(PILL_H_MIN - 2), self._cur_h)))
        self._set_size_now(rw, rh)
        if self.pill_h < PILL_H_MAX:
            self.prompt_entry.yview_moveto(0.0)
        self._anim_after_id = self.root.after(12, self._animate_step)

    def _animate_to(self, target_w: int, target_h: int) -> None:
        self._tgt_w = float(target_w)
        self._tgt_h = float(target_h)
        if abs(self._tgt_w - self._cur_w) < 0.6 and abs(self._tgt_h - self._cur_h) < 0.6:
            return
        if self._anim_after_id is None:
            self._anim_last_t = time.perf_counter()
            self._anim_after_id = self.root.after(1, self._animate_step)

    def _resize_pill_to_content(self, instant: bool = False) -> None:
        if self._resizing:
            return
        self._resizing = True
        try:
            target_w, target_h = self._compute_target_size()
            if instant:
                if self._anim_after_id is not None:
                    self.root.after_cancel(self._anim_after_id)
                    self._anim_after_id = None
                self._cur_w = self._tgt_w = float(target_w)
                self._cur_h = self._tgt_h = float(target_h)
                self._vel_w = self._vel_h = 0.0
                self._set_size_now(target_w, target_h)
                if self.pill_h < PILL_H_MAX:
                    self.prompt_entry.yview_moveto(0.0)
            else:
                self._animate_to(target_w, target_h)
        finally:
            self._resizing = False

    def _on_enter_key(self, _e) -> str:
        self._on_action_btn()
        return "break"

    def _on_shift_enter(self, _e) -> None:
        self.root.after(5, self._resize_pill_to_content)

    def _build_popover(self) -> None:
        self.pop = tk.Toplevel(self.root)
        self.pop.overrideredirect(True)
        self.pop.attributes("-topmost", True)
        self.pop.attributes("-transparentcolor", TRANSPARENT_KEY)
        self.pop.attributes("-alpha", 0.86)
        self.pop.configure(bg=TRANSPARENT_KEY)
        self.pop.withdraw()
        self.pop.protocol("WM_DELETE_WINDOW", self._hide_popover)
        self.pop.bind("<Destroy>", self._on_popover_destroy)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._pop_hwnd = 0

        # Anti-aliased SDF rounded dark-glass card (matches the floating stadium pill!)
        self._pop_bg_png = glass_icons.render_glass_pill_bg(
            POPOVER_W, POPOVER_H, GLASS_BUBBLE, GLASS_BUBBLE_RIM, GLASS_RIM_TOP,
            radius=float(POPOVER_RADIUS), key_hex=TRANSPARENT_KEY,
        )
        self._pop_bg_img = tk.PhotoImage(data=self._pop_bg_png)
        pop_canvas = tk.Canvas(self.pop, width=POPOVER_W, height=POPOVER_H, bg=TRANSPARENT_KEY, highlightthickness=0, bd=0)
        pop_canvas.pack(fill="both", expand=True)
        pop_canvas.create_image(0, 0, anchor="nw", image=self._pop_bg_img)

        inner = tk.Frame(pop_canvas, bg=GLASS_BUBBLE, bd=0)
        pop_canvas.create_window(14, 12, anchor="nw", window=inner, width=POPOVER_W - 28, height=POPOVER_H - 24)

        hdr = tk.Frame(inner, bg=GLASS_BUBBLE, height=26)
        hdr.pack(fill="x", padx=2, pady=(0, 4))
        hdr.pack_propagate(False)

        self.status_dot = tk.Canvas(hdr, width=8, height=8, bg=GLASS_BUBBLE, highlightthickness=0)
        self.status_dot.pack(side="left", padx=(2, 7))
        self._dot_id = self.status_dot.create_oval(1, 1, 7, 7, fill=FG_MUTED, outline="")

        self.status_lbl = tk.Label(
            hdr, text="Ready", fg=FG_SOFT, bg=GLASS_BUBBLE,
            font=(UI_DISPLAY_FONT, 9), anchor="w",
        )
        self.status_lbl.pack(side="left", fill="x", expand=True)

        self.meta_lbl = tk.Label(
            hdr, text="", fg=FG_MUTED, bg=GLASS_BUBBLE,
            font=(UI_FONT, 8), anchor="e",
        )
        self.meta_lbl.pack(side="left", padx=(0, 8))

        self.stop_btn = tk.Button(
            hdr, text="Stop", fg="#FFFFFF", bg=ACCENT_STOP,
            activebackground=ACCENT_STOP_HOVER, activeforeground="#FFFFFF",
            relief="flat", bd=0, highlightthickness=0,
            font=(UI_FONT, 8, "bold"), padx=9, pady=1, cursor="hand2",
            command=lambda: self._emergency_stop("Stopped"),
        )
        self._stop_btn_visible = False

        pop_x = tk.Label(
            hdr, text="×", fg=FG_MUTED, bg=GLASS_BUBBLE,
            font=(UI_FONT, 11), cursor="hand2", padx=4,
        )
        pop_x.pack(side="right")
        pop_x.bind("<Button-1>", lambda _e: self._hide_popover())
        pop_x.bind("<Enter>", lambda _e: pop_x.configure(fg=FG))
        pop_x.bind("<Leave>", lambda _e: pop_x.configure(fg=FG_MUTED))

        # Dedicated Current Step strip (always distinct from status badge & log stream)
        self.step_frame = tk.Frame(inner, bg="#202020", height=24)
        self.step_frame.pack(fill="x", padx=2, pady=(0, 6))
        self.step_frame.pack_propagate(False)
        tk.Label(
            self.step_frame, text="STEP", fg=ACCENT_CYAN, bg="#202020",
            font=(UI_FONT, 7, "bold"), padx=6,
        ).pack(side="left")
        self.step_lbl = tk.Label(
            self.step_frame, text="Ready", fg=FG_SOFT, bg="#202020",
            font=(UI_FONT, 8), anchor="w",
        )
        self.step_lbl.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self.log_text = tk.Text(
            inner, bg=GLASS_BUBBLE, fg=FG, relief="flat", bd=0,
            wrap="word", font=(UI_FONT, 8 if DEBUG_LOGS else 9), state="disabled",
            highlightthickness=0, padx=2, pady=2,
            spacing1=1 if DEBUG_LOGS else 2, spacing2=2 if DEBUG_LOGS else 3,
        )
        self.log_text.pack(fill="both", expand=True)
        self.log_text.tag_configure("think", foreground="#8F8F8F")
        self.log_text.tag_configure("action", foreground="#E8E8E8", font=(UI_FONT, 8 if DEBUG_LOGS else 9))
        self.log_text.tag_configure("ok", foreground="#FFFFFF", font=(UI_FONT, 9))
        self.log_text.tag_configure("err", foreground="#F29B9B")
        self.log_text.tag_configure("dim", foreground=FG_MUTED, font=(UI_FONT, 8))

        # Dedicated Final Answer card (packed only when a final answer is produced)
        self.answer_frame = tk.Frame(inner, bg="#1B2A22", bd=0, highlightthickness=1, highlightbackground="#2E6F52")
        self._answer_visible = False
        tk.Label(
            self.answer_frame, text="FINAL ANSWER", fg=ACCENT_GREEN, bg="#1B2A22",
            font=(UI_FONT, 7, "bold"), anchor="w", padx=8, pady=2,
        ).pack(fill="x")
        self.answer_text = tk.Text(
            self.answer_frame, bg="#1B2A22", fg="#FFFFFF", relief="flat", bd=0,
            wrap="word", font=(UI_FONT, 9), height=3, state="disabled",
            highlightthickness=0, padx=8, pady=2,
        )
        self.answer_text.pack(fill="x", expand=False, pady=(0, 4))

        # Shown ONLY for risky-action approval prompts: explicit Allow / Deny (closed/unanswered = Deny)
        self.confirm_bar = tk.Frame(inner, bg="#2A2318", height=48, highlightthickness=1, highlightbackground="#8A6418")
        self.confirm_bar.pack_propagate(False)
        self.confirm_lbl = tk.Label(
            self.confirm_bar, text="", fg=ACCENT_AMBER, bg="#2A2318",
            font=(UI_FONT, 8), anchor="w", justify="left", wraplength=340, padx=8,
        )
        self.confirm_lbl.pack(side="left", fill="x", expand=True)
        self.allow_btn = tk.Button(
            self.confirm_bar, text="Allow", fg="#0E1D15", bg=ACCENT_GREEN,
            activebackground="#4AE3AA", activeforeground="#0E1D15",
            relief="flat", bd=0, highlightthickness=0,
            font=(UI_FONT, 8, "bold"), padx=12, pady=4, cursor="hand2",
            command=self._on_allow_clicked,
        )
        self.allow_btn.pack(side="left", padx=(0, 6))
        self.deny_btn = tk.Button(
            self.confirm_bar, text="Deny", fg="#FFFFFF", bg=ACCENT_STOP,
            activebackground=ACCENT_STOP_HOVER, activeforeground="#FFFFFF",
            relief="flat", bd=0, highlightthickness=0,
            font=(UI_FONT, 8, "bold"), padx=12, pady=4, cursor="hand2",
            command=self._on_deny_clicked,
        )
        self.deny_btn.pack(side="left", padx=(0, 8))

    def _apply_pill_geometry(self) -> None:
        self.root.geometry(f"{self.pill_w}x{self.pill_h}+{self.pos_x}+{self.pos_y}")
        if self.popover_visible:
            px = max(0, min(self.screen_w - POPOVER_W, self.center_x - POPOVER_W // 2))
            self.pop.geometry(f"{POPOVER_W}x{POPOVER_H}+{px}+{self.pos_y + self.pill_h + POPOVER_GAP}")

    def _show_popover(self) -> None:
        self.popover_visible = True
        px = max(0, min(self.screen_w - POPOVER_W, self.center_x - POPOVER_W // 2))
        self.pop.geometry(f"{POPOVER_W}x{POPOVER_H}+{px}+{self.pos_y + self.pill_h + POPOVER_GAP}")
        self.pop.deiconify()
        self.pop.lift()
        if not self._pop_hwnd:
            self.pop.update_idletasks()
            self._pop_hwnd = get_top_level_hwnd(self.pop)
            set_tool_window(self._pop_hwnd)
            exclude_from_capture(self._pop_hwnd)

    def _on_popover_destroy(self, event) -> None:
        if event.widget is self.pop:
            self._deny_pending_approval("prompt closed")

    def _hide_popover(self) -> None:
        # Closing the popover while a risky-action prompt is open always means Deny.
        if self._deny_pending_approval("prompt closed"):
            self._hide_confirm_bar()
            if self.running:
                return
        if self.running:
            return
        self.popover_visible = False
        self._hide_confirm_bar()
        self.pop.withdraw()

    def _get_overlay_rect(self) -> tuple[int, int, int, int]:
        bottom = self.pos_y + self.pill_h + (POPOVER_GAP + POPOVER_H if self.popover_visible else 0)
        return (self.pos_x, self.pos_y, self.pos_x + self.pill_w, bottom)

    def _drag_start(self, event) -> None:
        self._drag_origin = (event.x_root - self.pos_x, event.y_root - self.pos_y)

    def _drag_move(self, event) -> None:
        self.pos_x = max(0, min(self.screen_w - self.pill_w, event.x_root - self._drag_origin[0]))
        self.pos_y = max(0, min(self.screen_h - self.pill_h, event.y_root - self._drag_origin[1]))
        self.center_x = self.pos_x + self.pill_w // 2
        self._apply_pill_geometry()

    def _on_focus_in(self, _e) -> None:
        self._is_focused = True
        if self.has_placeholder:
            self.has_placeholder = False
            self.prompt_entry.delete("1.0", "end")
            self.prompt_entry.configure(fg=FG)
        self._resize_pill_to_content()

    def _on_focus_out(self, _e) -> None:
        self._is_focused = False
        if not self.prompt_entry.get("1.0", "end-1c").strip():
            self.has_placeholder = True
            self.prompt_entry.delete("1.0", "end")
            self.prompt_entry.insert("1.0", PLACEHOLDER)
            self.prompt_entry.configure(fg=FG_MUTED)
        self._resize_pill_to_content()

    def _on_escape_key(self) -> None:
        if self.running:
            self._emergency_stop("Esc key")
        elif self.popover_visible:
            self._hide_popover()

    def _set_status(self, text: str, dot_color: str, meta: str = "") -> None:
        self.status_lbl.configure(text=text)
        self.status_dot.itemconfig(self._dot_id, fill=dot_color)
        if meta is not None:
            self.meta_lbl.configure(text=meta)

    def _set_step(self, text: str) -> None:
        clean = " ".join(str(text or "").split())
        if len(clean) > 78:
            clean = clean[:75] + "..."
        self._current_step_text = clean or "Ready"
        self.step_lbl.configure(text=self._current_step_text)

    def _set_final_answer(self, text: str) -> None:
        clean = str(text or "").strip()
        self._final_answer_text = clean
        self.answer_text.configure(state="normal")
        self.answer_text.delete("1.0", "end")
        if clean:
            self.answer_text.insert("1.0", clean)
            self.answer_text.see("1.0")
            if not self._answer_visible:
                self.answer_frame.pack(fill="x", side="bottom", padx=2, pady=(4, 4), before=self.log_text)
                self._answer_visible = True
        else:
            if self._answer_visible:
                self.answer_frame.pack_forget()
                self._answer_visible = False
        self.answer_text.configure(state="disabled")

    def _set_stop_btn_visible(self, visible: bool) -> None:
        if visible and not self._stop_btn_visible:
            # Place Stop right before the close × button in the header
            self.stop_btn.pack(side="right", padx=(0, 6))
            self._stop_btn_visible = True
        elif not visible and self._stop_btn_visible:
            self.stop_btn.pack_forget()
            self._stop_btn_visible = False

    def _show_confirm_bar(self, prompt_text: str) -> None:
        self.confirm_lbl.configure(text=prompt_text)
        if not self._approval_prompt_shown:
            self.confirm_bar.pack(fill="x", side="bottom", padx=2, pady=(4, 2), before=self.log_text)
            self._approval_prompt_shown = True

    def _hide_confirm_bar(self) -> None:
        if self._approval_prompt_shown:
            self.confirm_bar.pack_forget()
            self._approval_prompt_shown = False
        self.cursor_overlay.hide()

    def _on_allow_clicked(self) -> None:
        with self._approval_lock:
            rid = self._approval_active_id
        if rid:
            self._resolve_approval("once", req_id=rid)

    def _on_deny_clicked(self) -> None:
        with self._approval_lock:
            rid = self._approval_active_id
        if rid:
            self._resolve_approval("deny", req_id=rid)

    def _resolve_approval(self, choice: str, req_id: int | None = None) -> bool:
        norm = "once" if str(choice or "").strip().lower() in ("once", "allow", "allow_once", "yes", "approve") else "deny"
        with self._approval_lock:
            if not self._approval_active_id:
                return False
            if req_id is not None and req_id != self._approval_active_id:
                return False
            self._approval_choice = norm
            self.confirm_choice = "approve" if norm == "once" else "deny"
            self._approval_event.set()
            self.confirm_event.set()
        return True

    def _deny_pending_approval(self, reason: str = "closed") -> bool:
        with self._approval_lock:
            if not self._approval_active_id:
                return False
            self._approval_choice = "deny"
            self.confirm_choice = "deny"
            self._approval_event.set()
            self.confirm_event.set()
        self.ui_queue.put(("log", f"[approval] denied ({reason})\n", "dim"))
        return True

    def _request_approval(self, payload: dict, run_gen: int) -> str:
        """Fail-closed Allow/Deny gate for risky actions.

        Returns 'once' ONLY if the user explicitly clicks Allow for the active request.
        Closed popover, Stop, Esc, exception, stale run, or timeout ALWAYS returns 'deny'.
        """
        if self.cancel_event.is_set() or run_gen != self._run_gen:
            return "deny"
        desc = str(payload.get("description") or payload.get("question") or payload.get("reason") or "Risky action").strip()
        cmd = str(payload.get("command") or "").strip()
        short = " ".join(desc.split())[:72]
        prompt_text = f"Risky action: {short}"
        if cmd:
            prompt_text += f"\n{' '.join(cmd.split())[:90]}"

        with self._approval_lock:
            self._approval_seq += 1
            req_id = self._approval_seq
            self._approval_active_id = req_id
            self._approval_choice = "deny"
            self.confirm_choice = "deny"
            self._approval_event.clear()
            self.confirm_event.clear()

        self.ui_queue.put(("status", "Approval required", ACCENT_AMBER, "Allow / Deny"))
        self.ui_queue.put(("step", f"Waiting for approval: {short}"))
        self.ui_queue.put(("show_approval", prompt_text, req_id))

        timeout_s = max(0.05, float(self.approval_timeout_s))
        deadline = time.monotonic() + timeout_s
        timed_out = False
        try:
            while not self._approval_event.wait(0.05):
                if self.cancel_event.is_set() or run_gen != self._run_gen:
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    break
        except Exception:
            pass

        with self._approval_lock:
            answered = self._approval_event.is_set()
            raw_choice = self._approval_choice
            if self._approval_active_id == req_id:
                self._approval_active_id = 0
            self._approval_choice = "deny"
            self.confirm_choice = "deny"

        decision = "deny"
        if answered and not timed_out and not self.cancel_event.is_set() and run_gen == self._run_gen and raw_choice == "once":
            decision = "once"

        self.ui_queue.put(("hide_approval", req_id))
        if timed_out:
            self.ui_queue.put(("log", "[approval] denied (timed out — no answer)\n", "dim"))
        elif decision == "once":
            self.ui_queue.put(("log", f"[approval] allowed: {short}\n", "ok"))
        elif self.cancel_event.is_set():
            self.ui_queue.put(("log", "[approval] denied (cancelled)\n", "dim"))
        return decision

    def _append_log(self, text: str, tag: str = "") -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text, tag) if tag else self.log_text.insert("end", text)
        try:
            line_count = int(self.log_text.index("end-1c").split(".")[0])
            if line_count > MAX_LOG_LINES:
                self.log_text.delete("1.0", f"{line_count - MAX_LOG_LINES + 1}.0")
        except Exception:
            pass
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    # --- Background helpers ---

    @staticmethod
    def _ensure_ollama_running() -> bool:
        """Start local Ollama with tuned Skybar env vars if it is not already listening."""
        if ollama_client.is_ollama_alive():
            return True
        candidates = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
            Path(os.environ.get("ProgramFiles", "")) / "Ollama" / "ollama.exe",
        ]
        ollama_exe = next((p for p in candidates if p.is_file()), None)
        if ollama_exe is None:
            on_path = shutil.which("ollama")
            ollama_exe = Path(on_path) if on_path else None
        if ollama_exe is None:
            return False
        env = os.environ.copy()
        env.setdefault("OLLAMA_HOST", "127.0.0.1:11434")
        env.setdefault("OLLAMA_FLASH_ATTENTION", "1")
        env.setdefault("OLLAMA_KV_CACHE_TYPE", "q8_0")
        env.setdefault("OLLAMA_CONTEXT_LENGTH", "65536")
        env.setdefault("OLLAMA_KEEP_ALIVE", "15m")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
        try:
            subprocess.Popen(
                [str(ollama_exe), "serve"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                creationflags=flags,
            )
        except Exception:
            return False
        for _ in range(12):
            time.sleep(0.5)
            if ollama_client.is_ollama_alive():
                return True
        return False

    def _resolve_model_bg(self) -> None:
        self._ensure_ollama_running()
        models = ollama_client.list_models()
        if models:
            self.model = models[0]  # Prefers qwen3-vl-skybar:8b
        # Silently pre-warm qwen3.5-skybar:9b for 15m AND pre-attach persistent Hermes gateway WS
        try:
            self.hermes.warm(model="qwen3.5-skybar:9b", keep_alive="15m")
        except Exception:
            pass

    def _ensure_wu_worker(self) -> subprocess.Popen | None:
        with self._wu_lock:
            if self._wu_proc is not None and self._wu_proc.poll() is None:
                return self._wu_proc
            self._wu_ready.clear()
            if self._wu_stderr_fh is not None:
                try:
                    self._wu_stderr_fh.close()
                except Exception:
                    pass
                self._wu_stderr_fh = None
            err_fh = None
            try:
                self.sandbox_dir.mkdir(parents=True, exist_ok=True)
                err_fh = open(self.sandbox_dir / "wu_stderr.log", "w", encoding="utf-8", errors="replace")
                env = os.environ.copy()
                env["PYTHONUTF8"] = "1"
                env["ANONYMIZED_TELEMETRY"] = "false"
                env["WINDOWS_USE_TELEMETRY"] = "false"
                env["POSTHOG_DISABLED"] = "true"
                env["LITELLM_LOCAL_MODEL_COST_MAP"] = "True"
                env["OLLAMA_HOST"] = ollama_client.OLLAMA_BASE
                env["OLLAMA_KEEP_ALIVE"] = "15m"
                proc = subprocess.Popen(
                    [str(self._wu_python), "-u", str(self._wu_script)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=err_fh,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                    env=env,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                self._wu_stderr_fh = err_fh
                self._wu_proc = proc
                return proc
            except Exception:
                if err_fh is not None:
                    try:
                        err_fh.close()
                    except Exception:
                        pass
                self._wu_proc = None
                return None

    def _kill_wu_worker(self, expected_proc: subprocess.Popen | None = None) -> None:
        with self._wu_lock:
            if expected_proc is not None and self._wu_proc is not expected_proc:
                return
            proc = self._wu_proc
            err_fh = self._wu_stderr_fh
            self._wu_proc = None
            self._wu_stderr_fh = None
            self._wu_ready.clear()
        if proc is not None and proc.poll() is None:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    timeout=5,
                )
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        for stream in (getattr(proc, "stdin", None), getattr(proc, "stdout", None), err_fh):
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass

    def _write_goal_md(self, goal: str, backend: str, model: str, reasoning: str, active_url: str = "") -> Path:
        self.sandbox_dir.mkdir(parents=True, exist_ok=True)
        path = self.sandbox_dir / "GOAL.md"
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        url_line = f"- Active URL: {active_url}\n" if active_url else ""
        content = (
            f"# Active Goal\n{goal.strip()}\n\n"
            "## Run Context\n"
            f"- Started: {ts}\n"
            f"- Backend: {backend}\n"
            f"- Model: {model} (reasoning: {reasoning})\n"
            f"{url_line}\n"
            "## Progress\n"
            "- [ ] Started — re-read this file after context compaction and record milestones below.\n"
        )
        try:
            path.write_text(content, encoding="utf-8")
        except OSError:
            pass
        return path

    def _finish_goal_md(self, status: str) -> None:
        try:
            path = self.sandbox_dir / "GOAL.md"
            if path.is_file():
                with path.open("a", encoding="utf-8") as fh:
                    fh.write(f"\n## Final Status\n- {time.strftime('%H:%M:%S')} — {status}\n")
        except OSError:
            pass

    def _open_live_file(self) -> None:
        if not DEBUG_LOGS:
            return
        with self._live_log_lock:
            if self._live_log_fh is not None:
                return
            try:
                self.sandbox_dir.mkdir(parents=True, exist_ok=True)
                p = self.sandbox_dir / "skybar_live.log"
                if p.is_file() and p.stat().st_size >= LIVE_LOG_MAX_BYTES:
                    old = p.with_suffix(".log.old")
                    if old.exists():
                        old.unlink()
                    p.replace(old)
                self._live_log_fh = open(p, "a", encoding="utf-8", errors="replace", buffering=1)
            except Exception:
                self._live_log_fh = None

    def _close_live_file(self) -> None:
        with self._live_log_lock:
            fh = self._live_log_fh
            self._live_log_fh = None
        if fh is not None:
            try:
                fh.flush()
                fh.close()
            except Exception:
                pass

    def _append_live_file(self, line: str) -> None:
        if not DEBUG_LOGS:
            return
        if self._live_log_fh is None:
            self._open_live_file()
        with self._live_log_lock:
            fh = self._live_log_fh
            if fh is None:
                return
            try:
                ts = time.strftime("%H:%M:%S")
                fh.write(f"[{ts}] {line.rstrip()}\n")
            except Exception:
                pass

    @staticmethod
    def _filter_hermes_line(raw: str, state: dict, verbose: bool = False) -> tuple[str, str] | None:
        """Convert Hermes CLI output into clean pill-card lines.

        When verbose=True (DEBUG_LOGS), keeps real-time thoughts, action timings, warnings,
        errors, and session stats while still hiding decorative divider bars and Query echo.
        """
        s = raw.strip()
        if not s:
            return None
        # Horizontal divider resets answer capture
        if set(s) <= {"─", "-", "━", "="} and len(s) >= 6:
            if state["in_answer"]:
                state["in_answer"] = False
            return None
        # Skip echoed Query boilerplate block (and bracketed globals hint)
        if s.startswith(("Query:", "[browser_exec")):
            state["skip_query"] = s.startswith("Query:")
            state["in_answer"] = False
            return None
        if state.get("skip_query"):
            if s.startswith(("∴", "🌐", "☤", "📄", "🔎", "📖", "💻", "🔌")):
                state["skip_query"] = False
            else:
                return None
        # Metadata footers
        if s.startswith(("Resume this session", "hermes --resume", "Session:", "Duration:", "Messages:")):
            state["in_answer"] = False
            if verbose and s.startswith(("Session:", "Duration:", "Messages:")):
                return (f"{s}\n", "dim")
            return None
        if s.startswith("∴ Thought"):
            return (f"{s}\n", "think") if verbose else None
        if s.startswith("☤ Hermes"):
            state["in_answer"] = True
            return ("[Hermes]\n", "dim") if verbose else None
        if s.startswith("-> "):
            cleaned = s[3:].strip()
            return (f"→ {cleaned}\n", "action") if cleaned else None
        if s.startswith(("🌐 Browser ", "📄 ", "🔎 ", "📖 ", "💻 ", "🔌 ")):
            cleaned = re.sub(r"^(?:🌐\s*Browser\s+|📄\s*|🔎\s*|📖\s*|💻\s*|🔌\s*)", "", s)
            if verbose:
                return (f"→ {cleaned}\n", "action") if cleaned else None
            cleaned = re.sub(r"\s+\d+(?:\.\d+)?s$", "", cleaned).strip()
            return (f"• {cleaned}\n", "dim") if cleaned else None
        if s.startswith(("[approval required]", "[approval]", "[approval error]", "[clarify]")):
            return (f"{s}\n", "action" if "required" in s else "dim")
        if s.startswith(("[tool error]", "⚠️", "🔁", "Error:", "ERROR:", "Traceback", "SyntaxError", "RuntimeError", "ModuleNotFoundError", "TypeError", "FAIL")):
            return (f"{s}\n", "err")
        if state["in_answer"]:
            return (f"{s}\n", "ok")
        if verbose:
            return (f"{s}\n", "think")
        return None

    def _run_hermes_browser(self, goal: str, active_browser_info: tuple[str, str, int] | None = None, active_url: str = "", run_gen: int = 0, reasoning: str | None = None) -> None:
        """Delegate web/browser automation to Hermes (Chromium CDP or Zen/Firefox WebDriver BiDi MCP)."""
        model = "qwen3.5-skybar:9b"
        t_start = time.perf_counter()
        final_status = "Done"
        final_dot = ACCENT_GREEN
        filter_state = {"in_answer": False, "skip_query": False}
        steps = 0
        answer_lines: list[str] = []
        last_plain_lines: list[str] = []
        reasoning = reasoning if reasoning is not None else self.reasoning_level
        ab_key = active_browser_info[0] if active_browser_info else None
        ab_hint = f"{_BROWSER_LABELS.get(ab_key, ab_key)} — {active_browser_info[1][:100]}" if active_browser_info else ""
        browser_engine = classify_browser_engine(goal, active_browser=ab_key)
        route_label = {
            "chromium": "hermes-browser",
            "firefox": "hermes-firefox",
            "both": "hermes-dual-browser",
        }[browser_engine]
        try:
            if self.cancel_event.is_set() or run_gen != self._run_gen:
                final_status, final_dot = "Stopped", "#C08080"
                return
            self.ui_queue.put(("status", "Working…", FG_MUTED, f"{reasoning} · 0s" if DEBUG_LOGS else ""))
            if DEBUG_LOGS:
                self._append_live_file(f"=== RUN [{route_label}] {model} reasoning={reasoning} screen={ab_hint or 'none'} url={active_url or 'none'} :: {goal} ===")
                self.ui_queue.put(("log", f"[route] {route_label} · {model} · think={reasoning}\n", "dim"))
                if ab_hint:
                    self.ui_queue.put(("log", f"[screen] {ab_hint}\n", "dim"))
                if active_url:
                    self.ui_queue.put(("log", f"[url] {active_url}\n", "dim"))

            def on_line(line: str) -> None:
                nonlocal steps
                if run_gen != self._run_gen:
                    return
                self._append_live_file(line)
                parsed = self._filter_hermes_line(line, filter_state, verbose=DEBUG_LOGS)
                if parsed is not None:
                    txt, tag = parsed
                    self.ui_queue.put(("log", txt, tag))
                    if tag == "ok":
                        answer_lines.append(txt.strip())
                    elif (DEBUG_LOGS and tag == "action" and not txt.startswith("[approval")) or (not DEBUG_LOGS and tag == "dim"):
                        steps += 1
                        short = txt.lstrip("•→ ").strip()[:48]
                        elapsed = f"{time.perf_counter()-t_start:.0f}s"
                        meta = f"s{steps} · {elapsed}" if DEBUG_LOGS else elapsed
                        self.ui_queue.put(("status", short or "Working…", FG_MUTED, meta))
                        self.ui_queue.put(("step", f"Step {steps}: {short}"))
                        last_plain_lines.clear()
                    elif tag == "think":
                        clean_ln = txt.strip()
                        if clean_ln and not clean_ln.startswith(("∴", "[")):
                            last_plain_lines.append(clean_ln)

            rc = self.hermes.run(
                prompt=goal,
                model=model,
                sandbox_dir=self.sandbox_dir,
                driver_mode=False,
                cancel_event=self.cancel_event,
                on_line=on_line,
                reasoning=reasoning,
                browser_engine=browser_engine,
                active_browser=ab_hint,
                active_url=active_url,
                reset_session=True,
                on_approval=lambda payload: self._request_approval(payload, run_gen=run_gen),
            )
            total_s = time.perf_counter() - t_start
            if self.cancel_event.is_set() or rc == -1:
                final_status, final_dot = "Stopped", "#C08080"
                self.ui_queue.put(("step", "Stopped"))
                if DEBUG_LOGS:
                    why = self._stop_reason or "cancelled"
                    self.ui_queue.put(("log", f"[stopped: {why}] rc={rc} after {total_s:.1f}s\n", "dim"))
            elif rc == 0:
                ans = "\n".join(answer_lines or last_plain_lines).strip()
                if ans:
                    self.ui_queue.put(("answer", ans))
                self.ui_queue.put(("step", f"Completed in {steps} step(s)" if steps else "Completed"))
                self.ui_queue.put(("status", "Done", ACCENT_GREEN, f"{total_s:.1f}s"))
            else:
                final_status, final_dot = "Failed", ACCENT_RED
                self.ui_queue.put(("step", f"Failed (rc={rc})"))
                if DEBUG_LOGS:
                    self.ui_queue.put(("log", f"[exit] rc={rc} after {total_s:.1f}s\n", "err"))
            if run_gen == self._run_gen:
                self._append_live_file(f"=== END [{route_label}] rc={rc} total={total_s:.2f}s steps={steps} ===")
            self.audit.write({
                "engine": route_label, "model": model, "browser": ab_key or browser_engine,
                "rc": rc, "total_s": round(total_s, 2), "steps": steps, "goal": goal,
            })
        except Exception as exc:
            if run_gen == self._run_gen:
                self.ui_queue.put(("log", f"{exc}\n", "err"))
                self._append_live_file(f"EXCEPTION: {exc}")
            final_status, final_dot = "Error", ACCENT_RED
        finally:
            if run_gen == self._run_gen:
                self._close_live_file()
                self._finish_goal_md(f"{final_status} ({time.perf_counter()-t_start:.1f}s)")
            self.ui_queue.put(("finished", final_status, final_dot, run_gen))

    def _run_windows_use(self, goal: str, active_browser_info: tuple[str, str, int] | None = None, active_url: str = "", run_gen: int = 0, reasoning: str | None = None) -> None:
        """Delegate native Windows desktop tasks to windows-use 0.8.1 (UIA + Set-of-Mark + LoopGuard)."""
        final_status = "Done"
        final_dot = ACCENT_GREEN
        model = "qwen3.5-skybar:9b"
        t_start = time.perf_counter()
        reasoning = reasoning if reasoning is not None else self.reasoning_level
        ab_key = active_browser_info[0] if active_browser_info else None
        ab_hint = f"{_BROWSER_LABELS.get(ab_key, ab_key)} — {active_browser_info[1][:100]}" if active_browser_info else ""
        try:
            if self.cancel_event.is_set() or run_gen != self._run_gen:
                final_status, final_dot = "Stopped", "#C08080"
                return
            starting_fresh = not self._wu_ready.is_set()
            self.ui_queue.put(("status", "Starting desktop agent…" if starting_fresh else "Working…", FG_MUTED, f"desktop · {reasoning}" if DEBUG_LOGS else ""))
            if DEBUG_LOGS:
                self._append_live_file(f"=== RUN [windows-use] {model} reasoning={reasoning} screen={ab_hint or 'none'} url={active_url or 'none'} :: {goal} ===")
                self.ui_queue.put(("log", f"[route] windows-use · {model} · think={reasoning}\n", "dim"))
                if ab_hint:
                    self.ui_queue.put(("log", f"[screen] {ab_hint}\n", "dim"))
                if active_url:
                    self.ui_queue.put(("log", f"[url] {active_url}\n", "dim"))
                if starting_fresh:
                    self.ui_queue.put(("log", "[wu] cold-starting .venv-wu worker (~35s once)...\n", "dim"))
            proc = self._ensure_wu_worker()
            if proc is None or proc.stdin is None or proc.stdout is None:
                raise RuntimeError("Could not start desktop agent (.venv-wu).")

            # Send task immediately; worker runs it right after its one-time cold import finishes
            req = {
                "cmd": "run",
                "task": goal,
                "model": model,
                "max_steps": DEFAULT_MAX_STEPS,
                "use_vision": True,
                "use_annotation": True,
                "mode": "flash",
                "num_ctx": 65536,
                "reasoning": reasoning,
                "goal_file": str(self.sandbox_dir / "GOAL.md"),
                "active_browser": ab_hint,
                "active_url": active_url,
            }
            payload = json.dumps(req, ensure_ascii=False) + "\n"
            try:
                proc.stdin.write(payload)
                proc.stdin.flush()
            except (BrokenPipeError, ValueError, OSError):
                if self.cancel_event.is_set() or run_gen != self._run_gen:
                    final_status, final_dot = "Stopped", "#C08080"
                    return
                # Restart dead warm worker once automatically
                self._kill_wu_worker(expected_proc=proc)
                proc = self._ensure_wu_worker()
                if proc is None or proc.stdin is None or proc.stdout is None:
                    raise RuntimeError("Could not restart desktop agent (.venv-wu).")
                proc.stdin.write(payload)
                proc.stdin.flush()

            step_t = time.perf_counter()
            while True:
                if self.cancel_event.is_set() or run_gen != self._run_gen:
                    self._kill_wu_worker(expected_proc=proc)
                    final_status, final_dot = "Stopped", "#C08080"
                    if DEBUG_LOGS and run_gen == self._run_gen:
                        self.ui_queue.put(("log", f"[stopped] after {time.perf_counter()-t_start:.1f}s\n", "dim"))
                    break
                try:
                    line = proc.stdout.readline()
                except (ValueError, OSError):
                    if self.cancel_event.is_set() or run_gen != self._run_gen:
                        final_status, final_dot = "Stopped", "#C08080"
                        break
                    raise
                if not line:
                    if self.cancel_event.is_set() or run_gen != self._run_gen:
                        final_status, final_dot = "Stopped", "#C08080"
                    else:
                        final_status, final_dot = "Failed", ACCENT_RED
                        self.ui_queue.put(("log", "Desktop agent exited unexpectedly.\n", "err"))
                    break
                line = line.strip()
                if not line:
                    continue
                self._append_live_file(line)
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                etype = ev.get("type")
                if etype == "ready":
                    self._wu_ready.set()
                    self.ui_queue.put(("status", "Working…", FG_MUTED, f"{time.perf_counter()-t_start:.0f}s" if DEBUG_LOGS else ""))
                    if DEBUG_LOGS:
                        self.ui_queue.put(("log", f"[wu] ready ({time.perf_counter()-t_start:.1f}s)\n", "dim"))
                elif etype == "thought":
                    st = int(ev.get("step", 0)) + 1
                    txt = str(ev.get("text", "")).strip()
                    self.ui_queue.put(("status", "Working…", FG_MUTED, f"s{st} · {time.perf_counter()-t_start:.0f}s" if DEBUG_LOGS else f"{time.perf_counter()-t_start:.0f}s"))
                    if DEBUG_LOGS and txt:
                        self.ui_queue.put(("log", f"∴ {txt}\n", "think"))
                elif etype == "tool_call":
                    st = int(ev.get("step", 0)) + 1
                    tool = str(ev.get("tool", ""))
                    params = ev.get("params") or {}
                    dt = time.perf_counter() - step_t
                    step_t = time.perf_counter()
                    label = _format_wu_tool_call(tool, params)
                    if DEBUG_LOGS:
                        p_str = ", ".join(f"{k}={v!r}" for k, v in params.items())
                        if len(p_str) > 120:
                            p_str = p_str[:117] + "..."
                        self.ui_queue.put(("status", (label or tool)[:34], FG_MUTED, f"s{st} · {time.perf_counter()-t_start:.0f}s"))
                        self.ui_queue.put(("step", f"Step {st}: {label or tool}"))
                        self.ui_queue.put(("log", f"→ {tool}({p_str})  ({dt:.1f}s)\n", "action"))
                    elif label:
                        self.ui_queue.put(("status", label[:34], FG_MUTED, f"{time.perf_counter()-t_start:.0f}s"))
                        self.ui_queue.put(("step", f"Step {st}: {label}"))
                        self.ui_queue.put(("log", f"• {label}\n", "dim"))
                    self.audit.write({
                        "engine": "windows-use", "model": model, "step": st,
                        "step_s": round(dt, 2), "goal": goal,
                        "tool": tool, "params": params,
                    })
                elif etype == "tool_result":
                    ok = bool(ev.get("ok", True))
                    msg = str(ev.get("content", "")).strip().replace("\n", " ")
                    if DEBUG_LOGS:
                        if len(msg) > 180:
                            msg = msg[:177] + "..."
                        if msg:
                            self.ui_queue.put(("log", f"{'✓' if ok else '✗'} {msg}\n", "dim" if ok else "err"))
                    elif not ok:
                        if len(msg) > 120:
                            msg = msg[:117] + "..."
                        if msg:
                            self.ui_queue.put(("log", f"⚠ {msg}\n", "err"))
                elif etype == "step_metrics":
                    st = int(ev.get("step", 0))
                    cap_ms = round(float(ev.get("capture_s", 0.0)) * 1000.0)
                    ptok = int(ev.get("prompt_tokens", 0))
                    etok = int(ev.get("eval_tokens", 0))
                    load_ms = round(float(ev.get("load_s", 0.0)) * 1000.0)
                    peval_ms = round(float(ev.get("prompt_eval_s", 0.0)) * 1000.0)
                    gen_ms = round(float(ev.get("eval_s", 0.0)) * 1000.0)
                    line_m = f"[metrics s{st}] cap={cap_ms}ms | ptok={ptok} | load={load_ms}ms | peval={peval_ms}ms | gen={gen_ms}ms ({etok} tok)\n"
                    self.ui_queue.put(("log", line_m, "dim"))
                    self.audit.write({
                        "engine": "windows-use", "event": "step_metrics", "model": model,
                        "step": st, "capture_s": ev.get("capture_s", 0.0),
                        "prompt_tokens": ptok, "eval_tokens": etok,
                        "load_s": ev.get("load_s", 0.0),
                        "prompt_eval_s": ev.get("prompt_eval_s", 0.0),
                        "eval_s": ev.get("eval_s", 0.0),
                        "goal": goal,
                    })
                elif etype == "loop_stop":
                    cnt = int(ev.get("count", 2))
                    why = str(ev.get("reason", "")).strip()
                    msg = f"Stopped: loop detection fired {cnt}x — {why}"
                    self.ui_queue.put(("log", f"⚠ {msg}\n", "err"))
                    self.ui_queue.put(("step", f"Stopped (loop detected {cnt}x)"))
                    self.ui_queue.put(("answer", msg))
                elif etype == "error":
                    err_txt = str(ev.get("error", "")).strip()
                    if err_txt:
                        self.ui_queue.put(("log", f"⚠ {err_txt[:220 if DEBUG_LOGS else 160]}\n", "err"))
                elif etype == "finished":
                    ok = bool(ev.get("ok"))
                    loop_stopped = bool(ev.get("loop_stopped"))
                    total_s = time.perf_counter() - t_start
                    if self.cancel_event.is_set():
                        final_status, final_dot = "Stopped", "#C08080"
                    elif loop_stopped:
                        err = str(ev.get("error") or "Stopped: loop detection fired twice.").strip()
                        self.ui_queue.put(("log", f"{err[:300 if DEBUG_LOGS else 240]}\n", "err"))
                        self.ui_queue.put(("step", "Stopped (loop detected twice)"))
                        self.ui_queue.put(("answer", err))
                        final_status, final_dot = "Stopped (loop)", ACCENT_AMBER
                    elif ok:
                        content = str(ev.get("content") or "Done.").strip()
                        self.ui_queue.put(("log", f"{content}\n", "ok"))
                        self.ui_queue.put(("answer", content))
                        self.ui_queue.put(("step", "Completed"))
                        final_status, final_dot = "Done", ACCENT_GREEN
                        self.ui_queue.put(("status", "Done", ACCENT_GREEN, f"{total_s:.1f}s"))
                    else:
                        err = str(ev.get("error") or "Failed.").strip()
                        self.ui_queue.put(("log", f"{err[:300 if DEBUG_LOGS else 240]}\n", "err"))
                        final_status, final_dot = "Failed", ACCENT_RED
                    self._append_live_file(f"=== END [windows-use] ok={ok} total={total_s:.2f}s ===")
                    self.audit.write({
                        "engine": "windows-use", "model": model, "ok": ok,
                        "total_s": round(total_s, 2), "goal": goal,
                        "result": ev.get("content") or ev.get("error") or "",
                    })
                    break
        except Exception as exc:
            if run_gen == self._run_gen:
                self.ui_queue.put(("log", f"{exc}\n", "err"))
                self._append_live_file(f"EXCEPTION: {exc}")
            final_status, final_dot = "Error", ACCENT_RED
        finally:
            if run_gen == self._run_gen:
                self._close_live_file()
                self._finish_goal_md(f"{final_status} ({time.perf_counter()-t_start:.1f}s)")
            self.ui_queue.put(("finished", final_status, final_dot, run_gen))

    def _drain_queue(self) -> None:
        try:
            while True:
                item = self.ui_queue.get_nowait()
                kind = item[0]
                if kind == "log":
                    self._append_log(item[1], item[2])
                elif kind == "status":
                    self._set_status(item[1], item[2], item[3] if len(item) > 3 else None)
                elif kind == "step":
                    self._set_step(item[1])
                elif kind == "answer":
                    self._set_final_answer(item[1])
                elif kind == "target":
                    self.cursor_overlay.show_target(item[1], item[2], item[3])
                elif kind == "hide_target":
                    self.cursor_overlay.hide()
                    self.root.update_idletasks()
                    self.hide_ack_event.set()
                elif kind == "hide_for_click":
                    if self.popover_visible:
                        self.pop.withdraw()
                    self.root.withdraw()
                    self.root.update_idletasks()
                    self.overlay_ack_event.set()
                elif kind == "restore_after_click":
                    self.root.deiconify()
                    self.root.lift()
                    if self.popover_visible:
                        self.pop.deiconify()
                        self.pop.lift()
                    self.root.update_idletasks()
                elif kind == "show_approval":
                    req_id = item[2] if len(item) > 2 else 0
                    with self._approval_lock:
                        still_active = (self._approval_active_id == req_id) and bool(req_id)
                    if still_active and self.running and not self.cancel_event.is_set():
                        self._show_confirm_bar(item[1])
                elif kind == "hide_approval":
                    self._hide_confirm_bar()
                elif kind == "show_confirm":
                    self._show_confirm_bar(item[1])
                elif kind == "hide_confirm":
                    self._hide_confirm_bar()
                elif kind == "finished":
                    ev_gen = item[3] if len(item) > 3 else self._run_gen
                    if ev_gen == self._run_gen:
                        self._finish_ui(item[1], item[2])
        except queue.Empty:
            pass
        self._drain_after_id = self.root.after(35, self._drain_queue)

    def _stop_active_backend(self) -> None:
        backend = self._active_backend
        if backend == "hermes":
            threading.Thread(target=self.hermes.stop, daemon=True).start()
        elif backend == "windows-use":
            proc = self._wu_proc
            threading.Thread(target=self._kill_wu_worker, args=(proc,), daemon=True).start()

    def _start_failsafe_watcher(self) -> None:
        def watch() -> None:
            corner_ticks = 0
            while True:
                time.sleep(0.05)
                if not self.running or self.cancel_event.is_set():
                    corner_ticks = 0
                    continue
                if is_escape_pressed():
                    corner_ticks = 0
                    self._emergency_stop("Esc key")
                else:
                    cx, cy = get_cursor_pos()
                    if is_corner_failsafe(cx, cy):
                        corner_ticks += 1
                        if corner_ticks >= CORNER_FAILSAFE_TICKS:
                            corner_ticks = 0
                            self._emergency_stop("top-left (0,0) failsafe")
                    else:
                        corner_ticks = 0

        threading.Thread(target=watch, daemon=True).start()

    # --- Run / stop ---

    def _dispatch_run(self, goal: str, run_gen: int, excl: set[int], reasoning: str | None = None) -> None:
        """Detect active browser, live URL, and route off the Tk UI thread so submit is instant."""
        reasoning = reasoning if reasoning is not None else self.reasoning_level
        try:
            ab_info = detect_active_browser(exclude_hwnds=excl)
            active_url = uia_bridge.read_browser_url_uia(ab_info[2]) if (ab_info and ab_info[2]) else ""
            ab_key = ab_info[0] if ab_info else None
            g_running_key, g_has_marionette = gecko_process_state(ab_key if ab_key in _GECKO_KEYS else None)
            gecko_running = bool(g_running_key)
            gecko_bidi_live = bool(g_running_key and g_has_marionette)
            if ab_info is None and g_running_key:
                ab_info = (g_running_key, "already open window", 0)
                ab_key = g_running_key
            if self.cancel_event.is_set() or run_gen != self._run_gen:
                self.ui_queue.put(("finished", "Stopped", "#C08080", run_gen))
                return
            backend = classify_backend(
                goal,
                has_hermes=self._use_hermes_browser,
                has_wu=self._use_wu,
                active_browser=ab_key,
                gecko_bidi_live=gecko_bidi_live,
                gecko_running=gecko_running,
            )
            self._active_backend = backend
            self._write_goal_md(goal, backend, "qwen3.5-skybar:9b", reasoning, active_url=active_url)
            if not ollama_client.is_ollama_alive():
                self.ui_queue.put(("status", "Starting local Ollama…", FG_MUTED, ""))
                self._ensure_ollama_running()
            if self.cancel_event.is_set() or run_gen != self._run_gen:
                self.ui_queue.put(("finished", "Stopped", "#C08080", run_gen))
                return
        except Exception as exc:
            if run_gen == self._run_gen:
                self.ui_queue.put(("log", f"{exc}\n", "err"))
            self.ui_queue.put(("finished", "Error", ACCENT_RED, run_gen))
            return
        if backend == "hermes":
            self._run_hermes_browser(goal, ab_info, active_url, run_gen, reasoning=reasoning)
        elif backend == "windows-use":
            self._run_windows_use(goal, ab_info, active_url, run_gen, reasoning=reasoning)
        else:
            self._run_driver_loop(goal, run_gen)

    def _on_action_btn(self) -> None:
        if self.running:
            self._emergency_stop("Stopped")
            return
        goal = self._get_prompt_text().strip()
        if not goal:
            self.prompt_entry.focus_set()
            return

        self._run_gen += 1
        run_gen = self._run_gen
        reasoning = self.reasoning_level
        self.running = True
        self._stop_reason = ""
        self.cancel_event.clear()
        self.confirm_event.clear()
        self._active_rim = True
        self._draw_pill_glass()
        self._draw_action_btn()
        self._clear_log()
        self._set_final_answer("")
        self._set_step("Starting…")
        self._set_stop_btn_visible(True)
        self._show_popover()
        self._set_status("Working…", FG_MUTED, "")

        excl = {self._hwnd, self._pop_hwnd, getattr(self.cursor_overlay, "_hwnd", 0)}
        threading.Thread(target=self._dispatch_run, args=(goal, run_gen, excl, reasoning), daemon=True).start()

    def _resolve_confirm(self, choice: str) -> None:
        self._resolve_approval(choice)

    def _emergency_stop(self, reason: str) -> None:
        if not self.running:
            return
        self._stop_reason = reason
        self.cancel_event.set()
        self._deny_pending_approval(reason)
        self._stop_active_backend()

    def _finish_ui(self, status_text: str, dot_color: str) -> None:
        self.running = False
        self._active_backend = ""
        self._stop_reason = ""
        self._deny_pending_approval("run finished")
        self._hide_confirm_bar()
        self._set_stop_btn_visible(False)
        self._active_rim = False
        self._draw_pill_glass()
        self._draw_action_btn()
        self._set_status(status_text, dot_color)
        gc.collect()

    def _on_close(self) -> None:
        self.cancel_event.set()
        self._deny_pending_approval("app closed")
        for attr in ("_anim_after_id", "_drain_after_id"):
            aid = getattr(self, attr, None)
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
                setattr(self, attr, None)
        self._close_live_file()
        self.hermes.close()
        self._kill_wu_worker()
        self.cursor_overlay.win.destroy()
        self.pop.destroy()
        self.root.destroy()

    # --- Autonomous DRIVER screen loop (Balanced sweet spot) ---

    def _run_driver_loop(self, goal: str, run_gen: int = 0) -> None:
        model = self.model
        if model not in self._thinking_cache:
            self._thinking_cache[model] = ollama_client.model_supports_thinking(model)
        prof_cfg = ollama_client.PROFILES[DEFAULT_PROFILE]
        use_thinking = bool(prof_cfg["think"] and self._thinking_cache[model])
        cap_width = int(prof_cfg["max_width"])

        history: list[str] = []
        loop_guard = LoopGuard(max_consecutive_stalls=4)
        preferred_browser = goal.lower()
        is_multistep_goal = bool(re.search(r"\b(and|then|once|after|msg|message|send|reply|dm|search)\b", goal, re.IGNORECASE))
        last_clicked_search = False
        final_status = "Done"
        final_dot = ACCENT_GREEN

        # Instant zero-LLM fast path for simple "open/launch/start <app>" or exact 1-word app names
        clean_goal = goal.strip(" .!?")
        m_open = re.match(r"^(?:open|launch|start)\s+(.+?)(?:\s+(?:and|then)\s+.+)?$", clean_goal, re.IGNORECASE)
        has_followup = bool(re.search(r"\s+(?:and|then)\s+", clean_goal, re.IGNORECASE))
        app_query = m_open.group(1).strip(" .!?") if m_open else (clean_goal if len(clean_goal.split()) <= 2 and clean_goal.lower() in {"zen", "brave", "chrome", "telegram", "vscode", "notepad", "calc", "calculator", "explorer", "file explorer", "cmd", "powershell", "terminal", "settings", "spotify", "discord"} else "")
        if app_query and find_app_shortcut(app_query):
            self.ui_queue.put(("status", f"Launching {app_query}…", ACCENT_CYAN, "Fast launch"))
            launch_msg = open_app(app_query)
            self.ui_queue.put(("log", f"✓ {launch_msg}\n", "ok"))
            self.audit.write({
                "mode": MODE_DRIVER, "profile": "FastLaunch", "model": "direct",
                "step": 0, "goal": goal, "action": {"action": "open_app", "name": app_query},
                "decision": "auto", "result": launch_msg,
            })
            if not has_followup and launch_msg.startswith("Launched "):
                self.ui_queue.put(("finished", "Done", ACCENT_GREEN, run_gen))
                return
            history.append(f"Step 0: {launch_msg} (verify on current screenshot)")

        try:
            for step in range(1, DEFAULT_MAX_STEPS + 1):
                if self.cancel_event.is_set():
                    final_status, final_dot = "Stopped", ACCENT_RED
                    break

                self.ui_queue.put(("status", "Thinking…", ACCENT_CYAN, f"Step {step}/{DEFAULT_MAX_STEPS}"))
                self.ui_queue.put(("step", f"Step {step}/{DEFAULT_MAX_STEPS}: Observing screen"))
                self.ui_queue.put(("hide_confirm",))

                t_step = time.perf_counter()
                png_bytes, fp_before, orig_w, orig_h, _dw, _dh = capture_screen_frame(max_width=cap_width)
                excl = {self._hwnd, self._pop_hwnd, getattr(self.cursor_overlay, "_hwnd", 0)}
                uia_elems, uia_text = uia_bridge.snapshot_foreground(orig_w, orig_h, exclude_hwnds=excl)

                thinking_text, content_text, stats = ollama_client.stream_vision_step(
                    model=model,
                    goal=goal,
                    png_bytes=png_bytes,
                    history_lines=history,
                    use_thinking=use_thinking,
                    cancel_event=self.cancel_event,
                    on_thinking=lambda tok: self.ui_queue.put(("log", tok, "think")),
                    on_content=lambda _tok: None,
                    profile=DEFAULT_PROFILE,
                    ui_elements_text=uia_text,
                )
                step_s = time.perf_counter() - t_step
                if thinking_text.strip():
                    self.ui_queue.put(("log", "\n", "think"))

                if self.cancel_event.is_set():
                    final_status, final_dot = "Stopped", ACCENT_RED
                    break

                action = ollama_client.parse_action_json(content_text)
                if not action:
                    self.ui_queue.put(("log", f"Parse error: {content_text}\n", "err"))
                    final_status, final_dot = "Parse error", ACCENT_RED
                    break
                uia_bridge.resolve_element_action(action, uia_elems)

                # Single-model hybrid fast + reasoning (zero 20s VRAM swap on 12 GB laptops!):
                #   1. Normal turns run fast on qwen3-vl-skybar:8b (~1.1-1.5s + 0px UIA!)
                #   2. Escalated turns run a focused 3-check reasoning prompt on the SAME loaded GPU model (~1.6-2.5s).
                def _escalate_reason(why: str, extra_note: str) -> tuple[dict | None, float]:
                    self.ui_queue.put(("status", "Reasoning…", ACCENT_AMBER, why))
                    self.ui_queue.put(("log", f"⚡ Reasoning check ({why})…\n", "dim"))
                    t_r = time.perf_counter()
                    r_hist = history + [extra_note]
                    _rt, r_ct, _rs = ollama_client.stream_vision_step(
                        model=model,
                        goal=goal,
                        png_bytes=png_bytes,
                        history_lines=r_hist,
                        use_thinking=False,
                        cancel_event=self.cancel_event,
                        on_thinking=lambda _s: None,
                        on_content=lambda _s: None,
                        profile="Bal",
                        ui_elements_text=uia_text,
                    )
                    r_act = ollama_client.parse_action_json(r_ct)
                    if r_act:
                        uia_bridge.resolve_element_action(r_act, uia_elems)
                    return r_act, time.perf_counter() - t_r

                # Universal loop-breaker: if action is already proven stalled / ping-ponging, escalate to reasoning ONCE
                blocked, block_reason = loop_guard.is_blocked(action, orig_w, orig_h)
                if blocked:
                    self.ui_queue.put(("log", f"↻ Loop guard: {block_reason}\n", "dim"))
                    retry_act, r_s = _escalate_reason("loop guard", f"BLOCKED (DO NOT REPEAT): {block_reason}")
                    step_s += r_s
                    if retry_act:
                        action = retry_act
                        still_blocked, _ = loop_guard.is_blocked(action, orig_w, orig_h)
                        if still_blocked:
                            self.ui_queue.put(("log", "Loop guard halted repeated stalling action.\n", "err"))
                            final_status, final_dot = "Stopped (loop guard)", ACCENT_AMBER
                            break

                # Hybrid guard: if fast model tries to type a full message into Search OR claim premature done,
                # escalate that single turn for careful header + Search-vs-Message reasoning (same GPU model, ~1.8s!).
                a_kind_chk = str(action.get("action", "")).lower()
                if not blocked:
                    if last_clicked_search and a_kind_chk == "type":
                        txt_l = str(action.get("text", "")).lower()
                        if len(txt_l.split()) >= 3 or action.get("press_enter"):
                            r_act, r_s = _escalate_reason(
                                "search vs message",
                                "WARNING: You just clicked the SEARCH box! Type ONLY the short contact/query name (NOT the message text) and set press_enter=false, OR click the matching DM result first.",
                            )
                            step_s += r_s
                            if r_act:
                                action = r_act
                    elif a_kind_chk == "done" and is_multistep_goal and last_clicked_search:
                        r_act, r_s = _escalate_reason(
                            "verify done",
                            "WARNING: Do NOT return done yet! Check the screenshot and UI Elements header to verify ALL parts of the goal (correct chat opened AND message actually visible in chat).",
                        )
                        step_s += r_s
                        if r_act:
                            action = r_act

                kind = str(action.get("action", "")).lower()
                if kind in POINTER_ACTIONS and action.get("id") is not None and not action.get("_uia_exact") and "bbox_2d" not in action and "x" not in action:
                    self.ui_queue.put(("log", f"Skipped invalid UIA id {action.get('id')}\n", "err"))
                    history.append(f"Step {step}: INVALID UIA id {action.get('id')} — pick an id from the list or use bbox_2d")
                    continue
                if kind == "done":
                    summary = str(action.get("summary") or "Done.")
                    self.ui_queue.put(("log", f"{summary}\n", "ok"))
                    self.ui_queue.put(("answer", summary))
                    self.ui_queue.put(("step", "Completed"))
                    self.ui_queue.put(("status", "Done", ACCENT_GREEN, f"{step_s:.1f}s"))
                    self.audit.write({
                        "mode": MODE_DRIVER, "profile": DEFAULT_PROFILE, "model": model,
                        "step": step, "step_s": round(step_s, 2),
                        "eval_tokens": stats.get("eval_tokens", 0),
                        "goal": goal, "action": action, "decision": "done",
                    })
                    break

                summary = format_action_summary(action, orig_w, orig_h)
                thought_line = str(action.get("thought", "")).strip()
                reason = str(action.get("reason", ""))
                if thought_line:
                    self.ui_queue.put(("log", f"{thought_line}\n", "think"))
                self.ui_queue.put(("step", f"Step {step}: {summary[:56]}"))
                self.ui_queue.put((
                    "log",
                    f"→ {summary}" + (f" · {reason}" if reason else "") + f"  ({step_s:.1f}s)\n",
                    "action",
                ))

                # Do NOT block clicks that land behind the invisible-to-screenshots overlay;
                # instead, temporarily step Skybar out of the way so the click hits the real app!
                verdict = check_action_safety(
                    action, MODE_DRIVER, orig_w, orig_h, overlay_rect=None, goal=goal
                )
                if not verdict.allowed:
                    self.ui_queue.put(("log", f"Blocked: {verdict.reason}\n", "err"))
                    history.append(f"Step {step}: BLOCKED {format_history_action(action)}")
                    continue

                overlaps_overlay = False
                if kind in POINTER_ACTIONS:
                    tx, ty = norm_to_px(action.get("x", 500), action.get("y", 500), orig_w, orig_h)
                    ox1, oy1, ox2, oy2 = self._get_overlay_rect()
                    overlaps_overlay = (ox1 <= tx <= ox2 and oy1 <= ty <= oy2)
                    if kind == "drag":
                        tx2, ty2 = norm_to_px(action.get("x2", 500), action.get("y2", 500), orig_w, orig_h)
                        overlaps_overlay = overlaps_overlay or (ox1 <= tx2 <= ox2 and oy1 <= ty2 <= oy2)
                    self.ui_queue.put(("target", tx, ty, FG))

                if verdict.needs_confirm:
                    # Explicit Allow / Deny gate — closed, Esc, Stop, or timeout always means Deny.
                    self.ui_queue.put(("log", f"⚠ {verdict.reason} — waiting for Allow/Deny\n", "action"))
                    approval = self._request_approval({"description": verdict.reason}, run_gen=run_gen)
                    if self.cancel_event.is_set():
                        final_status, final_dot = "Stopped", ACCENT_RED
                        break
                    if approval != "once":
                        self.ui_queue.put(("log", f"Denied: {summary}\n", "dim"))
                        history.append(f"Step {step}: DENIED {summary}")
                        continue
                    self.ui_queue.put(("log", "✓ Allowed by user\n", "ok"))
                    decision = "approved"
                else:
                    self.ui_queue.put(("status", "Acting…", ACCENT_AMBER, f"{step_s:.1f}s · Esc stops"))
                    deadline = time.monotonic() + DRIVER_COUNTDOWN_SECONDS
                    while time.monotonic() < deadline:
                        if self.cancel_event.is_set():
                            break
                        time.sleep(0.04)
                    if self.cancel_event.is_set():
                        final_status, final_dot = "Stopped", ACCENT_RED
                        break
                    decision = "auto"

                self.hide_ack_event.clear()
                self.ui_queue.put(("hide_target",))
                self.hide_ack_event.wait(0.25)
                if overlaps_overlay:
                    # Step Skybar aside briefly so clicks hit search bars / tabs behind the overlay
                    self.overlay_ack_event.clear()
                    self.ui_queue.put(("hide_for_click",))
                    self.overlay_ack_event.wait(0.25)
                    time.sleep(0.04)
                else:
                    time.sleep(0.03)
                if kind in ("type", "hotkey"):
                    # Ensure real app behind Skybar has focus (not Skybar itself!) before injecting keys
                    t_hwnd = uia_bridge.find_target_hwnd(excl)
                    if t_hwnd:
                        uia_bridge.focus_hwnd(t_hwnd)
                        time.sleep(0.05)
                try:
                    result_msg = execute_action(action, orig_w, orig_h, preferred_browser=preferred_browser)
                finally:
                    if overlaps_overlay:
                        self.ui_queue.put(("restore_after_click",))
                self.ui_queue.put(("log", f"✓ {result_msg}\n", "dim"))
                time.sleep(0.45)

                # Track whether the last click targeted a Search field so we never type a message into Search
                uia_lbl_l = str(action.get("_uia_label", "")).lower()
                if kind in ("click", "double_click"):
                    if "search" in uia_lbl_l:
                        last_clicked_search = True
                    elif "message" in uia_lbl_l or "item " in uia_lbl_l or "tab " in uia_lbl_l:
                        last_clicked_search = False
                elif kind == "type" and not action.get("press_enter"):
                    pass  # Still inside Search until user picks a DM result
                elif kind in ("open_app", "open_url"):
                    last_clicked_search = False

                # Compare perceptual screen fingerprint before vs after action
                try:
                    _p2, fp_after, _ow2, _oh2, _dw2, _dh2 = capture_screen_frame(max_width=cap_width)
                    diff = fingerprint_diff(fp_before, fp_after)
                    screen_changed = diff >= 0.8
                except Exception:
                    diff, screen_changed = 255.0, True

                tag = loop_guard.record(action, orig_w, orig_h, screen_changed)
                # Keep History in normalized [0..1000] coords so the model never copies pixel coords!
                hist_act = format_history_action(action)
                if last_clicked_search and kind == "click":
                    tag = f"{tag} [Search box focused — type ONLY the short name/query, NOT the message!]"
                history.append(f"Step {step}: {hist_act} {tag}")
                self.audit.write({
                    "mode": MODE_DRIVER, "profile": DEFAULT_PROFILE, "model": model,
                    "step": step, "step_s": round(step_s, 2),
                    "eval_tokens": stats.get("eval_tokens", 0),
                    "uia_count": len(uia_elems),
                    "uia_exact": bool(action.get("_uia_exact")),
                    "screen_changed": screen_changed, "diff": round(diff, 2),
                    "goal": goal, "action": action, "decision": decision, "result": result_msg,
                })
                abort, abort_reason = loop_guard.should_abort()
                if abort:
                    self.ui_queue.put(("log", f"{abort_reason}\n", "err"))
                    final_status, final_dot = "Stopped (loop guard)", ACCENT_AMBER
                    break
            else:
                final_status, final_dot = f"Stopped ({DEFAULT_MAX_STEPS} steps)", ACCENT_AMBER
        except Exception as exc:
            self.ui_queue.put(("log", f"{exc}\n", "err"))
            final_status, final_dot = "Error", ACCENT_RED
        finally:
            self.ui_queue.put(("finished", final_status, final_dot, run_gen))

    def run(self) -> None:
        self.root.mainloop()


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    os.environ.setdefault("OLLAMA_HOST", "127.0.0.1:11434")
    os.environ.setdefault("OLLAMA_FLASH_ATTENTION", "1")
    os.environ.setdefault("OLLAMA_KV_CACHE_TYPE", "q8_0")
    os.environ.setdefault("OLLAMA_CONTEXT_LENGTH", "65536")
    os.environ.setdefault("OLLAMA_KEEP_ALIVE", "15m")
    # Single-instance Win32 mutex so double-clicking HermesSkybar.exe / launch_skybar.bat never spawns duplicates
    _mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\HermesSkybarSingleInstance")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        raise SystemExit(0)
    SkybarApp().run()
