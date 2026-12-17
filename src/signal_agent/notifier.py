"""Alert dispatch.

iMessage can only be sent from an Apple device, so a Linux container can't
send it directly. Pick one backend with NOTIFIER:

* console     - log only (default)
* bluebubbles - POST to a BlueBubbles server running on your Mac (works from Docker)
* osascript   - drive Messages.app directly (only when the agent runs on macOS, not in Docker)
* webhook     - POST {"recipient", "text"} JSON to any relay you run (e.g. an Apple Shortcut endpoint)

The recipient comes from IMESSAGE_RECIPIENT and is never hard-coded.
"""
from __future__ import annotations

import logging
import subprocess
import uuid

import requests

log = logging.getLogger(__name__)


class Notifier:
    def send(self, text: str) -> bool:
        raise NotImplementedError


class ConsoleNotifier(Notifier):
    def send(self, text: str) -> bool:
        log.info("ALERT\n%s", text)
        return True


class BlueBubblesNotifier(Notifier):
    def __init__(self, url: str, password: str, recipient: str):
        if not (url and password and recipient):
            raise ValueError("BLUEBUBBLES_URL, BLUEBUBBLES_PASSWORD and IMESSAGE_RECIPIENT are required")
        self.url, self.password, self.recipient = url.rstrip("/"), password, recipient

    def send(self, text: str) -> bool:
        try:
            r = requests.post(
                f"{self.url}/api/v1/message/text",
                params={"password": self.password},
                json={"chatGuid": f"iMessage;-;{self.recipient}", "tempGuid": str(uuid.uuid4()), "message": text, "method": "apple-script"},
                timeout=10,
            )
            r.raise_for_status()
            return True
        except requests.RequestException as exc:
            log.error("BlueBubbles send failed: %s", exc)
            return False


class OsaScriptNotifier(Notifier):
    SCRIPT = (
        'on run argv\n'
        'tell application "Messages"\n'
        'set svc to 1st account whose service type = iMessage\n'
        'send (item 2 of argv) to participant (item 1 of argv) of svc\n'
        'end tell\n'
        'end run'
    )

    def __init__(self, recipient: str):
        if not recipient:
            raise ValueError("IMESSAGE_RECIPIENT is required")
        self.recipient = recipient

    def send(self, text: str) -> bool:
        try:
            subprocess.run(["osascript", "-e", self.SCRIPT, self.recipient, text], check=True, timeout=20, capture_output=True)
            return True
        except (subprocess.SubprocessError, FileNotFoundError) as exc:
            log.error("osascript send failed: %s", exc)
            return False


class WebhookNotifier(Notifier):
    def __init__(self, url: str, recipient: str):
        if not url:
            raise ValueError("WEBHOOK_URL is required")
        self.url, self.recipient = url, recipient

    def send(self, text: str) -> bool:
        try:
            requests.post(self.url, json={"recipient": self.recipient, "text": text}, timeout=10).raise_for_status()
            return True
        except requests.RequestException as exc:
            log.error("Webhook send failed: %s", exc)
            return False


class FanoutNotifier(Notifier):
    """Always logs to console, plus the configured backend."""

    def __init__(self, *backends: Notifier):
        self.backends = backends

    def send(self, text: str) -> bool:
        return all([b.send(text) for b in self.backends])


def build_notifier(s) -> Notifier:
    console = ConsoleNotifier()
    if s.notifier == "console":
        return console
    if s.notifier == "bluebubbles":
        return FanoutNotifier(console, BlueBubblesNotifier(s.bluebubbles_url, s.bluebubbles_password, s.imessage_recipient))
    if s.notifier == "osascript":
        return FanoutNotifier(console, OsaScriptNotifier(s.imessage_recipient))
    if s.notifier == "webhook":
        return FanoutNotifier(console, WebhookNotifier(s.webhook_url, s.imessage_recipient))
    raise ValueError(f"Unknown NOTIFIER {s.notifier!r}")
