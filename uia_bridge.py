"""Zero-VRAM Windows UI Automation (UIA) element extractor & exact-center resolver.

Gives Hermes Skybar 0.0px deterministic targeting on interactive controls (buttons,
links, edits, tabs, sidebar chat rows, sliders) AND surfaces exact chat header text
(e.g., "Project Group" vs "Alex") directly to the model so it doesn't rely on
blurry pixel guessing. Falls back cleanly to Qwen3-VL bbox_2d whenever an element is
missing (e.g., <canvas>, video scrubbers, fullscreen games, or inaccessible widgets).
"""

from __future__ import annotations

from collections import deque
import ctypes
import re
import time
from typing import Dict, Optional, Set, Tuple

try:
    import uiautomation as auto  # type: ignore
except Exception:
    auto = None

user32 = ctypes.WinDLL("user32", use_last_error=True)

_INTERACTIVE_ROLES = {
    "ButtonControl": "button",
    "HyperlinkControl": "link",
    "EditControl": "edit",
    "ComboBoxControl": "combobox",
    "ListItemControl": "item",
    "TabItemControl": "tab",
    "MenuItemControl": "menu",
    "CheckBoxControl": "checkbox",
    "RadioButtonControl": "radio",
    "SliderControl": "slider",
    "TreeItemControl": "treeitem",
}

_HEADER_ROLES = {"TextControl": "text", "TitleBarControl": "title"}

_WS_RE = re.compile(r"\s+")
_ADDR_HINT_RE = re.compile(r"\b(?:address|location|url|search\s+with|go\s+to\s+a\s+web|navigation)\b", re.IGNORECASE)
_BARE_URL_RE = re.compile(
    r"^(?:localhost(?::\d{1,5}(?:[/?#]\S*)?|[/?#]\S*)|(?:[A-Za-z0-9-]+\.)+[A-Za-z0-9-]+(?::\d{1,5})?(?:[/?#]\S*)?)$",
    re.IGNORECASE,
)


def _extract_value_url(el) -> str:
    """Read exact URL from a UIA EditControl/ComboBoxControl ValuePattern (fallback: Name)."""
    candidates = []
    try:
        vp = el.GetValuePattern()
        if vp and vp.Value:
            candidates.append(str(vp.Value).strip())
    except Exception:
        pass
    try:
        if el.Name:
            candidates.append(str(el.Name).strip())
    except Exception:
        pass
    for raw in candidates:
        if not raw or any(ch.isspace() for ch in raw):
            continue
        if raw.lower().startswith(("http://", "https://")):
            return raw
        if _BARE_URL_RE.match(raw):
            low = raw.lower()
            scheme = "http://" if low.startswith(("localhost", "127.0.0.1")) else "https://"
            return scheme + raw
    return ""


def read_browser_url_uia(hwnd: int, timeout_s: float = 0.6) -> str:
    """Non-intrusively read the active tab's exact URL from a browser's UIA address bar.

    Works on Zen/Firefox/Brave/Chrome/Edge with zero mouse clicks, zero keystrokes,
    and zero clipboard changes. Returns '' if unavailable.
    """
    if auto is None or not hwnd:
        return ""
    t_end = time.perf_counter() + max(0.15, float(timeout_s))
    try:
        with auto.UIAutomationInitializerInThread():
            root = auto.ControlFromHandle(int(hwnd))
            if root is None:
                return ""
            queue = deque([(root, 0)])
            seen = 0
            fallback = ""
            while queue and seen < 280 and time.perf_counter() < t_end:
                ctrl, depth = queue.popleft()
                seen += 1
                ctype = getattr(ctrl, "ControlTypeName", "")
                if ctype in ("EditControl", "ComboBoxControl"):
                    url = _extract_value_url(ctrl)
                    if url:
                        hint = f"{getattr(ctrl, 'Name', '')} {getattr(ctrl, 'AutomationId', '')}"
                        if _ADDR_HINT_RE.search(hint) or "urlbar" in hint.lower():
                            return url
                        if not fallback:
                            fallback = url
                if depth < 8 and ctype != "DocumentControl":
                    try:
                        child = ctrl.GetFirstChildControl()
                        while child is not None and time.perf_counter() < t_end:
                            queue.append((child, depth + 1))
                            child = child.GetNextSiblingControl()
                    except Exception:
                        pass
            return fallback
    except Exception:
        return ""


