<div align="center">
  <img src="assets/hero.svg" alt="FreeBrowse — Privacy-First, 100% On-Device AI Browser and Desktop Agent" width="100%" />

  <br /><br />

  <p>
    <a href="LICENSE-MIT"><img src="https://img.shields.io/badge/License-MIT%20%7C%20Apache--2.0-2f7cf6?style=for-the-badge" alt="License: MIT OR Apache-2.0" /></a>
    <img src="https://img.shields.io/badge/AI%20Inference-100%25%20Local-059669?style=for-the-badge" alt="100% Local AI Inference" />
    <img src="https://img.shields.io/badge/API%20Keys-None-0f172a?style=for-the-badge" alt="No API Keys" />
    <img src="https://img.shields.io/badge/Telemetry-Disabled-0f172a?style=for-the-badge" alt="Telemetry Disabled" />
    <img src="https://img.shields.io/badge/Platform-Windows%2011-0f172a?style=for-the-badge&logo=windows11&logoColor=60a5fa" alt="Windows 11" />
    <img src="https://img.shields.io/badge/UI%20Deps-Zero-0f172a?style=for-the-badge" alt="Zero UI Dependencies" />
  </p>

  <p><strong>An AI browser &amp; desktop agent that refuses to phone home.</strong><br />
  No cloud LLM APIs. No telemetry. No remote browser relays. Every screenshot, DOM tree, prompt, and keystroke stays on your own GPU and disk.</p>

  <p>
    <a href="#-privacy-by-design">Privacy</a> ·
    <a href="#-architecture">Architecture</a> ·
    <a href="#benchmarks">Benchmarks</a> ·
    <a href="#-audit--stress-tests">Audit</a> ·
    <a href="#-quick-start">Quick Start</a> ·
    <a href="#-license">License</a>
  </p>
</div>

---

## 🔒 Privacy by Design

Giving an AI agent access to your browser and desktop shouldn't mean streaming your inbox, DMs, tabs, and screenshots to someone else's cloud. **FreeBrowse** (codename *Hermes Skybar*) is engineered so the entire agent loop runs **strictly on your machine**:

| Boundary | Where your data goes |
| :--- | :--- |
| **LLM reasoning & vision** | `127.0.0.1:11434` (local Ollama · `qwen3.5-skybar:9b` @ `64k` ctx) — **never sent to any cloud LLM** |
| **API keys & accounts** | **None required** — no sign-up, no subscription, no token bills |
| **Browser control** | Direct loopback **CDP** (Brave/Chrome) and **WebDriver BiDi** (Zen/Firefox) — no hosted browser farms |
| **Zen / Firefox profile** | Isolated `--autoProfile` under `~/.firefox-mcp/` — your daily Zen profile stays untouched |
| **Telemetry & analytics** | Explicitly disabled (`ANONYMIZED_TELEMETRY=false`, `WINDOWS_USE_TELEMETRY=false`, `POSTHOG_DISABLED=true`, `LITELLM_LOCAL_MODEL_COST_MAP=True`) |
| **Logs, prefs & goal state** | Local `sandbox\` only, auto-rotated (`2 MB` / `5 MB`) and gitignored |
| **UI dependencies** | **0** third-party Python packages — pure stdlib `tkinter` + `ctypes` (`12.54 MB` `.exe`) |
| **Privileges** | Standard Windows user permissions — **never** requests Administrator/UAC |

<sub>Honest note: websites you ask FreeBrowse to visit still connect directly from your browser like normal browsing, and initial setup downloads the runtime packages (`Ollama` model, `@mozilla/firefox-mcp`, `geckodriver`). Once installed, the agent itself sends zero prompts, DOM snapshots, or screenshots to any third-party AI service.</sub>

---

## 🏗 Architecture

All three local engines share one warm **`qwen3.5-skybar:9b`** model pinned at **`65,536` context** (`OLLAMA_KEEP_ALIVE=15m`), so switching between Brave, Chrome, Zen/Firefox, and native Windows apps incurs **zero VRAM reload delay**.

```mermaid
flowchart LR
    U["Liquid Glass Pill (HermesSkybar.exe)"] --> R["Local Auto-Router (9.92 µs)"]
    R -->|"Default / Brave / Chrome / DMs"| C["Hermes Browser Connect (-t browser,terminal,vision)"]
    R -->|"Explicit Zen / Firefox"| F["@mozilla/firefox-mcp (-t firefox,terminal,vision)"]
    R -->|"Native Apps & Window Mgmt"| W["windows-use 0.8.1 (.venv-wu)"]
    C -->|"Loopback CDP + 32×38 Cursor"| CB["Brave / Chrome"]
    F -->|"Loopback BiDi (28 tools)"| FB["Zen / Firefox (--autoProfile)"]
    W -->|"Local UIA + Set-of-Mark"| WB["VS Code / PowerShell / Paint / OS"]
    C --> O["127.0.0.1:11434 · Ollama (qwen3.5-skybar:9b · 100% GPU)"]
    F --> O
    W --> O
