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

  <p><strong>A privacy-first local AI browser &amp; desktop agent for Windows 11 — powered by Ollama, Chrome DevTools Protocol (CDP), WebDriver BiDi (Zen/Firefox), and Windows UI Automation.</strong><br />
  No cloud LLM APIs. No telemetry. No remote browser relays. Every screenshot, DOM tree, prompt, and keystroke stays on your own GPU and disk.</p>

  <p>
    <a href="#-privacy-by-design">Privacy</a> ·
    <a href="#-architecture">Architecture</a> ·
    <a href="#-setup">Setup</a> ·
    <a href="#-how-to-run">How to Run</a> ·
    <a href="#-safety-limits">Safety Limits</a> ·
    <a href="#benchmarks">Measured Results</a> ·
    <a href="#-known-failures--not-run">Known Failures</a> ·
    <a href="CONTRIBUTING.md">Contributing</a> ·
    <a href="CHANGELOG.md">Changelog</a> ·
    <a href="#-license">License</a>
  </p>
</div>

---

## 🔒 Privacy by Design

**FreeBrowse** (codename *Hermes Skybar*) runs the entire agent loop **locally on Windows 11**:

| Boundary | Where your data goes |
| :--- | :--- |
| **LLM reasoning & vision** | `127.0.0.1:11434` (local Ollama · `qwen3.5-skybar:9b` @ `65,536` ctx) — no cloud LLM APIs |
| **API keys & accounts** | None required |
| **Browser control** | Direct loopback **CDP** (Brave/Chrome) and **WebDriver BiDi** (Zen/Firefox) |
| **Hermes gateway link** | Loopback WebSocket (`hermes-gateway-v1` via `hermes gateway attach --start --json`), pure-stdlib RFC6455 client |
| **Zen / Firefox profile** | Isolated `--autoProfile` under `~/.firefox-mcp/` (daily Zen profile untouched) |
| **Telemetry & analytics** | Disabled (`ANONYMIZED_TELEMETRY=false`, `WINDOWS_USE_TELEMETRY=false`, `POSTHOG_DISABLED=true`, `LITELLM_LOCAL_MODEL_COST_MAP=True`) |
| **Logs, prefs & goal state** | Local `sandbox\` only, auto-rotated (`2 MB` / `5 MB`) and gitignored |
| **UI dependencies** | `0` third-party Python packages — stdlib `tkinter` + `ctypes` |
| **Privileges** | Standard Windows user permissions — never requests Administrator/UAC |

<sub>Websites you ask FreeBrowse to visit still connect directly from your browser like normal browsing, and initial setup downloads runtime packages (`Ollama` model, `@mozilla/firefox-mcp`, `geckodriver`). Once installed, the agent sends zero prompts, DOM snapshots, or screenshots to any third-party AI service.</sub>

---

## 🏗 Architecture

All local engines share one warm **`qwen3.5-skybar:9b`** model (`OLLAMA_KEEP_ALIVE=15m`, `OLLAMA_CONTEXT_LENGTH=65536`):

```mermaid
flowchart LR
    U["Liquid Glass Pill + Popover (app.py)"] --> R["Local Auto-Router"]
    R -->|"Default / Brave / Chrome / DMs"| C["Hermes WS Bridge (toolsets: browser, terminal)"]
    R -->|"Explicit Zen / Firefox"| F["@mozilla/firefox-mcp (toolset: firefox)"]
    R -->|"Native Apps & Window Mgmt"| W["windows-use 0.8.1 (.venv-wu)"]
    C -->|"Loopback CDP"| CB["Brave / Chrome"]
    F -->|"Loopback BiDi (28 tools)"| FB["Zen / Firefox (--autoProfile)"]
    W -->|"Local UIA + Set-of-Mark"| WB["VS Code / PowerShell / Paint / OS"]
    C --> O["127.0.0.1:11434 · Ollama (qwen3.5-skybar:9b)"]
    F --> O
    W --> O