def focus_hwnd(hwnd: int) -> bool:
    """Bring the real target app window to the foreground before sending keystrokes."""
    if not hwnd:
        return False
    try:
        return bool(user32.SetForegroundWindow(int(hwnd)))
    except Exception:
        return False


def is_available() -> bool:
    return auto is not None


def _clean_text(s: str, max_len: int = 48) -> str:
    cleaned = _WS_RE.sub(" ", str(s or "")).strip()
    if len(cleaned) > max_len:
        return cleaned[: max_len - 3] + "..."
    return cleaned


GW_HWNDNEXT = 2
DWMWA_CLOAKED = 14
_WS_EX_TOOLWINDOW = 0x00000080
_dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)


def _is_usable_window(hwnd: int) -> bool:
    if not hwnd or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return False
    # Skip cloaked UWP/background shell windows
    cloaked = ctypes.c_int(0)
    try:
        if _dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0:
            if cloaked.value:
                return False
    except Exception:
        pass
    ex_style = user32.GetWindowLongW(hwnd, -20)
    if ex_style & _WS_EX_TOOLWINDOW:
        return False
    class RECT(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
    rc = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rc)):
        return False
    return (rc.r - rc.l) >= 200 and (rc.b - rc.t) >= 120


def find_target_hwnd(exclude_hwnds: Optional[Set[int]] = None) -> int:
    """Return foreground HWND, or walk Z-order behind Skybar if Skybar itself has focus."""
    exclude = {int(h) for h in (exclude_hwnds or set()) if h}
    try:
        fg = int(user32.GetForegroundWindow() or 0)
    except Exception:
        return 0
    if fg and fg not in exclude and _is_usable_window(fg):
        return fg
    # Walk Z-order starting from foreground (or top window) to find real app right behind Skybar
    cur = fg if fg else int(user32.GetTopWindow(0) or 0)
    hops = 0
    while cur and hops < 40:
        cur = int(user32.GetWindow(cur, GW_HWNDNEXT) or 0)
        hops += 1
        if cur and cur not in exclude and _is_usable_window(cur):
            return cur
    return 0


