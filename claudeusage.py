#!/usr/bin/env python3
"""Claude Code Usage Monitor - Mirrors the Plan usage limits from your account page."""

import json
import subprocess
import sys
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PyQt6.QtCore import Qt, QTimer, QRectF, QThread, pyqtSignal
from PyQt6.QtGui import (
    QColor, QLinearGradient, QPainter, QFont, QPainterPath, QBrush
)
from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QGraphicsDropShadowEffect, QFrame
)

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
SCOPES = "user:profile user:inference user:sessions:claude_code user:mcp_servers"
BETA_HEADER = "oauth-2025-04-20"
KEYCHAIN_SERVICE = "Claude Code-credentials"

STYLESHEET = """
QWidget#main {
    background-color: #0f0f1a;
}
QLabel {
    color: #e0e0e0;
}
QLabel#title {
    font-size: 18px;
    font-weight: bold;
    color: #ffffff;
    padding: 4px 0;
}
QLabel#subtitle {
    font-size: 11px;
    color: #6a6a7a;
}
QWidget#card {
    background-color: #1a1a2e;
    border-radius: 12px;
    border: 1px solid #2a2a4a;
}
QLabel#cardTitle {
    font-size: 13px;
    font-weight: bold;
    color: #e0e0e0;
}
QLabel#cardPct {
    font-size: 13px;
    font-weight: bold;
}
QLabel#cardSub {
    font-size: 10px;
    color: #6a6a7a;
}
QLabel#status {
    font-size: 10px;
    color: #4a4a5a;
}
QLabel#refreshBtn {
    font-size: 11px;
    color: #00d2ff;
}
QFrame#separator {
    background-color: #2a2a4a;
    max-height: 1px;
}
"""


# ── Keychain helpers ─────────────────────────────────────────────────