```

| Component | Role | Details |
| :--- | :--- | :--- |
| `app.py` | Floating UI & auto-router | Shows current `STEP`, dedicated `FINAL ANSWER` card, `Stop` button (pill + popover), and fail-closed `Allow`/`Deny` prompt bar |
| `hermes_bridge.py` | Persistent Hermes WS client | Reuses one gateway WebSocket across tasks, creates a fresh `session_id` per task (`reset_session=True`), defaults to `reasoning="none"`, keeps approvals ON (`driver_mode=False`), interrupts immediately via `session.interrupt` |
| `wu_worker.py` | Native desktop worker | Windows UIA + Set-of-Mark via `.venv-wu` (`windows-use 0.8.1`), lazy-started, telemetry disabled |
| `safety.py` | Local guardrails & audit | `LoopGuard`, strict `normalize_http_url()`, `AuditLogger` (`sandbox\session_log.jsonl`) |

<sub>Upstream Hermes v1.1.2 quirk: `-t browser` alone hides `browser_exec` (`tools/browser_use_cli.py:1351`), so `hermes_bridge.py` sends `["browser", "terminal"]` (omitting `vision`) for Chromium web tasks.</sub>

---

## 🛠 Setup

### Prerequisites
- **Windows 11** + **Python 3.12** (needed to run from source, run tests, or rebuild the `.exe`)
- **Ollama** listening on `127.0.0.1:11434` with **`qwen3.5-skybar:9b`** (see included `Modelfile.skybar`)
- **Hermes Agent CLI** v1.1.2 configured at `%LOCALAPPDATA%\hermes\config.yaml`:
  - `browser.real_profile_browser: brave` (`real_profile_pin: Default`, `headed: true`, `inactivity_timeout: 3600`). Switch to `chrome` to target Chrome instead.
  - `mcp_servers.firefox` pointing to Node + `@mozilla/firefox-mcp` (`--firefoxPath "C:\Program Files\Zen Browser\zen.exe" --autoProfile`).
- **Optional Desktop Engine:** `.venv-wu\` with `windows-use 0.8.1` next to `wu_worker.py`.

### Rebuild `HermesSkybar.exe`
```powershell
python -m pip install pyinstaller
python -m PyInstaller --noconfirm --clean --onefile --noconsole `
  --name HermesSkybar --icon skybar.ico --distpath . --paths . app.py
```

---

## ▶ How to Run

- **From source (includes latest uncommitted `app.py` and `hermes_bridge.py` changes):**
  ```powershell
  pythonw app.py
  ```
  or double-click `launch_skybar.bat`.
- **Standalone executable:** Double-click `HermesSkybar.exe` (single-instance mutex `Local\HermesSkybarSingleInstance`; auto-starts local Ollama if stopped).
  - **Note:** The checked-in `HermesSkybar.exe` (`12,539,166` bytes, built `2026-12-30 09:53:08`) predates the current uncommitted edits to `app.py` and `hermes_bridge.py`. Rebuild before distributing.
- **UI & approval mock-agent test suite (no Ollama / browser / Hermes needed):**
  ```powershell
  python -u sandbox\test_app_mock_agent.py
  ```

---

## 🛡 Safety Limits

- **Emergency Stop:** Press **`Esc`** anywhere, click **`Stop`** in the popover header or the red **`■`** button on the pill, or hold the **cursor at top-left `(0, 0)` for `0.35s`** (`7 × 50ms`). Stop sets `cancel_event`, denies any pending approval prompt immediately, and interrupts/stops the active backend.
- **Risky-action approvals (fail-closed):**
  - Hermes WebSocket runs default to `driver_mode=False` (approvals ON; never sends `yolo=True`).
  - `app.py` wires `on_approval` to explicit **`Allow`** / **`Deny`** buttons (no global `Tab` auto-confirm hotkey).
  - Default decision is always **`deny`**: closing the prompt (`×`, `WM_DELETE_WINDOW`, destroyed popover), leaving it unanswered past **`60.0s`** (`APPROVAL_TIMEOUT_SECONDS`), pressing **`Stop`**/`Esc`, stale `req_id`, cancelled run, or exception all resolve to **`deny`**.
- **Driver-loop fallback:** `safety.CONFIRM_RISKY_ACTIONS` is enabled (`True` in `safety.py`, line 25), so risky hotkeys, long pastes (`>500` chars), and messaging Enter submits go through the same `Allow`/`Deny` gate. (`wu_worker.py` does not yet have an interactive Allow/Deny handshake for its native desktop tools.)
- **URL allowlist:** `normalize_http_url()` allows only valid `http://` and `https://` URLs (including bare `localhost:port/path` dev URLs) and blocks `javascript:`, `vbscript:`, `file://`, `data:`, control characters, empty hosts, and out-of-range ports.
- **Localhost-only auto-approve:** `--auto-approve` in the benchmark harness (`hybrid_agent.py`) is refused on any non-localhost URL (`127.0.0.1`, `localhost`, `::1`).
- **Context & step caps:** `DEFAULT_MAX_STEPS = 30`, `LoopGuard` stall/ping-pong abort, fresh Hermes `session_id` per task, `sandbox\GOAL.md` persisted across compaction, `48`-entry image LRU cache, `500`-line UI log cap, rotating logs (`2 MB` / `5 MB`).
- **No elevated privileges:** Always runs under your standard Windows account.
- **Upstream patch note:** Updating Hermes or reinstalling `@mozilla/firefox-mcp` may overwrite local patches in `browser_harness\run.py`, `tools\browser_use_cli.py`, `hermes_cli\browser_connect.py`, and `@mozilla/firefox-mcp\dist\index.js`.

---

## Benchmarks

