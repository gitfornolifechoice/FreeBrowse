# Hermes Skybar

Minimal **Liquid Glass** floating stadium pill (`Control computer`) inspired by OpenAI Skydive. Zero third-party Python dependencies for the UI shell, zero mode buttons, always in `DRIVER` mode.

## 3-Engine Zero-Button Auto-Router
All engines share **`qwen3.5-skybar:9b`** pinned at **`65536` ctx** on Ollama (`OLLAMA_KEEP_ALIVE=15m`) so switching between web browsers and desktop apps incurs **zero VRAM reload delay**:

- **Brave / Chrome / Default Web → Hermes Agent Browser Connect (Chromium DOM/CDP)** via [hermes_bridge.py](hermes_bridge.py) (`-t browser,terminal,vision --reasoning <lvl> --yolo`).
  - Handles URLs, tabs, searches, GitHub, YouTube, Gmail, and abstract DMs (`"message <name>"` checks open tabs first, defaults to Telegram Web, verifies exact DM header).
  - **Isolated from Firefox MCP:** `-t browser,terminal,vision` excludes `mcp__firefox__*` on default/Chromium runs for zero tool collisions and lower prompt token overhead.
  - **Hybrid DOM + Vision:** real DOM refs (`list_tabs`, `switch_tab`, `page_list`, `page_text`, `read_section`, `click_ref`, `fill_ref`, `click_text`, `seek_video_end`) + `see()` native screenshot fallback + live `32×38` SVG cursor & auto-dismissed dialogs.
  - Configured in `%LOCALAPPDATA%\hermes\config.yaml` (`browser.real_profile_browser: brave`, `real_profile_pin: Default`, `headed: true`, `inactivity_timeout: 3600`). To target Chrome's profile instead, change `real_profile_browser: chrome`.
- **Zen / Firefox → `@mozilla/firefox-mcp` (WebDriver BiDi MCP)** via [hermes_bridge.py](hermes_bridge.py) (`-t firefox,terminal,vision --reasoning <lvl> --yolo`).
  - Uses Mozilla's official WebDriver BiDi MCP server (`28` tools: `list_pages`, `new_page`, `navigate_page`, `select_page`, `take_snapshot`, `get_page_text`, `click_by_uid`, `fill_by_uid`, `evaluate_script`, `screenshot_page`, etc.).
  - Configured in `config.yaml` under `mcp_servers.firefox` pointing to `C:\Program Files\Zen Browser\zen.exe` with `--autoProfile` (isolated persistent profile in `~/.firefox-mcp/`, leaving your daily Zen profile untouched).
  - **Dual-browser prompts** mentioning both Chromium and Zen/Firefox automatically receive `-t browser,firefox,terminal,vision`.
  - Note: `@mozilla/firefox-mcp/dist/index.js` is patched to read `[Gecko] MinVersion` from `application.ini` so Zen Browser's branding version (`1.28b`) resolves to Gecko `162.0.2`.
- **Native Windows Desktop & Window Controls → `windows-use 0.8.1`** via [wu_worker.py](wu_worker.py) (`.venv-wu`, lazy-started on the first desktop prompt and kept warm afterward).
  - Handles native apps (Paint, Notepad, Calculator, File Explorer, Settings, Task Manager, PowerShell/CMD, VS Code, Spotify, VLC, Telegram/Discord Desktop) and OS/window actions (drawing/dragging, volume, dark mode, minimize/maximize/resize windows, folders, screenshots).
  - Uses Windows UIA + Set-of-Mark annotated vision + `LoopGuard` + `WatchDog`, with LiteLLM remote cost-map fetch and telemetry disabled.

## UI, Memory & Reliability
- **UI shell:** [app.py](app.py) + [glass_icons.py](glass_icons.py) — Python 3.12 `tkinter`, neutral SDF anti-aliased Liquid Glass stadium pill (`304→394→572px`, expands downward with spring animation, `WDA_EXCLUDEFROMCAPTURE`).
- **Thinking effort dropdown:** hover/click the chip next to `→` to switch `Off` (`none`, fastest default) / `Low` / `Medium` / `High`, persisted in `sandbox\skybar_prefs.json`.
- **Durable `GOAL.md` anchor & pruning:** each run writes `sandbox\GOAL.md` (`read_goal()` / `update_goal()` exposed in `browser_exec`, `SKYBAR_GOAL_FILE` passed to both backends) alongside `proactive_prune_tokens: 24000` in `config.yaml`.
- **Real-time logs & bounds:** `DEBUG_LOGS = True` streams live thoughts/timings/errors into the popover and rotates `sandbox\skybar_live.log` at `2 MB` (`session_log.jsonl` at `5 MB`); LRU `_bg_cache` (`48`), capped log buffer (`500` lines), Win32 single-instance mutex.

## Safety & Controls
- **`Esc`** anywhere, **`■`** button, or hold **mouse at top-left `(0, 0)` for `0.35s`** = emergency stop on the active backend.
- Runs with **normal Windows user permissions** (never admin/elevated).
- **Maintenance note:** Future `hermes` updates or `npm install -g @mozilla/firefox-mcp` reinstalls may overwrite patched files (`browser_harness\run.py`, `tools\browser_use_cli.py`, `hermes_cli\browser_connect.py`, and `@mozilla/firefox-mcp\dist\index.js`).

## Launch
- **Standalone EXE (recommended):** Double-click **`HermesSkybar.exe`** (auto-starts local Ollama with tuned env vars if stopped, resolves `sandbox\`, `.venv-wu\`, and `wu_worker.py` relative to the `.exe` folder, and enforces a single instance).
  - Note: `HermesSkybar.exe` (`~12.5 MB`) compiles the UI shell, router, icon, and safety layer. External engines stay separate so they update cleanly and avoid multi-GB decompression on launch: **Ollama** (`qwen3.5-skybar:9b`), **Hermes CLI**, **Node + `@mozilla/firefox-mcp`**, and **`.venv-wu\`** (`710.9 MB` `windows-use 0.8.1`). Keep `HermesSkybar.exe` inside this folder so it finds `.venv-wu\` and `wu_worker.py`.
- **Script fallback:** Double-click `launch_skybar.bat`.
- **Rebuild the EXE:**
  ```powershell
  python -m PyInstaller --noconfirm --clean --onefile --noconsole --name HermesSkybar --icon skybar.ico --distpath . --paths . app.py
  ```

## License
Dual-licensed under either of:
- [MIT License](LICENSE-MIT)
- [Apache License, Version 2.0](LICENSE-APACHE)

at your option.