```

| Engine | Triggers | Local Protocol | Isolation |
| :--- | :--- | :--- | :--- |
| **Chromium** (`hermes_bridge.py`) | URLs, tabs, docs, GitHub, Brave/Chrome, DMs | Loopback CDP DOM + `see()` + `32×38` cursor | `-t browser,terminal,vision` — excludes `mcp__firefox__*` (zero collision / leaner prompts) |
| **Gecko** (`hermes_bridge.py`) | Explicit Zen / Firefox / LibreWolf prompts | Loopback WebDriver BiDi (`28` tools) | `-t firefox,terminal,vision` — isolated `--autoProfile` |
| **Dual-Browser** | Prompts naming both Chromium & Zen/Firefox | Both local engines side by side | `-t browser,firefox,terminal,vision` |
| **Desktop** (`wu_worker.py`) | VS Code, PowerShell, Paint, Explorer, Settings, window mgmt | Windows UIA + Set-of-Mark + `LoopGuard` | Lazy-started local `.venv-wu` worker, telemetry hard-off |

---

## Benchmarks

<div align="center">
  <img src="assets/benchmarks.svg" alt="FreeBrowse Benchmark Graphs" width="100%" />
</div>

<sub>Measured locally 2026-12-30 on Windows 11 · RTX 5070 Ti Laptop GPU (12,227 MiB) · 16.6 GB RAM · qwen3.5-skybar:9b (6.9 GB, 100% GPU, 65,536 ctx, llamacpp) · Zen 1.28b (Gecko 162.0.2) · @mozilla/firefox-mcp v0.11.2.</sub>

### 1. Local Agentic Coding Benchmark (`Think Off` vs `Think On`)

Real unit-tested Python tasks run locally (`exec` + assertions, `max_tokens=2048`, warm GPU):

| Task | Think **Off** (`none`) | Think **On** (`medium`) |
| :--- | ---: | ---: |
| `binary_search_bugfix` | **0.87 s** (`27` tok) · PASS | 31.74 s (`2,048` tok) · hit cap in `<think>` |
| `safe_url_validator` | **16.10 s** (`995` tok) · PASS | 33.33 s (`2,048` tok) · hit cap in `<think>` |
| `lru_bounded_cache` | **2.30 s** (`143` tok) · PASS | 32.96 s (`2,048` tok) · hit cap in `<think>` |
| **Total / Pass Rate** | **19.27 s · 3 / 3 (100%)** | 98.03 s · 0 / 3 (0%) |

> On `qwen3.5-skybar:9b`, **`Think Off`** (`reasoning_effort: "none"`) also beat `Low`/`Medium`/`High` on JSON action routing (**`0.75 s`** vs `16.42–16.60 s`, **~22× faster**). That's why the UI uses a simple **Think On / Off** toggle defaulting to **Off**.

### 2. Local Zen Browser Interactive BiDi E2E (`file://` HTML fixture)

| Step | Latency | Result |
| :--- | ---: | :--- |
| `new_page(file://...)` *(cold launch)* | **1,676 ms** | Loaded local test app (zero network) |
| `take_snapshot()` | **9 ms** | Parsed interactive input + button UIDs |
| `fill_by_uid("stress-ok-42")` | **33 ms** | Populated input field |
| `click_by_uid("Run")` | **23 ms** | Triggered JS click handler |
| `get_page_text()` | **2 ms** | Verified `"RAN:stress-ok-42"` |

