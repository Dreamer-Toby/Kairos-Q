from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
import json
from pathlib import Path
import smtplib
from typing import Any, Mapping
from urllib import request

from src.config import CONFIGS_DIR, LOGS_DIR


NOTIFICATIONS_CONFIG_PATH = CONFIGS_DIR / "notifications.json"
LEVELS = {"INFO": 10, "WARNING": 20, "CRITICAL": 30}


@dataclass(frozen=True)
class Notification:
    level: str
    title: str
    message: str
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def to_dict(self) -> dict[str, Any]:
        return {"level": self.level, "title": self.title, "message": self.message, "timestamp": self.timestamp}


class NotificationChannel(ABC):
    channel_id = "base"

    def __init__(self, *, min_level: str = "INFO") -> None:
        self.min_level = str(min_level).upper()

    def should_send(self, level: str) -> bool:
        return LEVELS.get(str(level).upper(), 10) >= LEVELS.get(self.min_level, 10)

    @abstractmethod
    def send(self, notification: Notification) -> None:
        """Send a notification."""


class ConsoleChannel(NotificationChannel):
    channel_id = "console"

    def send(self, notification: Notification) -> None:
        if self.should_send(notification.level):
            print(f"[{notification.level}] {notification.title}: {notification.message}")


class FileChannel(NotificationChannel):
    channel_id = "file"

    def __init__(self, *, path: Path | str = LOGS_DIR / "notifications.log", min_level: str = "INFO") -> None:
        super().__init__(min_level=min_level)
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def send(self, notification: Notification) -> None:
        if not self.should_send(notification.level):
            return
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(notification.to_dict(), ensure_ascii=False) + "\n")


class EmailChannel(NotificationChannel):
    channel_id = "email"

    def __init__(self, *, smtp_host: str, smtp_port: int, username: str, password: str, sender: str, recipients: list[str], min_level: str = "WARNING") -> None:
        super().__init__(min_level=min_level)
        self.smtp_host = smtp_host
        self.smtp_port = int(smtp_port)
        self.username = username
        self.password = password
        self.sender = sender
        self.recipients = recipients

    def send(self, notification: Notification) -> None:
        if not self.should_send(notification.level):
            return
        message = EmailMessage()
        message["Subject"] = f"[{notification.level}] {notification.title}"
        message["From"] = self.sender
        message["To"] = ", ".join(self.recipients)
        message.set_content(notification.message)
        with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=10) as smtp:
            smtp.starttls()
            smtp.login(self.username, self.password)
            smtp.send_message(message)


class WebhookChannel(NotificationChannel):
    channel_id = "webhook"

    def __init__(self, *, url: str, min_level: str = "WARNING") -> None:
        super().__init__(min_level=min_level)
        self.url = url

    def send(self, notification: Notification) -> None:
        if not self.should_send(notification.level):
            return
        payload = json.dumps(notification.to_dict(), ensure_ascii=False).encode("utf-8")
        req = request.Request(self.url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        request.urlopen(req, timeout=10).read()


class NotificationManager:
    def __init__(self, channels: list[NotificationChannel] | None = None) -> None:
        self.channels = channels or [ConsoleChannel(), FileChannel()]

    def send(self, level: str, title: str, message: str, channel: str | None = None) -> Notification:
        notification = Notification(level=str(level).upper(), title=title, message=message)
        for item in self.channels:
            if channel is not None and item.channel_id != channel:
                continue
            item.send(notification)
        return notification


def load_notification_config(path: Path | str = NOTIFICATIONS_CONFIG_PATH) -> dict[str, Any]:
    config_path = Path(path)
    if not config_path.exists():
        return {}
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def notification_manager_from_config(path: Path | str = NOTIFICATIONS_CONFIG_PATH) -> NotificationManager:
    config = load_notification_config(path)
    channels_config = config.get("channels") if isinstance(config.get("channels"), list) else []
    channels: list[NotificationChannel] = []
    for item in channels_config:
        if not isinstance(item, Mapping) or not item.get("enabled", True):
            continue
        kind = str(item.get("type", "")).lower()
        try:
            if kind == "console":
                channels.append(ConsoleChannel(min_level=str(item.get("min_level", "INFO"))))
            elif kind == "file":
                channels.append(FileChannel(path=item.get("path", LOGS_DIR / "notifications.log"), min_level=str(item.get("min_level", "INFO"))))
            elif kind == "email":
                channels.append(EmailChannel(**{key: item[key] for key in ["smtp_host", "smtp_port", "username", "password", "sender", "recipients"]}, min_level=str(item.get("min_level", "WARNING"))))
            elif kind == "webhook":
                channels.append(WebhookChannel(url=str(item["url"]), min_level=str(item.get("min_level", "WARNING"))))
        except Exception:
            continue
    return NotificationManager(channels or [ConsoleChannel(), FileChannel()])


def read_notification_log(path: Path | str = LOGS_DIR / "notifications.log", *, limit: int = 100) -> list[dict[str, Any]]:
    log_path = Path(path)
    if not log_path.exists():
        return []
    records: list[dict[str, Any]] = []
    for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return records[-int(limit) :]
