<div align="center">
  <img src="assets/hero.svg" alt="FreeBrowse — Liquid Glass Local AI Browser and Desktop Agent" width="100%" />

  <br /><br />

  <p>
    <a href="LICENSE-MIT"><img src="https://img.shields.io/badge/License-MIT%20%7C%20Apache--2.0-2f7cf6?style=for-the-badge" alt="License: MIT OR Apache-2.0" /></a>
    <img src="https://img.shields.io/badge/Platform-Windows%2011-0f172a?style=for-the-badge&logo=windows11&logoColor=60a5fa" alt="Windows 11" />
    <img src="https://img.shields.io/badge/Python-3.12-0f172a?style=for-the-badge&logo=python&logoColor=34d399" alt="Python 3.12" />
    <img src="https://img.shields.io/badge/UI%20Deps-Zero-0f172a?style=for-the-badge" alt="Zero UI Dependencies" />
    <img src="https://img.shields.io/badge/LLM-Local%20Ollama%2064k-0f172a?style=for-the-badge" alt="Local Ollama 64k" />
    <img src="https://img.shields.io/badge/Protocols-CDP%20%2B%20BiDi%20%2B%20UIA-0f172a?style=for-the-badge" alt="CDP + BiDi + UIA" />
  </p>

  <p><strong>A minimal, floating Liquid Glass stadium pill for autonomous web browsing &amp; Windows desktop control — running 100% locally with zero mode buttons.</strong></p>

  <p>
    <a href="#-architecture">Architecture</a> ·
    <a href="#-benchmarks">Benchmarks</a> ·
    <a href="#-features">Features</a> ·
    <a href="#-quick-start">Quick Start</a> ·
    <a href="#-safety--controls">Safety</a> ·
    <a href="#-license">License</a>
  </p>
</div>

---

## Why FreeBrowse?

Most desktop/browser agents drown you in dashboards, cloud API keys, slow screenshot-only loops, or fragile single-browser hacks. **FreeBrowse** (codename *Hermes Skybar*) is a `12.53 MB` Windows overlay built with pure Python 3.12 `tkinter` + `ctypes` that stays out of your way until you type — then silently routes every prompt to the **fastest exact engine** on your machine.

All three engines share a single local **`qwen3.5-skybar:9b`** model pinned at **`65,536` context** (`OLLAMA_KEEP_ALIVE=15m`) so switching between Brave, Chrome, Zen/Firefox, and native Windows apps incurs **zero VRAM reload delay**.

---

## 🏗 Architecture

```mermaid
flowchart LR
    U["Liquid Glass Pill (app.py / HermesSkybar.exe)"] --> R["Zero-Button Auto-Router (9.92 µs)"]
    R -->|"Default / Brave / Chrome / DMs"| C["Hermes Browser Connect (-t browser,terminal,vision)"]
    R -->|"Explicit Zen / Firefox"| F["@mozilla/firefox-mcp (-t firefox,terminal,vision)"]
    R -->|"Native Apps & Window Mgmt"| W["windows-use 0.8.1 (.venv-wu)"]
    C -->|"DOM/CDP + 32×38 Cursor"| CB["Brave / Chrome"]
    F -->|"WebDriver BiDi (28 tools)"| FB["Zen / Firefox"]
    W -->|"UIA + Set-of-Mark"| WB["Paint / Explorer / Settings / OS"]
    C --> O["Local Ollama (qwen3.5-skybar:9b · 64k ctx · 100% GPU)"]
    F --> O
    W --> O
```

| Engine | Triggers | Protocol | Toolset Isolation |
| :--- | :--- | :--- | :--- |
| **Chromium** (`hermes_bridge.py`) | URLs, tabs, searches, Brave/Chrome, abstract DMs (`"message Alex"`) | CDP DOM + `see()` vision + `32×38` SVG cursor | `-t browser,terminal,vision` — excludes `mcp__firefox__*` (zero tool collision / lower prefill) |
| **Gecko** (`hermes_bridge.py`) | Explicit Zen / Firefox prompts (`"open zen and go to youtube"`) | WebDriver BiDi via `@mozilla/firefox-mcp` (`28` tools) | `-t firefox,terminal,vision` — isolated `--autoProfile` leaves daily Zen untouched |
| **Dual-Browser** | Prompts naming both Chromium & Zen/Firefox | Both engines side by side | `-t browser,firefox,terminal,vision` |
| **Desktop** (`wu_worker.py`) | Paint, Notepad, Explorer, Settings, OS/window controls | Windows UIA + Set-of-Mark + `LoopGuard` | Lazy-started `.venv-wu` worker kept warm after first desktop task |