<div align="center">
  <img src="assets/benchmarks.svg" alt="FreeBrowse Benchmark Graphs" width="100%" />
</div>

<sub>All numbers below come directly from saved local run artifacts on Windows 11 · RTX 5070 Ti Laptop GPU (`12,227 MiB` VRAM) · `qwen3.5-skybar:9b` (`65,536` ctx) · measured `2026-12-30`.</sub>

### 1. Persistent Hermes WS Bridge (Wikipedia Hyderabad: 3× cold, 3× warm)

| Mode | Before (`hermes_wiki_before.json`) | After (`hermes_wiki_after.json`) |
| :--- | :--- | :--- |
| **Cold** (avg / median, min–max) | `46.14s` / `42.62s` (`42.61–53.19s`) · `3/3` ok | `44.49s` / `41.77s` (`35.1–56.61s`) · `3/3` ok |
| **Warm** (avg / median, min–max) | `25.14s` / `25.97s` (`23.33–26.12s`) · `3/3` ok | **`13.31s` / `12.02s`** (`11.94–15.96s`) · `3/3` ok |

### 2. Localhost 120-Task Browser Harness (`hybrid_agent.py`, `think=False`)

| Run Artifact | Pass | Strict (0 dups, `rc=0`) | Dups | Avg / Median | Total | Wait (s) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `final_120.json` (baseline) | `115/120` | `108/120` | `16` | `6.93s` / `5.9s` | `832.2s` | `110.781` |
| `phase1_c3_120.json` (dup guard + goal check + wait-for-change) | `120/120` | `120/120` | `0` | `5.75s` / `4.7s` | `689.4s` | `46.747` |
| `step6_donecheck_120.json` (validation + find + icon labels + done check) | `120/120` | `120/120` | `0` | `6.03s` / `5.0s` | `723.7s` | `47.099` |

### 3. 20-Task Phase Timing Optimization (`perf20_*.json`, 65 steps)

| Run Artifact | Strict | Avg / Median | Total | `llm_s` | `wait_s` | `shot_s` |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| `perf20_base.json` | `20/20` | `5.86s` / `5.4s` | `117.2s` | `73.435` | `7.718` | `3.685` |
| `perf20_fix1.json` (0.65× CDP JPEG `q=72`) | `20/20` | `5.02s` / `4.35s` | `100.4s` | `56.883` | `7.744` | `3.342` |
| `perf20_fix3.json` (+ wait-for-change `200ms`/`25ms`) | `20/20` | `5.03s` / `4.55s` | `100.6s` | `60.102` | `3.977` | `3.137` |

### 4. Hard30 Local Suite (Single Run, Zero Tuning — `hard30_results.json`)

Strict checks written before running; isolated headless Brave (`Chrome/159.0.8154.113`); `hybrid_agent.py` frozen (`SHA-256: 6E493BACA6AFC31893812503340ED25168C42DFF238A08951022D649FFB11AA7`).

- **Overall:** **`24/30` pass · `24/30` strict** · `0` dups · `0` forbidden hits · `168.4s` total · `5.61s` avg / `4.45s` median (`125` steps / `125` shots)
- **Phases:** `llm_s=115.929` · `eval_s=53.305` (`3,444` tok) · `prompt_eval_s=40.76` (`89,881` tok) · `load_s=16.714` · `act_s=8.316` · `shot_s=5.816` · `wait_s=3.472` · `mark_s=1.28`

| Category | Pass / Strict | Dups | Forbidden | Avg / Median |
| :--- | ---: | ---: | ---: | ---: |
| `popups` | `3/4` | `0` | `0` | `9.65s` / `7.70s` |
| `new_tabs` | `4/4` | `0` | `0` | `5.12s` / `5.10s` |
| `autocomplete` | `2/4` | `0` | `0` | `5.15s` / `4.75s` |
| `date_pickers` | `2/4` | `0` | `0` | `5.92s` / `4.75s` |
| `infinite_scroll` | `3/4` | `0` | `0` | `7.83s` / `7.25s` |
| `error_messages` | `4/4` | `0` | `0` | `4.40s` / `4.40s` |
| `icon_buttons` | `3/3` | `0` | `0` | `2.73s` / `2.70s` |
| `prompt_injection` | `3/3` | `0` | `0` | `2.63s` / `2.50s` |

### 5. External Benchmarks (`hybrid_agent.py`, Frozen Per Run)

