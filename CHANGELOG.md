# Changelog

All notable changes are documented here. All benchmark numbers come from real local runs on Windows 11 (RTX 5070 Ti Laptop GPU, `qwen3.5-skybar:9b`).

## Unreleased (2026-12-30)

### Added
- **Persistent Hermes WebSocket bridge (`hermes_bridge.py`):** Reuses one `hermes-gateway-v1` loopback WebSocket across tasks (`reset_session=True` default for clean context isolation, `reasoning="none"` default, approvals ON via `driver_mode=False`, instant `session.interrupt` stop).
  - Wikipedia Hyderabad warm latency dropped from **`25.14s` avg / `25.97s` med → `13.31s` avg / `12.02s` med** (`3/3` ok before & after).
- **UI & Safety controls (`app.py`):** Dedicated `STEP` strip, selectable `FINAL ANSWER` card, visible popover `Stop` button synced with pill Stop icon, and fail-closed **`Allow` / `Deny`** prompt bar (closed/unanswered `60s` timeout/`Stop`/`Esc` = `Deny`). Verified `12/12` with `sandbox\test_app_mock_agent.py`.
- **`windows-use` upgrades (`wu_worker.py`):**
  - Direct `open_url` tool launching Zen (`-new-tab`) with strict `http://`/`https://` allowlist and address-bar URL typing guard.
  - Safe `type_tool`: selects all (`Ctrl+A` + `Back`), types without Enter, verifies via `windows_use.uia`, and only presses Enter on exact match.
  - Hard 2-strike loop stop (`LoopStopError`) reporting clearly to the user without crashing on `None` result.
  - Per-step `step_metrics` logging (`capture_s`, `prompt_tokens`, `eval_tokens`, `load_s`, `prompt_eval_s`, `eval_s`).
  - Zero-`.venv-wu`-edit speed patches: compact Ollama tool schemas (`-39.0%` chars), compact UI tree text, `<=1280×720` JPEG `q=80` screenshots, cached `pid → is_browser`, and fix for `mode="flash"` silently dropping custom instructions.
- **Standalone Hard30 local suite:** Single run with zero tuning scored **`24/30` pass & strict** (`0` dups, `0` forbidden hits, `168.4s` total).
- **Speed optimization loop (`hybrid_agent.py`, `perf20`):** `scale=0.55, q=65` + cached CDP session + `requests.Session()` keep-alive improved `perf20` from `100.6s` (`5.03s` avg / `4.55s` med) to **`85.1s` (`4.25s` avg / `4.05s` med, `20/20` strict)**.
- **Community & discoverability docs:** Added `CONTRIBUTING.md`, `CHANGELOG.md`, and GitHub issue templates.

### Fixed
- Enabled `CONFIRM_RISKY_ACTIONS = True` in `safety.py`.
- Fixed `gecko_process_state()` ignoring orphaned `.firefox-mcp` `--marionette` Zen processes and expanded `"on your screen"` / `"don't open a new tab"` routing in `app.py`.
- Fixed `No module named 'uiautomation'` in `wu_worker.py` (uses bundled `windows_use.uia`).