def _read_keychain():
    """Read the full credentials dict from macOS keychain."""
    result = subprocess.run(
        ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        return None
    return json.loads(result.stdout.strip())


def _write_keychain(creds):
    """Write updated credentials back to the macOS keychain."""
    payload = json.dumps(creds)
    # Delete then re-add (security command doesn't have an atomic update)
    subprocess.run(
        ["security", "delete-generic-password", "-s", KEYCHAIN_SERVICE],
        capture_output=True
    )
    subprocess.run(
        ["security", "add-generic-password", "-s", KEYCHAIN_SERVICE,
         "-a", "", "-w", payload, "-U"],
        capture_output=True, text=True
    )


def get_access_token():
    """Get a valid access token, refreshing if expired."""
    creds = _read_keychain()
    if not creds:
        return None

    oauth = creds.get("claudeAiOauth", {})
    access_token = oauth.get("accessToken")
    expires_at = oauth.get("expiresAt", 0)
    refresh_token = oauth.get("refreshToken")

    if not access_token:
        return None

    # If token expires in less than 5 minutes, refresh it
    now_ms = datetime.now(timezone.utc).timestamp() * 1000
    if expires_at - now_ms > 300_000:
        return access_token

    # Token expired or expiring soon — refresh
    if not refresh_token:
        return access_token  # can't refresh, try the old one

    new_token = _refresh_token(refresh_token)
    if new_token:
        # Update keychain with new credentials
        oauth["accessToken"] = new_token["access_token"]
        oauth["expiresAt"] = int(datetime.now(timezone.utc).timestamp() * 1000) + new_token["expires_in"] * 1000
        if "refresh_token" in new_token:
            oauth["refreshToken"] = new_token["refresh_token"]
        creds["claudeAiOauth"] = oauth
        _write_keychain(creds)
        return new_token["access_token"]

    return access_token  # refresh failed, try old token anyway


def _refresh_token(refresh_token):
    """Exchange a refresh token for a new access token."""
    body = json.dumps({
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
        "client_id": CLIENT_ID,
        "scope": SCOPES,
    }).encode()
    req = Request(TOKEN_URL, data=body)
    req.add_header("Content-Type", "application/json")
    try:
        with urlopen(req, timeout=10) as resp:
            return json.loads(resp.read())
    except Exception:
        return None


# ── API ──────────────────────────────────────────────────────────────

def fetch_usage():
    """Call the Anthropic usage API. Auto-refreshes token on 401."""
    token = get_access_token()
    if not token:
        return {"error": "No credentials. Log in to Claude Code first."}

    try:
        return _call_usage_api(token)
    except HTTPError as e:
        if e.code == 401:
            # Force a refresh and retry once
            creds = _read_keychain()
            if creds:
                rt = creds.get("claudeAiOauth", {}).get("refreshToken")
                if rt:
                    new = _refresh_token(rt)
                    if new:
                        oauth = creds["claudeAiOauth"]
                        oauth["accessToken"] = new["access_token"]
                        oauth["expiresAt"] = int(datetime.now(timezone.utc).timestamp() * 1000) + new["expires_in"] * 1000
                        if "refresh_token" in new:
                            oauth["refreshToken"] = new["refresh_token"]
                        _write_keychain(creds)
                        return _call_usage_api(new["access_token"])
            return {"error": "Auth expired. Open Claude Code to re-login."}
        raise


def _call_usage_api(token):
    """Make the actual API call."""
    req = Request(USAGE_URL)
    req.add_header("Authorization", f"Bearer {token}")
    req.add_header("Content-Type", "application/json")
    req.add_header("anthropic-beta", BETA_HEADER)
    req.add_header("User-Agent", "Claude-CLI/2.1.37")
    with urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


# ── Formatting ───────────────────────────────────────────────────────

def format_reset_time(iso_str):
    """Format an ISO reset time like 'Wed 8:59 AM'."""
    dt = datetime.fromisoformat(iso_str)
    local_dt = dt.astimezone()
    return local_dt.strftime("%a %-I:%M %p")


def time_until(iso_str):
    """Return human-friendly time remaining until the given ISO time."""
    dt = datetime.fromisoformat(iso_str)
    now = datetime.now(timezone.utc)
    delta = dt - now
    total_seconds = int(delta.total_seconds())
    if total_seconds <= 0:
        return "now"
    hours, remainder = divmod(total_seconds, 3600)
    minutes, _ = divmod(remainder, 60)
    if hours > 0:
        return f"{hours} hr {minutes} min"
    return f"{minutes} min"


# ── Qt widgets ───────────────────────────────────────────────────────

class FetchThread(QThread):
    """Background thread to fetch usage data without blocking the UI."""
    result = pyqtSignal(object)

    def run(self):
        try:
            data = fetch_usage()
            self.result.emit(data)
        except Exception as e:
            self.result.emit({"error": str(e)})


class ProgressBar(QWidget):
    """Custom rounded progress bar with gradient fill."""

    def __init__(self, color_start, color_end, parent=None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self._fraction = 0.0
        self._color_start = QColor(color_start)
        self._color_end = QColor(color_end)
        self._warning_color = QColor("#ff6b6b")
        self._bg_color = QColor("#2a2a4a")

    def set_fraction(self, frac):
        self._fraction = max(0.0, min(frac, 1.0))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w = self.width()
        h = self.height()
        radius = h / 2

        bg_path = QPainterPath()
        bg_path.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
        painter.fillPath(bg_path, QBrush(self._bg_color))

        if self._fraction > 0:
            fill_w = max(h, w * self._fraction)
            fill_path = QPainterPath()
            fill_path.addRoundedRect(QRectF(0, 0, fill_w, h), radius, radius)

            if self._fraction >= 0.9:
                gradient = QLinearGradient(0, 0, fill_w, 0)
                gradient.setColorAt(0, self._warning_color.darker(120))
                gradient.setColorAt(1, self._warning_color)
            else:
                gradient = QLinearGradient(0, 0, fill_w, 0)
                gradient.setColorAt(0, self._color_start)
                gradient.setColorAt(1, self._color_end)

            painter.fillPath(fill_path, QBrush(gradient))

        painter.end()


class UsageCard(QWidget):
    def __init__(self, title, color_start, color_end, parent=None):
        super().__init__(parent)
        self.setObjectName("card")
        self._accent = color_end

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(6)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("cardTitle")
        layout.addWidget(self.title_label)

        self.sub_label = QLabel("")
        self.sub_label.setObjectName("cardSub")
        layout.addWidget(self.sub_label)

        bar_row = QHBoxLayout()
        bar_row.setSpacing(12)
        self.bar = ProgressBar(color_start, color_end)
        bar_row.addWidget(self.bar, stretch=1)

        self.pct_label = QLabel("--")
        self.pct_label.setObjectName("cardPct")
        self.pct_label.setStyleSheet(f"color: {color_end};")
        self.pct_label.setFixedWidth(70)
        self.pct_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        bar_row.addWidget(self.pct_label)

        layout.addLayout(bar_row)

        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(20)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 80))
        self.setGraphicsEffect(shadow)

    def update_data(self, utilization, reset_text):
        if utilization is None:
            self.pct_label.setText("N/A")
            self.bar.set_fraction(0)
            self.sub_label.setText("")
            return
        pct = int(utilization)
        self.pct_label.setText(f"{pct}% used")
        self.bar.set_fraction(utilization / 100.0)
        if utilization >= 90:
            self.pct_label.setStyleSheet("color: #ff6b6b;")
        else:
            self.pct_label.setStyleSheet(f"color: {self._accent};")
        self.sub_label.setText(reset_text)


