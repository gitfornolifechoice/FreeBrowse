"""Native Win32 screen capture, overlay affinity, and input injection.

Zero third-party dependencies: uses ctypes (GDI32/User32) + stdlib zlib/struct.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import time
from urllib.parse import urlparse
import webbrowser
import zlib
from typing import Optional, Tuple

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# DPI awareness
_DPI_CONTEXT_PMV2 = ctypes.c_void_p(-4)

# Display affinity (Windows 10 2004+): invisible to screenshots/capture, visible to human eye
WDA_EXCLUDEFROMCAPTURE = 0x00000011

# Window styles for click-through highlight overlay
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

# GDI constants
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
HALFTONE = 4
BI_RGB = 0
DIB_RGB_COLORS = 0

# Input constants
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
WHEEL_DELTA = 120

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

VK_ESCAPE = 0x1B
VK_TAB = 0x09
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

VK_MAP = {
    "ctrl": 0x11, "control": 0x11,
    "alt": 0x12, "menu": 0x12,
    "shift": 0x10,
    "win": 0x5B, "super": 0x5B, "cmd": 0x5B, "windows": 0x5B,
    "enter": 0x0D, "return": 0x0D,
    "tab": 0x09,
    "esc": 0x1B, "escape": 0x1B,
    "space": 0x20,
    "backspace": 0x08, "bs": 0x08,
    "delete": 0x2E, "del": 0x2E,
    "insert": 0x2D,
    "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pgup": 0x21,
    "pagedown": 0x22, "pgdn": 0x22,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
    "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77,
    "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(wintypes.ULONG)),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def enable_dpi_awareness() -> None:
    try:
        user32.SetProcessDpiAwarenessContext(_DPI_CONTEXT_PMV2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def get_screen_size() -> Tuple[int, int]:
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def get_cursor_pos() -> Tuple[int, int]:
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def is_escape_pressed() -> bool:
    return bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)


def is_tab_pressed() -> bool:
    """True only when bare Tab is pressed (ignores Alt+Tab / Ctrl+Tab / Shift+Tab)."""
    if not (user32.GetAsyncKeyState(VK_TAB) & 0x8000):
        return False
    for mod in (VK_MENU, VK_CONTROL, VK_SHIFT):
        if user32.GetAsyncKeyState(mod) & 0x8000:
            return False
    return True


def wait_for_tab_confirm(cancel_event, done_event, poll_s: float = 0.03) -> bool:
    """Wait for a bare Tab press without letting Tab move focus in the active app.

    Uses a temporary thread-scoped RegisterHotKey(VK_TAB) so the keystroke is consumed
    instead of shifting browser/Telegram input focus; always unregisters before returning.
    Falls back to GetAsyncKeyState edge-detection if RegisterHotKey is unavailable.
    """
    hotkey_id = 0x51A7
    registered = bool(user32.RegisterHotKey(None, hotkey_id, MOD_NOREPEAT, VK_TAB))
    try:
        if registered:
            msg = wintypes.MSG()
            while not cancel_event.is_set() and not done_event.is_set():
                while user32.PeekMessageW(ctypes.byref(msg), None, WM_HOTKEY, WM_HOTKEY, 1):
                    if msg.wParam == hotkey_id:
                        return True
                done_event.wait(poll_s)
            return False
        # Fallback: edge-triggered polling (ignore key already held when prompt opens)
        was_down = is_tab_pressed()
        while not cancel_event.is_set() and not done_event.is_set():
            down = is_tab_pressed()
            if down and not was_down:
                return True
            was_down = down
            done_event.wait(poll_s)
        return False
    finally:
        if registered:
            user32.UnregisterHotKey(None, hotkey_id)


def get_top_level_hwnd(tk_window) -> int:
    """Resolve the real Win32 top-level HWND for a Tk/Toplevel window."""
    try:
        child_hwnd = int(tk_window.winfo_id())
        parent = user32.GetParent(child_hwnd)
        return int(parent) if parent else child_hwnd
    except Exception:
        return 0


def exclude_from_capture(hwnd: int) -> bool:
    """Hide window from screenshots/BitBlt while keeping it visible on screen."""
    if not hwnd:
        return False
    try:
        return bool(user32.SetWindowDisplayAffinity(wintypes.HWND(hwnd), WDA_EXCLUDEFROMCAPTURE))
    except Exception:
        return False


def set_click_through(hwnd: int) -> bool:
    """Make an overlay window click-through and non-focus-stealing."""
    if not hwnd:
        return False
    try:
        style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
        style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, style)
        return True
    except Exception:
        return False


def set_tool_window(hwnd: int) -> None:
    if not hwnd:
        return
    try:
        style = user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE)
        style |= WS_EX_TOOLWINDOW
        user32.SetWindowLongW(wintypes.HWND(hwnd), GWL_EXSTYLE, style)
    except Exception:
        pass


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _encode_rgb_png(width: int, height: int, bgra_bytes: bytes) -> bytes:
    """Convert top-down BGRA pixel buffer to PNG bytes using stdlib zlib."""
    stride = width * 4
    raw = bytearray()
    for y in range(height):
        row = bgra_bytes[y * stride : (y + 1) * stride]
        raw.append(0)  # filter type 0 (None)
        # Swap BGRA -> RGB via slice assignment (fast in CPython)
        rgb = bytearray(width * 3)
        rgb[0::3] = row[2::4]
        rgb[1::3] = row[1::4]
        rgb[2::3] = row[0::4]
        raw.extend(rgb)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8-bit RGB
    idat = zlib.compress(bytes(raw), level=1)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def compute_fingerprint(width: int, height: int, bgra_bytes: bytes, cols: int = 16, rows: int = 10) -> bytes:
    """Fast 16x10 luminance fingerprint (<0.5ms, zero deps) to detect screen changes."""
    stride = width * 4
    out = bytearray(cols * rows)
    for gy in range(rows):
        y = min(height - 1, int((gy + 0.5) * height / rows))
        row_off = y * stride
        for gx in range(cols):
            x = min(width - 1, int((gx + 0.5) * width / cols))
            i = row_off + x * 4
            b, g, r = bgra_bytes[i], bgra_bytes[i + 1], bgra_bytes[i + 2]
            out[gy * cols + gx] = (r * 3 + g * 6 + b) // 10
    return bytes(out)


def fingerprint_diff(fp_a: Optional[bytes], fp_b: Optional[bytes]) -> float:
    """Mean luminance difference (0..255). < 0.8 means visually unchanged."""
    if not fp_a or not fp_b or len(fp_a) != len(fp_b):
        return 255.0
    return sum(abs(a - b) for a, b in zip(fp_a, fp_b)) / float(len(fp_a))


def capture_screen_png(max_width: int = 1280) -> Tuple[bytes, int, int, int, int]:
    """Capture primary monitor and downscale to max_width preserving aspect ratio.

    Returns (png_bytes, orig_w, orig_h, scaled_w, scaled_h).
    """
    png_bytes, _fp, orig_w, orig_h, dst_w, dst_h = capture_screen_frame(max_width=max_width)
    return png_bytes, orig_w, orig_h, dst_w, dst_h


def capture_screen_frame(max_width: int = 1280) -> Tuple[bytes, bytes, int, int, int, int]:
    """Capture primary monitor returning (png_bytes, fingerprint, orig_w, orig_h, dst_w, dst_h)."""
    orig_w, orig_h = get_screen_size()
    if orig_w > max_width:
        scale = max_width / float(orig_w)
        dst_w = max_width
        dst_h = max(1, int(round(orig_h * scale)))
    else:
        dst_w, dst_h = orig_w, orig_h

    hdc_screen = user32.GetDC(None)
    hdc_src = gdi32.CreateCompatibleDC(hdc_screen)
    hdc_dst = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp_src = gdi32.CreateCompatibleBitmap(hdc_screen, orig_w, orig_h)
    hbmp_dst = gdi32.CreateCompatibleBitmap(hdc_screen, dst_w, dst_h)

    old_src = gdi32.SelectObject(hdc_src, hbmp_src)
    old_dst = gdi32.SelectObject(hdc_dst, hbmp_dst)

    try:
        ok_blt = gdi32.BitBlt(hdc_src, 0, 0, orig_w, orig_h, hdc_screen, 0, 0, SRCCOPY | CAPTUREBLT)
        if not ok_blt:
            err = ctypes.get_last_error()
            # Retry without CAPTUREBLT in case a display driver rejects layered blit
            ok_blt = gdi32.BitBlt(hdc_src, 0, 0, orig_w, orig_h, hdc_screen, 0, 0, SRCCOPY)
            if not ok_blt:
                raise RuntimeError(
                    f"Screen capture failed (BitBlt error {err or ctypes.get_last_error()}). "
                    "Make sure you launch Skybar on your unlocked interactive desktop."
                )
        if dst_w != orig_w or dst_h != orig_h:
            gdi32.SetStretchBltMode(hdc_dst, HALFTONE)
            gdi32.SetBrushOrgEx(hdc_dst, 0, 0, None)
            ok_str = gdi32.StretchBlt(hdc_dst, 0, 0, dst_w, dst_h, hdc_src, 0, 0, orig_w, orig_h, SRCCOPY)
            if not ok_str:
                raise RuntimeError(f"StretchBlt failed (error {ctypes.get_last_error()})")
            target_dc, target_bmp = hdc_dst, hbmp_dst
        else:
            target_dc, target_bmp = hdc_src, hbmp_src

        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = dst_w
        bmi.bmiHeader.biHeight = -dst_h  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        buf_size = dst_w * dst_h * 4
        buf = ctypes.create_string_buffer(buf_size)
        got = gdi32.GetDIBits(target_dc, target_bmp, 0, dst_h, buf, ctypes.byref(bmi), DIB_RGB_COLORS)
        if got == 0:
            raise RuntimeError("GetDIBits failed during screen capture")
        raw_bgra = buf.raw
        png_bytes = _encode_rgb_png(dst_w, dst_h, raw_bgra)
        fp = compute_fingerprint(dst_w, dst_h, raw_bgra)
    finally:
        gdi32.SelectObject(hdc_src, old_src)
        gdi32.SelectObject(hdc_dst, old_dst)
        gdi32.DeleteObject(hbmp_src)
        gdi32.DeleteObject(hbmp_dst)
        gdi32.DeleteDC(hdc_src)
        gdi32.DeleteDC(hdc_dst)
        user32.ReleaseDC(None, hdc_screen)

    return png_bytes, fp, orig_w, orig_h, dst_w, dst_h


def _send_input(*inputs: INPUT) -> int:
    arr = (INPUT * len(inputs))(*inputs)
    sent = int(user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT)))
    if sent != len(inputs):
        raise RuntimeError(f"SendInput blocked/failed (sent {sent}/{len(inputs)}, err={ctypes.get_last_error()})")
    return sent


def _px_to_abs(x: int, y: int) -> Tuple[int, int]:
    vx = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
    vy = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
    vw = max(1, int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)))
    vh = max(1, int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)))
    ax = int(round(max(0, min(vw - 1, x - vx)) * 65535.0 / max(1, vw - 1)))
    ay = int(round(max(0, min(vh - 1, y - vy)) * 65535.0 / max(1, vh - 1)))
    return ax, ay


def _mouse_event(flags: int, data: int = 0, x: Optional[int] = None, y: Optional[int] = None) -> None:
    dx, dy = 0, 0
    if x is not None and y is not None:
        dx, dy = _px_to_abs(x, y)
        flags |= MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    inp = INPUT(type=INPUT_MOUSE)
    inp.u.mi = MOUSEINPUT(dx=dx, dy=dy, mouseData=data & 0xFFFFFFFF, dwFlags=flags, time=0, dwExtraInfo=None)
    _send_input(inp)


def _key_event(vk: int = 0, scan: int = 0, flags: int = 0) -> INPUT:
    inp = INPUT(type=INPUT_KEYBOARD)
    inp.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=None)
    return inp


def _move_to(x: int, y: int, steps: int = 14, duration_s: float = 0.18) -> None:
    """Smoothly glide the real mouse cursor via SendInput so hover bars/players wake up cleanly."""
    cx, cy = get_cursor_pos()
    steps = max(2, steps)
    delay = max(0.005, duration_s / steps)
    for i in range(1, steps + 1):
        # Subtle ease-out curve so it feels natural and visibly lands on target
        t = i / float(steps)
        eased = 1.0 - (1.0 - t) * (1.0 - t)
        ix = int(round(cx + (x - cx) * eased))
        iy = int(round(cy + (y - cy) * eased))
        _mouse_event(MOUSEEVENTF_MOVE, x=ix, y=iy)
        time.sleep(delay)
    user32.SetCursorPos(int(x), int(y))
    _mouse_event(MOUSEEVENTF_MOVE, x=x, y=y)
    time.sleep(0.09)


def _type_unicode(text: str) -> None:
    for ch in text:
        if ch == "\n":
            _send_input(_key_event(vk=0x0D), _key_event(vk=0x0D, flags=KEYEVENTF_KEYUP))
        else:
            # KEYEVENTF_UNICODE expects UTF-16 code units (surrogate pairs for non-BMP chars like emoji).
            u16 = ch.encode("utf-16-le")
            for i in range(0, len(u16), 2):
                code = u16[i] | (u16[i + 1] << 8)
                _send_input(
                    _key_event(scan=code, flags=KEYEVENTF_UNICODE),
                    _key_event(scan=code, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP),
                )
        time.sleep(0.008)


def _resolve_vk(key: str) -> int:
    k = key.strip().lower()
    if k in VK_MAP:
        return VK_MAP[k]
    if len(k) == 1:
        vk = user32.VkKeyScanW(ord(k)) & 0xFF
        if vk and vk != 0xFF:
            return vk
    raise ValueError(f"Unsupported key name: {key!r}")


def _press_hotkey(keys: list[str]) -> None:
    vks = [_resolve_vk(k) for k in keys if str(k).strip()]
    if not vks:
        return
    for vk in vks:
        _send_input(_key_event(vk=vk))
        time.sleep(0.025)
    for vk in reversed(vks):
        _send_input(_key_event(vk=vk, flags=KEYEVENTF_KEYUP))
        time.sleep(0.02)


def _safe_float(val, default: float) -> float:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _safe_int(val, default: int) -> int:
    try:
        f = float(val)
        return int(round(f)) if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def normalize_http_url(raw_url: str) -> Optional[str]:
    """Validate and normalize an http(s) URL; returns None for unsafe/malformed schemes."""
    raw_s = str(raw_url or "")
    # Reject ASCII control chars (incl. \x1c-\x1f which str.strip() otherwise removes) and DEL.
    u = raw_s.strip(" ")
    if not u or any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in u):
        return None
    if "://" not in u:
        # Reject non-web schemes like javascript:, vbscript:, file:, data:, mailto:, cmd:
        first_seg = u.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        if re.fullmatch(r"(?:localhost|127\.0\.0\.1|\d{1,3}(?:\.\d{1,3}){3}):(\d{1,5})", first_seg):
            u = "http://" + u
        elif re.fullmatch(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+:(\d{1,5})", first_seg):
            port = int(first_seg.rsplit(":", 1)[1])
            u = ("https://" if port == 443 else "http://") + u
        elif ":" in first_seg:
            return None
        elif "." in first_seg and re.match(r"^[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$", first_seg):
            u = "https://" + u
        else:
            return None
    try:
        parsed = urlparse(u)
        _ = parsed.port  # Validates numeric port in [0, 65535]
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return None
    return u


def norm_to_px(x_norm: float, y_norm: float, orig_w: int, orig_h: int) -> Tuple[int, int]:
    """Convert normalized [0..1000] coordinates to clamped pixel coords."""
    w = max(1, int(orig_w))
    h = max(1, int(orig_h))
    xn = max(0.0, min(1000.0, _safe_float(x_norm, 500.0)))
    yn = max(0.0, min(1000.0, _safe_float(y_norm, 500.0)))
    x = int(round(xn / 1000.0 * (w - 1)))
    y = int(round(yn / 1000.0 * (h - 1)))
    return x, y


_SKIP_LNK_WORDS = ("uninstall", "remove", "repair", "readme", "manual", "documentation", "help", "license")
_GENERIC_APP_WORDS = ("browser", "app", "application", "desktop", "client")
_BUILTIN_APPS = {
    "notepad": "notepad.exe",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "explorer": "explorer.exe",
    "files": "explorer.exe",
    "file explorer": "explorer.exe",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "terminal": "wt.exe",
    "settings": "ms-settings:",
    "task manager": "taskmgr.exe",
    "paint": "mspaint.exe",
}


def find_app_shortcut(name: str) -> Optional[str]:
    """Match an app name to a Start Menu .lnk or safe built-in executable."""
    raw = str(name or "").strip().lower()
    if not raw:
        return None
    if raw in _BUILTIN_APPS:
        return _BUILTIN_APPS[raw]

    tokens = [t for t in re.split(r"[\s_\-]+", raw) if t and t not in _GENERIC_APP_WORDS]
    query_core = " ".join(tokens) if tokens else raw
    compact_q = query_core.replace(" ", "")

    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
        Path(os.environ.get("ProgramData", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
    ]
    best: Optional[Tuple[int, int, str]] = None
    for root in roots:
        if not root.is_dir():
            continue
        for lnk in root.rglob("*.lnk"):
            bn = lnk.stem.lower()
            if any(bad in bn for bad in _SKIP_LNK_WORDS):
                continue
            compact_bn = bn.replace(" ", "").replace("-", "").replace("_", "")
            # Lower score = better match
            if bn == raw or bn == query_core:
                score = 0
            elif bn.startswith(query_core + " ") or compact_bn == compact_q:
                score = 1
            elif all(t in bn for t in (tokens or [query_core])):
                score = 2
            elif compact_q and compact_q in compact_bn:
                score = 3
            else:
                continue
            # Prefer shorter names (e.g. "Zen.lnk" over "Zen Private Browsing.lnk")
            cand = (score, len(bn), str(lnk))
            if best is None or cand < best:
                best = cand

    if best is not None:
        return best[2]

    # Fallback: executable directly on PATH
    for candidate in (raw, compact_q):
        if candidate and re.fullmatch(r"[a-z0-9_.\-]+", candidate):
            found = shutil.which(candidate)
            if found:
                return found
    return None


def open_app(name: str) -> str:
    """Launch an installed app by fuzzy Start Menu shortcut name."""
    target = find_app_shortcut(name)
    if not target:
        return f"Could not find installed app matching {name!r}"
    try:
        os.startfile(target)  # type: ignore[attr-defined]
    except Exception as exc:
        return f"Failed to launch {Path(target).name}: {exc}"
    time.sleep(1.6)
    return f"Launched {Path(target).stem} ({target})"


_BROWSER_CANDIDATES = {
    "zen": [
        r"C:\Program Files\Zen Browser\zen.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Programs\Zen Browser\zen.exe"),
    ],
    "brave": [
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"BraveSoftware\Brave-Browser\Application\brave.exe"),
    ],
    "chrome": [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), r"Google\Chrome\Application\chrome.exe"),
    ],
}


def find_browser_exe(preferred: str = "") -> Optional[str]:
    pref = preferred.strip().lower()
    order = []
    for key in ("zen", "brave", "chrome"):
        if key in pref:
            order.append(key)
    for key in ("zen", "brave", "chrome"):
        if key not in order:
            order.append(key)
    for key in order:
        for path in _BROWSER_CANDIDATES[key]:
            if path and os.path.isfile(path):
                return path
    return None


def open_url(url: str, preferred_browser: str = "") -> str:
    """Open an http/https URL directly in a real browser exe (avoids Windows 'pick an app' dialog)."""
    u = normalize_http_url(url)
    if not u:
        return f"Blocked non-http(s) URL: {url!r}"
    exe = find_browser_exe(preferred_browser)
    try:
        if exe:
            subprocess.Popen(
                [exe, u],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
            time.sleep(2.0)
            return f"Opened {u} in {Path(exe).stem}"
        webbrowser.open(u)
    except Exception as exc:
        return f"Failed to open URL {u}: {exc}"
    time.sleep(2.0)
    return f"Opened URL {u}"


def execute_action(action: dict, orig_w: int, orig_h: int, preferred_browser: str = "") -> str:
    """Execute one validated GUI action. Returns a short human summary."""
    kind = str(action.get("action", "")).strip().lower()

    if kind == "open_app":
        return open_app(str(action.get("name", "")))
    if kind == "open_url":
        return open_url(str(action.get("url", "")), preferred_browser=preferred_browser)

    if kind in ("click", "double_click", "right_click", "move"):
        x, y = norm_to_px(action.get("x", 500), action.get("y", 500), orig_w, orig_h)
        _move_to(x, y)
        if kind == "click":
            _mouse_event(MOUSEEVENTF_LEFTDOWN, x=x, y=y)
            time.sleep(0.07)
            _mouse_event(MOUSEEVENTF_LEFTUP, x=x, y=y)
            ax, ay = get_cursor_pos()
            return f"Clicked ({ax}, {ay})"
        if kind == "double_click":
            for _ in range(2):
                _mouse_event(MOUSEEVENTF_LEFTDOWN, x=x, y=y)
                time.sleep(0.045)
                _mouse_event(MOUSEEVENTF_LEFTUP, x=x, y=y)
                time.sleep(0.07)
            ax, ay = get_cursor_pos()
            return f"Double-clicked ({ax}, {ay})"
        if kind == "right_click":
            _mouse_event(MOUSEEVENTF_RIGHTDOWN, x=x, y=y)
            time.sleep(0.07)
            _mouse_event(MOUSEEVENTF_RIGHTUP, x=x, y=y)
            ax, ay = get_cursor_pos()
            return f"Right-clicked ({ax}, {ay})"
        ax, ay = get_cursor_pos()
        return f"Moved to ({ax}, {ay})"

    if kind == "drag":
        nx1, ny1 = action.get("x", 500), action.get("y", 500)
        x1, y1 = norm_to_px(nx1, ny1, orig_w, orig_h)
        x2, y2 = norm_to_px(action.get("x2", nx1), action.get("y2", ny1), orig_w, orig_h)
        _move_to(x1, y1, steps=10, duration_s=0.14)
        _mouse_event(MOUSEEVENTF_LEFTDOWN, x=x1, y=y1)
        try:
            time.sleep(0.06)
            _move_to(x2, y2, steps=18, duration_s=0.28)
            time.sleep(0.05)
        finally:
            # Never leave the left mouse button stuck down if movement fails.
            _mouse_event(MOUSEEVENTF_LEFTUP, x=x2, y=y2)
        ax, ay = get_cursor_pos()
        return f"Dragged ({x1}, {y1}) -> ({ax}, {ay})"

    if kind == "type":
        text = str(action.get("text", ""))
        _type_unicode(text)
        if action.get("press_enter"):
            time.sleep(0.04)
            _press_hotkey(["enter"])
            return f"Typed {len(text)} chars + Enter"
        return f"Typed {len(text)} chars"

    if kind == "hotkey":
        keys = action.get("keys") or []
        if isinstance(keys, str):
            keys = [p.strip() for p in keys.replace("-", "+").split("+") if p.strip()]
        _press_hotkey(keys)
        return f"Pressed {'+'.join(keys)}"

    if kind == "scroll":
        if "x" in action and "y" in action:
            x, y = norm_to_px(action["x"], action["y"], orig_w, orig_h)
            _move_to(x, y)
        raw_dy = _safe_int(action.get("dy", 4), 4)
        direction = str(action.get("direction", "")).strip().lower()
        if direction == "down":
            dy = -max(1, abs(raw_dy))
        elif direction == "up":
            dy = max(1, abs(raw_dy))
        else:
            dy = raw_dy
        _mouse_event(MOUSEEVENTF_WHEEL, data=dy * WHEEL_DELTA)
        dir_lbl = "up" if dy > 0 else "down"
        return f"Scrolled {dir_lbl} ({abs(dy)} ticks)"

    if kind == "wait":
        secs = max(0.2, min(5.0, _safe_float(action.get("seconds", 1.0), 1.0)))
        time.sleep(secs)
        return f"Waited {secs:.1f}s"

    return f"No-op ({kind})"
