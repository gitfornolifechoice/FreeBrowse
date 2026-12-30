"""Layered safety guardrails + audit logging for Hermes Skybar.

Inspired by cua-driver's permission layers:
  - SANDBOX (default): confirms every action before execution; Hermes runs scoped to sandbox/.
  - DRIVER (opt-in): auto-runs non-destructive GUI actions after a short visual countdown,
    while preserving hard invariants (Esc kill switch, corner failsafe, self-target block,
    destructive hotkey pause, max step cap).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
from typing import Optional, Tuple

from win_screen import _safe_float, _safe_int, norm_to_px, normalize_http_url

MODE_DRIVER = "DRIVER"

DEFAULT_MAX_STEPS = 30
DRIVER_COUNTDOWN_SECONDS = 0.35
CONFIRM_RISKY_ACTIONS = True   # Explicit Allow/Deny confirmation gate for risky hotkeys, long pastes, and messaging sends

# Hotkeys that always pause for explicit confirmation even in DRIVER mode.
RISKY_HOTKEYS = {
    frozenset({"alt", "f4"}),
    frozenset({"ctrl", "alt", "delete"}),
    frozenset({"ctrl", "alt", "del"}),
    frozenset({"win", "r"}),
    frozenset({"win", "x"}),
    frozenset({"win", "l"}),
    frozenset({"shift", "delete"}),
    frozenset({"shift", "del"}),
    frozenset({"ctrl", "shift", "esc"}),
    frozenset({"ctrl", "shift", "escape"}),
    frozenset({"ctrl", "shift", "q"}),
    frozenset({"ctrl", "w"}),
}

HOTKEY_ALIASES = {
    "control": "ctrl",
    "menu": "alt",
    "super": "win",
    "cmd": "win",
    "windows": "win",
    "escape": "esc",
    "del": "delete",
}

POINTER_ACTIONS = {"click", "double_click", "right_click", "move", "drag"}
ALLOWED_ACTIONS = POINTER_ACTIONS | {"type", "hotkey", "scroll", "wait", "open_app", "open_url", "done"}


@dataclass
class SafetyVerdict:
    allowed: bool
    needs_confirm: bool
    reason: str = ""


def normalize_hotkey_set(keys) -> frozenset[str]:
    if isinstance(keys, str):
        parts = [p.strip().lower() for p in keys.replace("-", "+").split("+") if p.strip()]
    elif isinstance(keys, list):
        parts = [str(p).strip().lower() for p in keys if str(p).strip()]
    else:
        return frozenset()
    return frozenset(HOTKEY_ALIASES.get(p, p) for p in parts)


_MESSAGING_WORDS = ("msg", "message", "send", "reply", "dm", "text", "email", "mail", "telegram", "whatsapp", "discord", "slack")


def check_action_safety(
    action: dict,
    mode: str,
    orig_w: int,
    orig_h: int,
    overlay_rect: Optional[Tuple[int, int, int, int]] = None,
    goal: str = "",
) -> SafetyVerdict:
    """Evaluate a proposed action against hard invariants and active mode."""
    kind = str(action.get("action", "")).strip().lower()
    if kind not in ALLOWED_ACTIONS:
        return SafetyVerdict(False, False, f"Unknown or disallowed action: {kind!r}")

    if kind == "done":
        return SafetyVerdict(True, False, "Task completed")

    # Hard invariant: never click inside our own overlay window.
    if kind in POINTER_ACTIONS and overlay_rect is not None:
        x, y = norm_to_px(action.get("x", 500), action.get("y", 500), orig_w, orig_h)
        ox1, oy1, ox2, oy2 = overlay_rect
        if ox1 <= x <= ox2 and oy1 <= y <= oy2:
            return SafetyVerdict(False, False, f"Blocked self-targeting inside Skybar ({x}, {y})")

    # Hard invariant: risky hotkeys pause when CONFIRM_RISKY_ACTIONS is enabled.
    if kind == "hotkey":
        hk = normalize_hotkey_set(action.get("keys"))
        if CONFIRM_RISKY_ACTIONS and hk in RISKY_HOTKEYS:
            label = "+".join(sorted(hk))
            return SafetyVerdict(True, True, f"Risky hotkey ({label})")

    if kind == "open_url":
        if not normalize_http_url(action.get("url", "")):
            return SafetyVerdict(False, False, f"Blocked non-http(s) URL: {action.get('url', '')!r}")

    if CONFIRM_RISKY_ACTIONS and kind == "type":
        text = str(action.get("text", ""))
        if len(text) > 500:
            return SafetyVerdict(True, True, f"Long paste ({len(text)} chars)")
        if action.get("press_enter") and goal:
            gl = goal.lower()
            if any(f" {w} " in f" {gl} " for w in _MESSAGING_WORDS):
                prev = text if len(text) <= 28 else text[:25] + "..."
                return SafetyVerdict(
                    True, True, f'Check recipient before sending "{prev}"'
                )

    if mode == MODE_DRIVER:
        return SafetyVerdict(True, False, "Driver mode auto-approved (Esc to stop)")
    return SafetyVerdict(True, True, "Sandbox mode requires approval")


def format_action_summary(action: dict, orig_w: int, orig_h: int) -> str:
    kind = str(action.get("action", "")).strip().lower()
    if kind == "drag":
        x1, y1 = norm_to_px(action.get("x", 500), action.get("y", 500), orig_w, orig_h)
        x2, y2 = norm_to_px(action.get("x2", 500), action.get("y2", 500), orig_w, orig_h)
        return f"drag ({x1}, {y1}) -> ({x2}, {y2})"
    if kind in POINTER_ACTIONS:
        x, y = norm_to_px(action.get("x", 500), action.get("y", 500), orig_w, orig_h)
        uia_lbl = str(action.get("_uia_label", "")).strip()
        if uia_lbl:
            return f"{kind} {uia_lbl} @ ({x}, {y}) [UIA]"
        return f"{kind} @ ({x}, {y})"
    if kind == "type":
        preview = str(action.get("text", "")).replace("\n", "\\n")
        if len(preview) > 48:
            preview = preview[:45] + "..."
        extra = " + Enter" if action.get("press_enter") else ""
        return f'type "{preview}"{extra}'
    if kind == "hotkey":
        keys = action.get("keys") or []
        if isinstance(keys, list):
            keys = "+".join(str(k) for k in keys)
        return f"hotkey {keys}"
    if kind == "scroll":
        raw_dy = _safe_int(action.get("dy", 4), 4)
        direction = str(action.get("direction", "")).strip().lower()
        if not direction:
            direction = "up" if raw_dy > 0 else "down"
        return f"scroll {direction} ({max(1, abs(raw_dy))})"
    if kind == "wait":
        return f"wait {action.get('seconds', 1.0)}s"
    if kind == "open_app":
        return f'open_app "{action.get("name", "")}"'
    if kind == "open_url":
        return f'open_url "{action.get("url", "")}"'
    if kind == "done":
        return "done"
    return kind or "unknown"


def format_history_action(action: dict) -> str:
    """Format an action for LLM History using normalized [0..1000] coords (never raw pixels!)."""
    kind = str(action.get("action", "")).strip().lower()
    if kind == "drag":
        x1 = int(round(_safe_float(action.get("x", 500), 500.0)))
        y1 = int(round(_safe_float(action.get("y", 500), 500.0)))
        x2 = int(round(_safe_float(action.get("x2", x1), float(x1))))
        y2 = int(round(_safe_float(action.get("y2", y1), float(y1))))
        return f"drag ({x1}, {y1}) -> ({x2}, {y2})"
    if kind in POINTER_ACTIONS:
        x = int(round(_safe_float(action.get("x", 500), 500.0)))
        y = int(round(_safe_float(action.get("y", 500), 500.0)))
        uia_lbl = str(action.get("_uia_label", "")).strip()
        if uia_lbl:
            return f"{kind} {uia_lbl} ({x}, {y})"
        return f"{kind} ({x}, {y})"
    if kind == "type":
        preview = str(action.get("text", "")).replace("\n", "\\n")
        if len(preview) > 40:
            preview = preview[:37] + "..."
        return f'type "{preview}"' + (" + Enter" if action.get("press_enter") else "")
    if kind == "hotkey":
        keys = action.get("keys") or []
        return "hotkey " + ("+".join(str(k) for k in keys) if isinstance(keys, list) else str(keys))
    if kind == "scroll":
        d = str(action.get("direction", "")).strip().lower() or ("up" if _safe_int(action.get("dy", -1), -1) > 0 else "down")
        return f"scroll {d}"
    if kind == "open_app":
        return f'open_app "{action.get("name", "")}"'
    if kind == "open_url":
        return f'open_url "{action.get("url", "")}"'
    if kind == "wait":
        return f"wait {action.get('seconds', 1.0)}s"
    return kind or "unknown"


def is_corner_failsafe(cursor_x: int, cursor_y: int) -> bool:
    return cursor_x <= 4 and cursor_y <= 4


class LoopGuard:
    """Universal anti-infinite-loop guard using action signatures + screen-diff feedback.

    Catches:
      - Repeated clicks/double_clicks in the same ~64px grid cell with no screen change
      - Repeated identical typing (unfocused input)
      - Repeated waits, hotkeys, launches, or same-direction scroll stalls
      - A -> B -> A -> B ping-pong oscillation cycles
      - Global consecutive stalls (hard abort before wasting steps)
    """

    def __init__(self, max_consecutive_stalls: int = 4) -> None:
        self.max_consecutive_stalls = max_consecutive_stalls
        self.sig_stalls: dict[str, int] = {}
        self.recent_sigs: list[str] = []
        self.recent_changed: list[bool] = []
        self.consecutive_stalls = 0
        self.scroll_run = 0
        self.last_scroll_dir = ""

    @staticmethod
    def signature(action: dict, orig_w: int, orig_h: int) -> str:
        kind = str(action.get("action", "")).strip().lower()
        if kind == "drag":
            x1, y1 = norm_to_px(action.get("x", 500), action.get("y", 500), orig_w, orig_h)
            x2, y2 = norm_to_px(action.get("x2", 500), action.get("y2", 500), orig_w, orig_h)
            return f"drag:{x1 // 64},{y1 // 64}->{x2 // 64},{y2 // 64}"
        if kind in POINTER_ACTIONS:
            x, y = norm_to_px(action.get("x", 500), action.get("y", 500), orig_w, orig_h)
            if y >= orig_h * 0.78 and kind in ("click", "double_click"):
                # Collapse clicks along the same wide bottom message/input bar (zero boundary misses)
                return f"{kind}:bottom_input_{x // 320}"
            return f"{kind}:{x // 128},{y // 96}"
        if kind == "type":
            txt = str(action.get("text", "")).strip().lower()[:40]
            return f"type:{txt}"
        if kind == "hotkey":
            hk = "+".join(sorted(normalize_hotkey_set(action.get("keys"))))
            return f"hotkey:{hk}"
        if kind == "scroll":
            d = str(action.get("direction", "")).strip().lower()
            if not d:
                d = "up" if _safe_int(action.get("dy", -1), -1) > 0 else "down"
            return f"scroll:{d}"
        if kind == "open_app":
            return f"open_app:{str(action.get('name', '')).strip().lower()}"
        if kind == "open_url":
            return f"open_url:{str(action.get('url', '')).strip().lower()}"
        return kind

    def _is_ping_pong(self, sig: str) -> bool:
        # Detects A -> B -> A -> B (with at least the last return not progressing)
        if len(self.recent_sigs) >= 3:
            a, b, c = self.recent_sigs[-3], self.recent_sigs[-2], self.recent_sigs[-1]
            if a != b and c == a and sig == b:
                if not all(self.recent_changed[-2:]):
                    return True
        return False

    def is_blocked(self, action: dict, orig_w: int, orig_h: int) -> Tuple[bool, str]:
        kind = str(action.get("action", "")).strip().lower()
        if kind == "done":
            return False, ""
        sig = self.signature(action, orig_w, orig_h)
        stalls = self.sig_stalls.get(sig, 0)
        if stalls >= 2:
            if kind in ("click", "double_click"):
                y_px = norm_to_px(action.get("x", 500), action.get("y", 500), orig_w, orig_h)[1]
                if y_px >= orig_h * 0.78:
                    return True, (
                        f"You already clicked that bottom input box {stalls}x — it IS focused! "
                        "In a chat app, verify the top-right chat HEADER matches the requested recipient first (if not, switch chats!). "
                        "Only if it matches, emit action=\"type\" with press_enter=true."
                    )
            return True, f"Action '{sig}' already stalled {stalls}x with no progress — pick a DIFFERENT action type or location!"
        # Also catch hover-ripple loops where the exact same click cell repeats >= 3 times in last 5 steps
        if kind in POINTER_ACTIONS and self.recent_sigs[-5:].count(sig) >= 3:
            return True, (
                f"Action '{sig}' already ran 3+ times recently — STOP clicking that area! "
                "Switch strategy: click the top-left Search box to find the contact, or emit type if the right input is focused."
            )
        if self._is_ping_pong(sig):
            return True, f"Ping-pong cycle detected on '{sig}' — break the cycle with a different target or hotkey (esc/tab/ctrl+f/open_url)!"
        return False, ""

    def record(self, action: dict, orig_w: int, orig_h: int, changed: bool) -> str:
        kind = str(action.get("action", "")).strip().lower()
        sig = self.signature(action, orig_w, orig_h)
        self.recent_sigs.append(sig)
        self.recent_changed.append(changed)

        if kind == "scroll":
            d = sig.split(":", 1)[1]
            self.scroll_run = self.scroll_run + 1 if d == self.last_scroll_dir else 1
            self.last_scroll_dir = d
        else:
            self.scroll_run = 0
            self.last_scroll_dir = ""

        if changed:
            self.consecutive_stalls = 0
            # Clear stall counter for this signature once it succeeds, keep others decayed
            self.sig_stalls.pop(sig, None)
            if self.scroll_run >= 4:
                return "[SCREEN CHANGED] NOTE: scrolled 4x same direction — consider ctrl+f or clicking a visible result."
            if kind in POINTER_ACTIONS:
                return "[SCREEN CHANGED — target likely focused/activated; advance to NEXT step!]"
            return "[SCREEN CHANGED]"

        self.consecutive_stalls += 1
        stalls = self.sig_stalls.get(sig, 0) + 1
        self.sig_stalls[sig] = stalls
        if kind == "type":
            return f"[NO SCREEN CHANGE — STALL #{stalls}] Input NOT focused! Click the exact center of the input box (or use tab/open_url) FIRST."
        if kind in ("click", "double_click"):
            y_px = norm_to_px(action.get("x", 500), action.get("y", 500), orig_w, orig_h)[1]
            if y_px >= orig_h * 0.78:
                return (
                    f"[NO SCREEN CHANGE — STALL #{stalls}] That bottom message/input box IS ALREADY focused — do NOT click it again! "
                    "In a chat app, FIRST verify the right-pane chat HEADER matches the requested recipient (if not, click Search or their DM instead!). "
                    "Only if it matches, press hotkey ['ctrl','a'] if stale draft text is present, or emit action=\"type\" with press_enter=true."
                )
            return (
                f"[NO SCREEN CHANGE — STALL #{stalls}] If clicking an input/search box, it is likely ALREADY focused — "
                "try type immediately (do NOT click it again). If wrong/duplicated text is inside, press hotkey ['ctrl','a'] first."
            )
        if kind == "wait":
            return f"[NO SCREEN CHANGE — STALL #{stalls}] Stop waiting — act directly with open_url, open_app, or hotkey ['ctrl','r']."
        if kind in ("open_app", "open_url"):
            return f"[NO SCREEN CHANGE — STALL #{stalls}] Launch did not change the visible screen — try a different action or wait 1s once."
        if kind == "scroll":
            return f"[NO SCREEN CHANGE — STALL #{stalls}] Scroll hit edge/wrong area — try opposite direction, ctrl+f, or a visible link."
        return f"[NO SCREEN CHANGE — STALL #{stalls}] Try a different action."

    def should_abort(self) -> Tuple[bool, str]:
        if self.consecutive_stalls >= self.max_consecutive_stalls:
            return True, f"Stopped early: screen unchanged for {self.consecutive_stalls} consecutive actions"
        if len(self.recent_changed) >= 8 and sum(1 for c in self.recent_changed[-8:] if not c) >= 6:
            return True, "Stopped early: stuck loop (6 of last 8 actions made no visual progress)"
        return False, ""


class AuditLogger:
    MAX_BYTES = 5 * 1024 * 1024  # 5 MB automatic rotation

    def __init__(self, sandbox_dir: Path) -> None:
        self.sandbox_dir = sandbox_dir
        self.sandbox_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.sandbox_dir / "session_log.jsonl"
        self._lock = threading.Lock()

    def _rotate_if_large(self) -> None:
        try:
            if self.log_path.is_file() and self.log_path.stat().st_size >= self.MAX_BYTES:
                old = self.log_path.with_suffix(".jsonl.old")
                if old.exists():
                    old.unlink()
                self.log_path.replace(old)
        except OSError:
            pass

    def write(self, event: dict) -> None:
        record = {"ts": datetime.now(timezone.utc).isoformat(), **event}
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with self._lock:
            try:
                self._rotate_if_large()
                with self.log_path.open("a", encoding="utf-8") as f:
                    f.write(line)
            except OSError:
                pass
