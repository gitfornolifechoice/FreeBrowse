"""Subprocess bridge to the installed Hermes Agent CLI (browser/web/terminal/skills)."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
from typing import Callable, Optional

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def find_hermes_exe() -> Optional[str]:
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidate = Path(local_app) / "hermes" / "bin" / "hermes.exe"
    if candidate.is_file():
        return str(candidate)
    return shutil.which("hermes")


class HermesRunner:
    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()

    def stop(self, expected_proc: Optional[subprocess.Popen] = None) -> None:
        with self._lock:
            if expected_proc is not None and self._proc is not expected_proc:
                return
            proc = self._proc
            self._proc = None
        if proc and proc.poll() is None:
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
                    proc.terminate()
                except Exception:
                    pass
        if proc and proc.stdout is not None:
            try:
                proc.stdout.close()
            except Exception:
                pass

    def run(
        self,
        prompt: str,
        model: str,
        sandbox_dir: Path,
        driver_mode: bool,
        cancel_event: threading.Event,
        on_line: Callable[[str], None],
        reasoning: str = "none",
        browser_engine: str = "chromium",
        active_browser: str = "",
        active_url: str = "",
    ) -> int:
        """Run Hermes Agent scoped to sandbox_dir and stream output lines.

        browser_engine:
          - 'chromium': Brave/Chrome/default via Hermes Browser Connect (-t browser,terminal,vision)
          - 'firefox':  Zen/Firefox via @mozilla/firefox-mcp BiDi (-t firefox,terminal,vision)
          - 'both':     Dual-browser prompts comparing/using both (-t browser,firefox,terminal,vision)
        """
        sandbox_dir.mkdir(parents=True, exist_ok=True)
        exe = find_hermes_exe()
        if not exe:
            on_line("Error: Hermes CLI executable not found.\n")
            return 127
        level = reasoning.strip().lower()
        if level not in ("none", "low", "medium", "high"):
            level = "none"
        engine = browser_engine.strip().lower()
        if engine not in ("chromium", "firefox", "both"):
            engine = "chromium"
        ctx_parts = []
        clean_ab = " ".join(str(active_browser or "").split())[:160]
        clean_url = " ".join(str(active_url or "").split())[:512]
        if clean_ab:
            ctx_parts.append(f"Active browser visibly open on screen: {clean_ab}")
        if clean_url:
            ctx_parts.append(
                f"EXACT active URL on screen right now: {clean_url} — use this EXACT URL verbatim for 'this link'/'this repo'; NEVER invent or recall another URL!"
            )
        screen_note = ("\n[" + " | ".join(ctx_parts) + "]") if ctx_parts else ""
        goal_path = sandbox_dir / "GOAL.md"
        if not goal_path.is_file():
            goal_path.write_text(
                f"# Active Goal\n{prompt.strip()}\n\n## Progress\n- [ ] Started\n",
                encoding="utf-8",
            )
        if engine == "firefox":
            toolsets = "firefox,terminal,vision"
            guided_prompt = (
                f"TASK (execute now in Zen/Firefox using mcp__firefox__* WebDriver BiDi tools): {prompt}{screen_note}\n"
                "[Call mcp__firefox__* tools directly (NEVER terminal echo). "
                "NEVER spawn a duplicate window — call mcp__firefox__list_pages FIRST and reuse any matching tab before calling mcp__firefox__new_page(url). "
                "Use mcp__firefox__take_snapshot + click_by_uid / fill_by_uid / get_page_text / evaluate_script / screenshot_page. "
                f"GOAL.md ({goal_path}) persists across compaction — keep progress updated on long tasks.]"
            )
        elif engine == "both":
            toolsets = "browser,firefox,terminal,vision"
            guided_prompt = (
                f"TASK (dual-browser — route carefully): {prompt}{screen_note}\n"
                "[Brave/Chrome/Chromium -> browser_exec (DOM/CDP, NO imports; copy FULL refs including leading letter like euefu23; globals: list_tabs, switch_tab, new_tab, goto_url, wait_for_load, page_info, page_list, page_text, read_section, read_goal, update_goal, click_ref, fill_ref, click_text, seek_video_end, see, click_at_xy, type_text, js). "
                "Zen/Firefox -> mcp__firefox__* (WebDriver BiDi: list_pages, new_page, navigate_page, select_page, take_snapshot, get_page_text, click_by_uid, fill_by_uid, evaluate_script, screenshot_page). "
                "NEVER use mcp__firefox__* for Brave/Chrome tasks. GOAL.md persists across compaction.]"
            )
        else:
            toolsets = "browser,terminal,vision"
            guided_prompt = (
                f"TASK (execute now in the visible browser — batch calls in ONE browser_exec when possible, e.g. new_tab(url); wait_for_load(); print(page_list()): {prompt}{screen_note}\n"
                "[NO imports needed. ALWAYS call the browser_exec TOOL (never the terminal tool!). Call list_tabs() FIRST and reuse any matching tab instead of opening duplicate tabs/windows — NEVER use terminal echo to ask questions. "
                "Copy the FULL ref string from page_list() INCLUDING its leading letter (e.g. 'euefu23', NOT 'uefu23'!). "
                "GOAL.md persists across compaction: call read_goal() after any compaction and update_goal('...') at milestones. "
                "Globals: list_tabs, switch_tab, new_tab, goto_url, wait_for_load, page_info, page_list, page_text, read_section, read_goal, update_goal, click_ref, fill_ref, click_text, seek_video_end, see, click_at_xy, type_text, js]"
            )
        cmd = [exe, "-m", model, "--in", str(sandbox_dir), "-t", toolsets, "--reasoning", level]
        if driver_mode:
            # Skip interactive confirmation prompts for fast autonomous browser turns
            cmd.append("--yolo")
        cmd += ["chat", "-q", guided_prompt]

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env["NO_COLOR"] = "1"
        env["TERM"] = "dumb"
        env["OLLAMA_HOST"] = "127.0.0.1:11434"
        env["OLLAMA_KEEP_ALIVE"] = "15m"
        env["SKYBAR_GOAL_FILE"] = str(goal_path)

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with self._lock:
            proc = subprocess.Popen(
                cmd,
                cwd=str(sandbox_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                bufsize=1,
                creationflags=creationflags,
            )
            self._proc = proc

        try:
            assert proc.stdout is not None
            try:
                for line in proc.stdout:
                    if cancel_event.is_set():
                        self.stop(expected_proc=proc)
                        return -1
                    clean = _ANSI_RE.sub("", line).replace("\r", "")
                    if clean.strip():
                        on_line(clean)
            except (ValueError, OSError):
                if cancel_event.is_set():
                    return -1
                raise
            proc.wait()
            return int(proc.returncode or 0)
        finally:
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:
                pass
            with self._lock:
                if self._proc is proc:
                    self._proc = None