class UsageMonitor(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("main")
        self.setWindowTitle("Claude Code Usage")
        self.setFixedSize(420, 310)
        self._fetch_thread = None
        self._build_ui()
        self._refresh()

        self.timer = QTimer()
        self.timer.timeout.connect(self._refresh)
        self.timer.start(60000)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 12)
        layout.setSpacing(8)

        self.session_card = UsageCard(
            "Current session", "#3a7bd5", "#6cacf0"
        )
        layout.addWidget(self.session_card)

        sep = QFrame()
        sep.setObjectName("separator")
        sep.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(sep)

        subtitle = QLabel("Weekly limits")
        subtitle.setObjectName("subtitle")
        subtitle.setStyleSheet("font-size: 12px; font-weight: bold; color: #c0c0d0;")
        layout.addWidget(subtitle)

        self.weekly_card = UsageCard(
            "All models", "#3a7bd5", "#6cacf0"
        )
        layout.addWidget(self.weekly_card)

        bottom = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setObjectName("status")
        bottom.addWidget(self.status_label)
        bottom.addStretch()

        refresh_btn = QLabel("\u21bb Refresh")
        refresh_btn.setObjectName("refreshBtn")
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.mousePressEvent = lambda e: self._refresh()
        bottom.addWidget(refresh_btn)

        layout.addLayout(bottom)

    def _refresh(self):
        if self._fetch_thread and self._fetch_thread.isRunning():
            return
        self.status_label.setText("Updating...")
        self._fetch_thread = FetchThread()
        self._fetch_thread.result.connect(self._on_data)
        self._fetch_thread.start()

    def _on_data(self, data):
        if data is None or "error" in data:
            err = data.get("error", "Unknown error") if data else "No credentials"
            self.status_label.setText(f"Error: {err}")
            return

        five = data.get("five_hour")
        if five and five.get("utilization") is not None:
            reset_str = f"Resets in {time_until(five['resets_at'])}" if five.get("resets_at") else ""
            self.session_card.update_data(five["utilization"], reset_str)
        else:
            self.session_card.update_data(None, "")

        seven = data.get("seven_day")
        if seven and seven.get("utilization") is not None:
            reset_str = f"Resets {format_reset_time(seven['resets_at'])}" if seven.get("resets_at") else ""
            self.weekly_card.update_data(seven["utilization"], reset_str)
        else:
            self.weekly_card.update_data(None, "")

        now = datetime.now().strftime("%-I:%M %p")
        self.status_label.setText(f"Last updated: {now}")


def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLESHEET)
    window = UsageMonitor()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
