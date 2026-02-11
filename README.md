# Claude Code Usage Monitor

A macOS desktop widget that shows your Claude Code rate limit usage in real time — the same data as your account's "Plan usage limits" page.

![PyQt6](https://img.shields.io/badge/PyQt6-GUI-blue)
![macOS](https://img.shields.io/badge/macOS-only-lightgrey)

## What it shows

- **Current session** — 5-hour rolling usage with countdown to reset
- **Weekly limits (All models)** — 7-day usage with reset day/time
- Auto-refreshes every 60 seconds
- Bars turn red at 90%+ usage

## Requirements

- **macOS** (uses Keychain for credentials)
- **Claude Code** installed and logged in
- **Python 3.10+**
- **PyQt6** — `pip install PyQt6`

## Usage

```bash
python3 usage_monitor.py
```

## How it works

The app reads your Claude Code OAuth token from the macOS Keychain and calls the same `api/oauth/usage` endpoint that powers the usage bars on your Anthropic account page. Tokens are automatically refreshed when they expire.

No credentials are hardcoded — each user sees their own usage based on their Claude Code login.