def snapshot_foreground(
    screen_w: int,
    screen_h: int,
    exclude_hwnds: Optional[Set[int]] = None,
    max_elements: int = 65,
    max_visited: int = 500,
    max_depth: int = 16,
    time_budget_s: float = 0.24,
) -> Tuple[Dict[int, dict], str]:
    """Scan the foreground window (or top real app behind Skybar) via Windows UIA.

    Every coordinate printed in prompt_text is normalized [0..1000] (never raw pixels)
    so the model stays in one consistent coordinate frame with screenshots & bbox_2d.
    """
    if auto is None or screen_w < 2 or screen_h < 2:
        return {}, ""

    hwnd = find_target_hwnd(exclude_hwnds)
    if not hwnd:
        return {}, ""

    t_end = time.perf_counter() + time_budget_s
    raw_items: list[dict] = []
    seen: set[tuple[str, str, int, int]] = set()
    visited = 0

    try:
        with auto.UIAutomationInitializerInThread():
            root = auto.ControlFromHandle(hwnd)
            if root is None:
                return {}, ""
            win_rect = root.BoundingRectangle
            win_top = int(win_rect.top)
            win_w = max(1, int(win_rect.width()))
            win_h = max(1, int(win_rect.height()))
            win_title = _clean_text(root.Name, 64)
            header_y_limit = win_top + int(min(180, win_h * 0.16))

            queue: deque = deque([(root, 0)])
            while queue and visited < max_visited and len(raw_items) < max_elements:
                if time.perf_counter() >= t_end:
                    break
                ctrl, depth = queue.popleft()
                visited += 1
                try:
                    ctype = ctrl.ControlTypeName
                    rect = ctrl.BoundingRectangle
                    rw, rh = int(rect.width()), int(rect.height())
                    left, top, right, bottom = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
                    offscreen = bool(ctrl.IsOffscreen)
                except Exception:
                    continue

                # Clamp check against visible screen
                visible = (
                    not offscreen
                    and rw >= 6
                    and rh >= 6
                    and right > 0
                    and bottom > 0
                    and left < screen_w
                    and top < screen_h
                )

                role = _INTERACTIVE_ROLES.get(ctype)
                is_header = False
                if role is None and ctype in _HEADER_ROLES and top <= header_y_limit:
                    role = _HEADER_ROLES[ctype]
                    is_header = True

                if visible and role is not None and not (rw > win_w * 0.96 and rh > win_h * 0.85):
                    try:
                        name = _clean_text(ctrl.Name, 48)
                    except Exception:
                        name = ""
                    # Skip anonymous non-edit elements and empty headers
                    if name or role in ("edit", "combobox", "slider"):
                        cl_l = max(0, left)
                        cl_t = max(0, top)
                        cl_r = min(screen_w - 1, right)
                        cl_b = min(screen_h - 1, bottom)
                        cx = (cl_l + cl_r) / 2.0
                        cy = (cl_t + cl_b) / 2.0
                        dedup_key = (role, name.lower(), int(cx // 14), int(cy // 14))
                        if dedup_key not in seen:
                            seen.add(dedup_key)
                            nx = max(0.0, min(1000.0, cx * 1000.0 / float(screen_w - 1)))
                            ny = max(0.0, min(1000.0, cy * 1000.0 / float(screen_h - 1)))
                            raw_items.append({
                                "role": role,
                                "name": name,
                                "is_header": is_header,
                                "rect": (cl_l, cl_t, cl_r, cl_b),
                                "cx": int(round(cx)),
                                "cy": int(round(cy)),
                                "nx": nx,
                                "ny": ny,
                            })

                if depth < max_depth:
                    try:
                        child = ctrl.GetFirstChildControl()
                        sibling_cap = 0
                        while child is not None and sibling_cap < 80:
                            queue.append((child, depth + 1))
                            child = child.GetNextSiblingControl()
                            sibling_cap += 1
                    except Exception:
                        pass
    except Exception:
        return {}, ""

    if not raw_items:
        return {}, ""

    # Order naturally: headers first, then top-to-bottom bands (left-to-right)
    raw_items.sort(key=lambda it: (0 if it["is_header"] else 1, int(it["ny"] // 25), int(it["nx"])))
    elements: Dict[int, dict] = {}
    lines = []
    if win_title:
        lines.append(f'Active window: "{win_title}"')
    lines.append('UI Elements (exact OS bounds — prefer "id" over bbox_2d when listed!):')
    for eid, item in enumerate(raw_items, start=1):
        elements[eid] = item
        lbl = f'"{item["name"]}"' if item["name"] else "(unlabeled)"
        lines.append(f'[{eid}] {item["role"]} {lbl}')

    return elements, "\n".join(lines)


def format_prompt_block(elements: Dict[int, dict], win_title: str = "") -> str:
    """Helper for tests/offline rendering of an element dict into the LLM prompt block."""
    if not elements:
        return ""
    lines = []
    if win_title:
        lines.append(f'Active window: "{win_title}"')
    lines.append('UI Elements (exact OS bounds — prefer "id" over bbox_2d when listed!):')
    for eid in sorted(elements):
        item = elements[eid]
        lbl = f'"{item["name"]}"' if item.get("name") else "(unlabeled)"
        lines.append(f'[{eid}] {item["role"]} {lbl}')
    return "\n".join(lines)


def resolve_element_action(action: dict, elements: Dict[int, dict]) -> dict:
    """If a pointer action references a valid UIA element id, snap (x, y) to its exact OS center."""
    if not isinstance(action, dict) or not elements:
        return action
    kind = str(action.get("action", "")).strip().lower()
    if kind not in ("click", "double_click", "right_click", "move"):
        return action
    raw_id = action.get("id")
    if raw_id is None:
        return action
    try:
        eid = int(raw_id)
    except (TypeError, ValueError):
        return action
    el = elements.get(eid)
    if not el:
        return action
    action["x"] = float(el["nx"])
    action["y"] = float(el["ny"])
    name = el.get("name", "")
    action["_uia_label"] = f'[{eid}] {el["role"]} "{name}"' if name else f'[{eid}] {el["role"]}'
    action["_uia_exact"] = True
    return action