<sub>Earlier cold lifecycle check: MCP `initialize` `675 ms`, `tools/list` (`28` tools) `7 ms`, `evaluate_script` `5 ms`, `close_firefox_session` `139 ms`. Prior saved Chromium CDP batch logs: `32 / 39` raw entries (including pre-fix runs), median `42.8 s`, fastest `21.4 s`, median `6.0` steps.</sub>

### 3. Footprint

| Metric | Value |
| :--- | ---: |
| Python codebase | **8 files · 4,873 LOC** |
| UI shell third-party pip deps | **0** (pure stdlib `tkinter` + `ctypes`) |
| Packaged `HermesSkybar.exe` | **12.54 MB** (`12,539,166` bytes · `930` Tcl/Tk entries) |

---

## 🛡 Audit & Stress Tests

Audited locally on `2026-12-30` — **0** unused imports, **0** unused constants, **0** bare `except:`, **0** `shell=True`, **0** `eval`/`exec`, **0** missing HTTP timeouts, **0** hardcoded user paths.

| Suite | Result |
| :--- | :--- |
| Adversarial & usability router (48 link/desktop + 53 prior fuzz prompts) | **48 / 48 & 53 / 53 (100%)** · `23.07 µs/prompt` fuzz |
| URL & safety fuzz (`javascript:`, `vbscript:`, `file://`, `data:`, CRLF, `\x1f`, empty host, bad port, bare `host:port`) | **41 / 41 blocked · 12 / 12 allowed · 0 warnings** |
| UIA address-bar extraction (full URLs, bare `localhost:port/path`, `?query`, `#hash`, COM errors) | **9 / 9 extracted · 10 / 10 rejected** |
| Live Zen BiDi multi-page link E2E (query+hash, HTTP 302 redirect, relative link, form submit) | **PASS (`5.58 s`)** |
| Live `wu_worker` + local LLM (`tools_patched=15`, 9/9 malformed stdin, verbatim URL recall) | **PASS (`3.07 s` verbatim URL)** |
| Concurrency & cancel guards (`_run_gen`, stale kill/log/`GOAL.md`, `BrokenPipeError`, `16T × 200` `AuditLogger`) | **PASS (10 / 10 rollout QA · 0 failures)** |
| Malformed LLM JSON / `NaN` / `Inf` / missing `drag` `x2,y2` / `LoopGuard` ping-pong & stall abort | **PASS** |
| `_filter_hermes_line()` ANSI / emoji / `🔌` MCP / 5,088 real log lines × 2 modes | **PASS** |

### Key Security & Reliability Fixes
- **Strict URL allowlist (`normalize_http_url`)** — blocks `vbscript:`, `javascript:`, `file://`, `data:`, CRLF/null/`\x1c`–`\x1f` control chars (checked before `.strip()`), empty hosts (`http://:80`), and out-of-range ports (`:99999`), while cleanly supporting bare dev links (`localhost:3000`, `127.0.0.1:8080/health`, `example.com:8080/api`).
- **Exact active-URL capture & anti-hallucination** — `read_browser_url_uia()` extracts bare `localhost:port/path`, `?query`, and `#hash` URLs non-intrusively; `app.py` persists them in `GOAL.md`; `hermes_bridge.py` and `wu_worker.py` sanitize CR/LF and inject the verbatim URL directly into the prompt (`3.07 s` exact recall in live test).
- **Zero-freeze & race-free run lifecycle** — offloads browser/UIA detection and automatic `_ensure_ollama_running()` cold-start (with `PATH` fallback) off the Tk thread; guards cancel/stop, `taskkill /F /T`, `GOAL.md`, live-log handles, and `BrokenPipeError` retries with monotonic `run_gen` and `expected_proc`.
- **Full-browser window-mgmt routing & worker hardening** — routes window minimize/maximize/resize/close for Chromium and Gecko to `windows-use`; clamps `max_steps`/`num_ctx`; matches browser names on word boundaries (ignoring `"edge case"`); guards `thought=None` across all `15` `windows-use` tools.
- **Ollama health check & thread-safe logging** — `is_ollama_alive()` performs real HTTP liveness checks; `AuditLogger` rotates under `threading.Lock()`.
- **Fail-safe input injection & dead-code removal** — `drag` releases `LEFTUP` in `try/finally`; `_type_unicode()` handles non-BMP emoji via UTF-16 surrogates; `_safe_int`/`_safe_float` prevent `NaN`/`Inf` crashes; `parse_action_json()` uses balanced `raw_decode`.

