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
    <a href="#benchmarks">Benchmarks</a> ·
    <a href="#-audit--stress-tests">Audit &amp; Stress Tests</a> ·
    <a href="#-features">Features</a> ·
    <a href="#-quick-start">Quick Start</a> ·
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
    W -->|"UIA + Set-of-Mark"| WB["VS Code / PowerShell / Paint / OS"]
    C --> O["Local Ollama (qwen3.5-skybar:9b · 64k ctx · 100% GPU)"]
    F --> O
    W --> O
```

| Engine | Triggers | Protocol | Toolset Isolation |
| :--- | :--- | :--- | :--- |
| **Chromium** (`hermes_bridge.py`) | URLs, tabs, docs, GitHub, Brave/Chrome, abstract DMs | CDP DOM + `see()` vision + `32×38` SVG cursor | `-t browser,terminal,vision` — excludes `mcp__firefox__*` (zero collision / lower prefill) |
| **Gecko** (`hermes_bridge.py`) | Explicit Zen / Firefox / LibreWolf prompts | WebDriver BiDi via `@mozilla/firefox-mcp` (`28` tools) | `-t firefox,terminal,vision` — isolated `--autoProfile` leaves daily Zen untouched |
| **Dual-Browser** | Prompts naming both Chromium & Zen/Firefox | Both engines side by side | `-t browser,firefox,terminal,vision` |
| **Desktop** (`wu_worker.py`) | VS Code, PowerShell, Paint, Explorer, Settings, window mgmt | Windows UIA + Set-of-Mark + `LoopGuard` | Lazy-started `.venv-wu` worker kept warm after first desktop task |

---

## Benchmarks

<div align="center">
  <img src="assets/benchmarks.svg" alt="FreeBrowse Benchmark Graphs" width="100%" />
</div>

<sub>Measured 2026-12-30 on Windows 11 · RTX 5070 Ti Laptop GPU (12,227 MiB) · 16.6 GB RAM · qwen3.5-skybar:9b (6.9 GB, 100% GPU, 65,536 ctx, llamacpp) · Zen 1.28b (Gecko 162.0.2) · @mozilla/firefox-mcp v0.11.2.</sub>

### 1. Agentic Coding Benchmark (`Think Off` vs `Think On`)

Real unit-tested Python tasks executed automatically (`exec` + assertions, `max_tokens=2048`, warm GPU):

| Task | Think **Off** (`none`) | Think **On** (`medium`) |
| :--- | ---: | ---: |
| `binary_search_bugfix` | **0.87 s** (`27` tok) · PASS | 31.74 s (`2,048` tok) · hit cap in `<think>` |
| `safe_url_validator` | **16.10 s** (`995` tok) · PASS | 33.33 s (`2,048` tok) · hit cap in `<think>` |
| `lru_bounded_cache` | **2.30 s** (`143` tok) · PASS | 32.96 s (`2,048` tok) · hit cap in `<think>` |
| **Total / Pass Rate** | **19.27 s · 3 / 3 (100%)** | 98.03 s · 0 / 3 (0%) |

> On `qwen3.5-skybar:9b`, **`Think Off`** (`reasoning_effort: "none"`) also beat `Low`/`Medium`/`High` on JSON action routing (**`0.75 s`** vs `16.42–16.60 s`, **~22× faster**). That's why the UI uses a simple **Think On / Off** toggle defaulting to **Off**.

### 2. Zen Browser Interactive BiDi E2E (`@mozilla/firefox-mcp`, local HTML fixture)

| Step | Latency | Result |
| :--- | ---: | :--- |
| `new_page(file://...)` *(cold launch)* | **1,676 ms** | Loaded local test app |
| `take_snapshot()` | **9 ms** | Parsed interactive input + button UIDs |
| `fill_by_uid("stress-ok-42")` | **33 ms** | Populated input field |
| `click_by_uid("Run")` | **23 ms** | Triggered JS click handler |
| `get_page_text()` | **2 ms** | Verified `"RAN:stress-ok-42"` |

<sub>Earlier cold lifecycle check: MCP `initialize` `675 ms`, `tools/list` (`28` tools) `7 ms`, `evaluate_script` `5 ms`, `close_firefox_session` `139 ms`. Prior saved Chromium CDP batch logs: `32 / 39` raw entries (including pre-fix runs), median `42.8 s`, fastest `21.4 s`, median `6.0` steps.</sub>

### 3. Footprint

| Metric | Value |
| :--- | ---: |
| Python codebase | **8 files · 4,396 LOC** |
| UI shell third-party pip deps | **0** (pure stdlib `tkinter` + `ctypes`) |
| Packaged `HermesSkybar.exe` | **12.53 MB** (`12,529,404` bytes · `930` Tcl/Tk entries) |

---

## 🛡 Audit & Stress Tests

Ran a static AST/security audit + adversarial stress suite on `2026-12-30` — **0** unused imports, **0** unused constants, **0** bare `except:`, **0** `shell=True`, **0** `eval`/`exec`, **0** missing HTTP timeouts.

| Suite | Result |
| :--- | :--- |
| Adversarial & coding router (53 prompts incl. 10 KB fuzz, unicode, prompt injection) | **53 / 53 (100%)** · `23.07 µs/prompt` (`9.92 µs` on normal 29-case set) |
| URL & safety fuzz (`javascript:`, `vbscript:`, `file://`, `data:`, CRLF, null byte, overlay self-click) | **17 / 17 blocked · 4 / 4 allowed · self-click blocked** |
| Malformed LLM JSON / `NaN` / `Inf` / missing `drag` `x2,y2` / `LoopGuard` ping-pong & stall abort | **PASS** |
| `AuditLogger` concurrent rotation race (8 threads × 250 writes across `MAX_BYTES`) | **PASS (0 errors, valid JSONL)** |
| `_filter_hermes_line()` ANSI / emoji / `🔌` MCP / 5 KB line fuzz | **PASS (18 × 2 modes)** |

### Key Bugs Fixed in Audit
- **`_ensure_ollama_running()` never launched Ollama** because `ollama_client.list_models()` returned fallback model names when port `11434` was down — added real HTTP `is_ollama_alive()`.
- **`AuditLogger` rotation race** under concurrent writes — guarded rotate + append with `threading.Lock()`.
- **`open_url` scheme bypass** (`vbscript:foo.bar`, CRLF/null bytes, empty hosts) — replaced ad-hoc prefix checks with shared strict `normalize_http_url()` using `urllib.parse.urlparse`.
- **`drag` mixed pixel/normalized defaults & stuck mouse risk** — fixed `x2`/`y2` defaults to normalized coords and wrapped `LEFTDOWN`→`LEFTUP` in `try/finally`.
- **Non-BMP emoji typing & `NaN`/`Inf` crashes** — UTF-16 surrogate encoding in `_type_unicode()`, `_safe_float`/`_safe_int` guards across `safety.py` and `win_screen.py`.
- **`parse_action_json` multi-object & float missing-`y` typos** — added balanced `raw_decode` scanning and float repair regex.
- **`wu_worker.py` crash on non-dict JSON stdin** — added `isinstance(req, dict)` guard.
- **Dead code cleanup** — removed unused `capture_screen_png` import and unused constants (`DWMWA_CAPTION_COLOR`, `ACCENT_ENABLE_BLURBEHIND`, `PILL_W`, `PILL_H`, `MODE_SANDBOX`).

---

## ✨ Features

- **Liquid Glass Stadium Pill** (`app.py`, `glass_icons.py`) — pure neutral SDF anti-aliased dark glass (`310 → 400 → 578px`), downward spring expansion, `WDA_EXCLUDEFROMCAPTURE`.
- **Think Mode Toggle** — single-click chip beside `→` switches **Think Off** (`none`, fastest default) ↔ **Think On** (`medium`), persisted in `sandbox\skybar_prefs.json`.
- **Hybrid DOM + Vision** — exact DOM refs first (`page_list`, `read_section`, `click_ref`, `fill_ref`, `take_snapshot`, `click_by_uid`), with `see()` / `screenshot_page` fallback and a visible `32×38` SVG cursor in Chromium.
- **Durable `GOAL.md` Anchor** — writes `sandbox\GOAL.md` before every run (`read_goal()` / `update_goal()` exposed in `browser_exec`, `SKYBAR_GOAL_FILE` passed to both backends) plus `proactive_prune_tokens: 24000`.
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

### Run & Build
- **Standalone EXE:** Double-click **`HermesSkybar.exe`** inside this folder (auto-starts Ollama if stopped and enforces a single instance).
- **From source:** Double-click **`launch_skybar.bat`** or run `pythonw app.py`.
- **Rebuild EXE:**
  ```powershell
  python -m pip install pyinstaller
  python -m PyInstaller --noconfirm --clean --onefile --noconsole `
    --name HermesSkybar --icon skybar.ico --distpath . --paths . app.py
  ```

---

## Safety & Controls

- **`Esc`** anywhere, **`■`** button, or hold **mouse at top-left `(0, 0)` for `0.35s`** = emergency stop on the active backend.
- Runs with **normal Windows user permissions** (never admin/elevated).
- **Maintenance note:** Updating Hermes or reinstalling `@mozilla/firefox-mcp` may overwrite local patches (`browser_harness\run.py`, `tools\browser_use_cli.py`, `hermes_cli\browser_connect.py`, and `@mozilla/firefox-mcp\dist\index.js` Gecko `application.ini` detection).

---

## 📄 License

Dual-licensed under either of:

- **[MIT License](LICENSE-MIT)**
- **[Apache License, Version 2.0](LICENSE-APACHE)**

at your option.