---

## Benchmarks

<div align="center">
  <img src="assets/benchmarks.svg" alt="FreeBrowse Benchmark Graphs" width="100%" />
</div>

<sub>Measured 2026-12-30 on Windows 11 · RTX 5070 Ti Laptop GPU (12,227 MiB) · 16.6 GB RAM · qwen3.5-skybar:9b (6.9 GB, 100% GPU, 65,536 ctx, llamacpp) · Zen 1.28b (Gecko 162.0.2) · @mozilla/firefox-mcp v0.11.2.</sub>

### 1. Auto-Router Microbenchmark (`classify_backend` + `classify_browser_engine`)

| Metric | Result |
| :--- | ---: |
| Routing accuracy | **29 / 29 (100%)** |
| Average latency (500 passes × 29 prompts = 14,500 calls) | **9.92 µs / prompt** |
| Throughput | **100,791 prompts / sec** |

### 2. Local LLM Inference — Thinking Effort Sweep (`qwen3.5-skybar:9b` @ `64k` ctx)

Same structured JSON routing prompt (`max_tokens=1024`, warm GPU, zero model reload):

| Dropdown Mode | API `reasoning_effort` | Wall Time | Tokens | Speed | Reasoning Chars | Status |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| **Off** *(default)* | `none` | **0.75 s** *(avg of 0.73s, 0.76s)* | 39.5 | 53.0 tok/s | 0 | Valid JSON returned |
| **Low** | `low` | 16.42 s | 1,024 | 62.3 tok/s | 4,234 | Hit token cap in `<think>` |
| **Medium** | `medium` | 16.60 s | 1,024 | 61.7 tok/s | 4,384 | Hit token cap in `<think>` |
| **High** | `high` | 16.50 s | 1,024 | 62.1 tok/s | 4,300 | Hit token cap in `<think>` |

> Ollama's `/v1/chat/completions` ignores `think: false` — only `reasoning_effort: "none"` disables thinking. Because `Low`, `Medium`, and `High` behaved identically in practice (`~16.4–16.6s`), the UI exposes a simple **Think On / Off** toggle (`Off` = `none`, `On` = `medium`, **~22× faster** with `Off`).

### 3. Zen Browser WebDriver BiDi (`@mozilla/firefox-mcp`, headless)

| Operation | Latency | Notes |
| :--- | ---: | :--- |
| `initialize` (MCP stdio handshake) | **675 ms** | Protocol `2024-11-05` |
| `tools/list` | **7 ms** | `28` tools registered |
| `new_page("https://example.com")` | **1,924 ms** | Cold headless Zen BiDi launch + load |
| `get_page_text()` | **4 ms** | `944` chars extracted |
| `take_snapshot()` | **13 ms** | Full interactive DOM tree |
| `evaluate_script("() => document.title")` | **5 ms** | Verified `"Example Domain"` |
| `close_firefox_session()` | **139 ms** | Clean shutdown, `0` leftover PIDs |

### 4. Historical Chromium CDP Run Log & Footprint

| Metric | Value | Notes |
| :--- | ---: | :--- |
| Prior saved Chromium CDP batch logs | **32 / 39 entries** | Across 6 raw batch files (includes early pre-fix runs before `read_section` & AST guard fixes) |
| Prior passing task median / fastest | **42.8 s / 21.4 s** | Median `6.0` tool steps |
| Repository Python code | **8 files · 4,505 LOC** | Pure stdlib UI (`0` third-party pip deps) |
| Packaged `HermesSkybar.exe` | **12.53 MB** | `12,531,430` bytes · `930` Tcl/Tk entries · `22 KB` multi-size `.ico` |

