# Contributing to FreeBrowse

Thank you for helping improve **FreeBrowse** — a privacy-first, 100% local AI browser and desktop agent for Windows 11.

## Ground Rules
1. **Local-first & zero telemetry:** Never add cloud LLM calls, analytics SDKs, remote browser relays, or auto-uploads.
2. **Fail-closed safety:** Preserve the `Allow`/`Deny` confirmation gate (`safety.CONFIRM_RISKY_ACTIONS = True`, closed/unanswered = `Deny`), strict `http://`/`https://` URL allowlist (`normalize_http_url`), `Esc`/`Stop`/`(0,0)` kill switches, and localhost-only `--auto-approve` in benchmarks.
3. **Zero UI third-party dependencies:** Keep `app.py` and `glass_icons.py` pure Python stdlib (`tkinter` + `ctypes`).
4. **Honest benchmarks:** Only submit numbers from real runs with the exact hardware, model, and JSON/log output cited. Never hardcode task- or benchmark-specific hints.

## Local Development & Verification
```powershell
# Syntax check
python -m py_compile app.py hermes_bridge.py wu_worker.py safety.py

# Mock-agent UI & fail-closed Allow/Deny suite (12/12)
python -u sandbox\test_app_mock_agent.py

# windows-use upgrades suite (8/8)
python -u sandbox\test_wu_upgrades.py
```

## Pull Requests
- Keep changes focused and minimal.
- Include before/after test output (and timing metrics if touching speed paths).
- Do not commit `sandbox/`, `.venv-wu/`, logs, `HermesSkybar.exe`, or `dist_package/`.
- By submitting a PR, you agree to dual-license your contribution under **MIT OR Apache-2.0**.