---

## ✨ Features

- **Liquid Glass Stadium Pill** (`app.py`, `glass_icons.py`) — pure neutral SDF anti-aliased dark glass (`310 → 400 → 578px`), downward spring expansion, `WDA_EXCLUDEFROMCAPTURE` (hidden from screenshots/recordings).
- **Think Mode Toggle** — single-click chip beside `→` switches **Think Off** (`none`, fastest default) ↔ **Think On** (`medium`), persisted locally in `sandbox\skybar_prefs.json`.
- **Hybrid DOM + Vision** — exact DOM refs first (`page_list`, `read_section`, `click_ref`, `fill_ref`, `take_snapshot`, `click_by_uid`), with `see()` / `screenshot_page` fallback and a visible `32×38` SVG cursor in Chromium.
- **Durable `GOAL.md` Anchor** — writes `sandbox\GOAL.md` before every run (`read_goal()` / `update_goal()` exposed in `browser_exec`, `SKYBAR_GOAL_FILE` passed to both backends) plus `proactive_prune_tokens: 24000`.
- **Bounded Local Memory & Logs** — LRU `_bg_cache` (`48` entries), `500`-line UI log cap, rotating logs (`skybar_live.log` @ `2 MB`, `session_log.jsonl` @ `5 MB`), Win32 single-instance mutex (`Local\HermesSkybarSingleInstance`).

---

## 🚀 Quick Start

### Prerequisites
- **Windows 11** + **Python 3.12** (only needed to run from source or rebuild the `.exe`)
- **Ollama** running locally on `127.0.0.1:11434` with **`qwen3.5-skybar:9b`** (see included `Modelfile.skybar`)
- **Hermes Agent CLI** configured at `%LOCALAPPDATA%\hermes\config.yaml`:
  - `browser.real_profile_browser: brave` (`real_profile_pin: Default`, `headed: true`, `inactivity_timeout: 3600`). Switch to `chrome` to target Chrome's profile instead.
  - `mcp_servers.firefox` pointing to Node + `@mozilla/firefox-mcp` (`--firefoxPath "C:\Program Files\Zen Browser\zen.exe" --autoProfile`).
- **Optional Desktop Engine:** `.venv-wu\` with `windows-use 0.8.1` next to `wu_worker.py`.

### Run & Build
- **Standalone EXE:** Double-click **`HermesSkybar.exe`** inside this folder (auto-starts local Ollama if stopped and enforces a single instance).
- **From source:** Double-click **`launch_skybar.bat`** or run `pythonw app.py`.
- **Rebuild EXE:**
  ```powershell
  python -m pip install pyinstaller
  python -m PyInstaller --noconfirm --clean --onefile --noconsole `
    --name HermesSkybar --icon skybar.ico --distpath . --paths . app.py
  ```

---

## Safety & Controls

- **`Esc`** anywhere, **`■`** button, or hold **mouse at top-left `(0, 0)` for `0.35s`** = instant emergency stop on the active local backend.
- **No elevated privileges** — always runs as your normal Windows user account.
- **Maintenance note:** Updating Hermes or reinstalling `@mozilla/firefox-mcp` may overwrite local patches (`browser_harness\run.py`, `tools\browser_use_cli.py`, `hermes_cli\browser_connect.py`, and `@mozilla/firefox-mcp\dist\index.js` Gecko `application.ini` detection).

---

## 📄 License

Dual-licensed under either of:

- **[MIT License](LICENSE-MIT)**
- **[Apache License, Version 2.0](LICENSE-APACHE)**

at your option.