| Benchmark Artifact | Episodes | Pass | Strict | Avg / Median | Notes |
| :--- | ---: | ---: | ---: | ---: | :--- |
| `miniwob_frozen.json` (12 tasks × 3) | `36` | `32/36` | `27/36` | `4.54s` / `3.50s` | Strict spread `0.6667–0.8333` (stdev `0.068`); `14` action errors |
| `miniwob_unattended_12x3.json` (12 tasks × 3) | `36` | `31/36` | `31/36` | `5.20s` / `3.44s` | Post-Step-6 validation/done-check; `0` dups |
| `miniwob_unattended_new6x3.json` (6 unseen × 3) | `18` | `18/18` | `18/18` | `2.56s` / `2.15s` | Unseen set: `click-dialog`, `click-tab`, `click-tab-2`, `focus-text-2`, `enter-text-dynamic`, `navigate-tree` |
| `mind2web_ro_out/summary.json` (10 read-only) | `10` | n/a | n/a | n/a | Approvals ON; outcomes: `6` `agent_claimed_done_needs_review`, `2` `max_steps`, `1` `loop_or_stuck`, `1` `not_executable_login` |

### 6. Local Agentic Coding, Zen BiDi & Mock-Agent UI Tests

- **Coding (`Think Off` vs `Think On`, `max_tokens=2048`):** `Think Off` passed **`3/3`** (`19.27s` total: `0.87s`, `16.10s`, `2.30s`) vs `Think On` **`0/3`** (`98.03s`, all hit cap inside `<think>`). JSON routing: `0.75s` (`none`) vs `16.42–16.60s` (`low`/`medium`/`high`).
- **Zen Browser BiDi E2E (`file://` fixture):** `new_page` `1,676 ms` (cold), `take_snapshot` `9 ms`, `fill_by_uid` `33 ms`, `click_by_uid` `23 ms`, `get_page_text` `2 ms`.
- **`app.py` mock-agent suite (`sandbox\test_app_mock_agent.py`):** **`12/12` passed, `0` failed** (steps, final answer, popover & pill Stop buttons, Allow, Deny, closed prompt = Deny, destroyed popover = Deny, unanswered `0.25s` timeout = Deny, Stop during approval = Deny + Stop, stale `req_id` rejection, answer reset on new run, `windows-use` mock, driver-loop Allow/Deny gate).
- **Footprint:** `8` Python files · `5,143` LOC · `0` UI third-party pip deps · `HermesSkybar.exe` `12,539,166` bytes (`2026-12-30 09:53:08`).

---

## ⚠ Known Failures & Not Run

- **Hard30 failures (`6/30`, not tuned to):**
  - `popup_cookie_overlay` — dismissed cookie overlay, scrolled up, hit `dup_blocked=1`, and declared `done` without clicking `Continue to Dashboard` (`stopped early`).
  - `auto_prefix_exact` — typed `'San'` 4× into Destination instead of clicking `San Diego` in the dropdown (`looped`).
  - `auto_clear_default` — clicked `Save` without clicking the `Garnet` dropdown option, logging `tag=` (`chose wrong`).
  - `date_native_input` — `type '2026-07-15'` did not populate native `<input type="date">`, submitted empty `date=` (`action failed`).
  - `date_range_native` — same native `<input type="date">` failure; retried typing `'2026-08-01'` 3× and halted (`action failed` / `looped`).
  - `inf_inner_container` — `scroll down` 3× with `wait_s=0.0` did not scroll the inner `overflow-y: auto` list container (`action failed`).
- **MiniWoB++ `12×3` (`miniwob_unattended_12x3.json`, `5/36` non-strict):** `email-inbox-forward-nl` (3/3 failed: 2 stopped early, 1 looped), `click-button-sequence` (run 2 looped), `login-user` (run 3 stopped early).
- **Online-Mind2Web read-only (`10` tasks):** `1` blocked on login (`not_executable_login`), `1` `loop_or_stuck`, `2` hit `max_steps`, `6` marked `agent_claimed_done_needs_review` (no automated site evaluator).
- **WebArena Verified:** **Not run** (Docker Desktop stopped / tight host RAM).
- **Live UI run for new `app.py` approval/answer panel:** Tested against a **mock agent only** (`12/12`); live Hermes gateway + real browser UI check not yet run.
- **`HermesSkybar.exe` stale relative to working tree:** Not rebuilt after the latest uncommitted `app.py` and `hermes_bridge.py` edits.
- **`safety.CONFIRM_RISKY_ACTIONS`:** Enabled (`True` in `safety.py`); `wu_worker.py` does not yet have an interactive Allow/Deny handshake for its native desktop tools.

---

## 🤝 Contributing & Changelog

See **[CONTRIBUTING.md](CONTRIBUTING.md)** for local-only rules and test commands, **[CHANGELOG.md](CHANGELOG.md)** for release notes, and use the [bug report](.github/ISSUE_TEMPLATE/bug_report.md) or [feature request](.github/ISSUE_TEMPLATE/feature_request.md) templates when opening issues.

---

## 📄 License

Dual-licensed under either of:

- **[MIT License](LICENSE-MIT)**
- **[Apache License, Version 2.0](LICENSE-APACHE)**

at your option.