---

## ✨ Features

- **Liquid Glass Stadium Pill** (`app.py`, `glass_icons.py`) — pure neutral SDF anti-aliased dark glass (`304 → 394 → 572px`), downward spring expansion, `WDA_EXCLUDEFROMCAPTURE` (invisible to screenshots/screen recordings).
- **Think Mode Toggle** — single-click pill chip beside `→` switches **Think Off** (`none`, fastest default) ↔ **Think On** (`medium`), persisted in `sandbox\skybar_prefs.json` (no dropdown needed since `low`/`medium`/`high` measured identically).
- **Hybrid DOM + Vision** — exact DOM refs first (`page_list`, `read_section`, `click_ref`, `fill_ref`, `take_snapshot`, `click_by_uid`), with `see()` / `screenshot_page` fallback and a visible `32×38` SVG cursor in Chromium.
- **Durable `GOAL.md` Anchor** — writes `sandbox\GOAL.md` before every run (`read_goal()` / `update_goal()` exposed in `browser_exec`, `SKYBAR_GOAL_FILE` passed to both backends) plus `proactive_prune_tokens: 24000` to keep long runs anchored.
- **Memory & Log Hardening** — LRU `_bg_cache` (`48` entries), `500`-line UI log cap, rotating logs (`skybar_live.log` @ `2 MB`, `session_log.jsonl` @ `5 MB`), Win32 single-instance mutex (`Local\HermesSkybarSingleInstance`).

---

## 🚀 Quick Start

### Prerequisites
- **Windows 11** + **Python 3.12** (only needed to run from source or rebuild the `.exe`)
- **Ollama** running locally with **`qwen3.5-skybar:9b`** (see included `Modelfile.skybar`)
- **Hermes Agent CLI** configured at `%LOCALAPPDATA%\hermes\config.yaml`:
  - `browser.real_profile_browser: brave` (`real_profile_pin: Default`, `headed: true`, `inactivity_timeout: 3600`). Switch to `chrome` to target Chrome's profile instead.
  - `mcp_servers.firefox` pointing to Node + `@mozilla/firefox-mcp` (`--firefoxPath "C:\Program Files\Zen Browser\zen.exe" --autoProfile`).
- **Optional Desktop Engine:** `.venv-wu\` with `windows-use 0.8.1` next to `wu_worker.py`.

### Run
- **Standalone EXE:** Double-click **`HermesSkybar.exe`** inside this folder (auto-starts Ollama with tuned env vars if stopped and enforces a single instance). Download from Releases or build locally below.
- **From source:** Double-click **`launch_skybar.bat`** or run `pythonw app.py`.

### Build `HermesSkybar.exe`
```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --noconsole `
  --name HermesSkybar --icon skybar.ico --distpath . --paths . app.py
```

> **Note:** `HermesSkybar.exe` bundles only the UI shell, auto-router, icon, and safety layer (`12.53 MB`). External runtimes (`Ollama`, `Hermes CLI`, `Node + @mozilla/firefox-mcp`, and `.venv-wu\`) remain separate so they update cleanly and avoid multi-GB decompression on launch.

---

## 🛡 Safety & Controls

| Trigger | Action |
| :--- | :--- |
| **`Esc`** anywhere | Instant emergency stop on the active backend |
| **`■`** button | Instant stop |
| Mouse at **top-left `(0, 0)`** for `0.35s` | Debounced hardware failsafe stop |

- Runs with **normal Windows user permissions** (never admin/elevated).
- All logs, `GOAL.md`, preferences, and `.venv-wu\` are gitignored — zero personal session data is ever committed.
- **Maintenance note:** Updating Hermes or reinstalling `@mozilla/firefox-mcp` may overwrite local patches (`browser_harness\run.py`, `tools\browser_use_cli.py`, `hermes_cli\browser_connect.py`, and `@mozilla/firefox-mcp\dist\index.js` Gecko `application.ini` detection).

---

## 📄 License

Dual-licensed under either of:

- **[MIT License](LICENSE-MIT)**
- **[Apache License, Version 2.0](LICENSE-APACHE)**

at your option.
