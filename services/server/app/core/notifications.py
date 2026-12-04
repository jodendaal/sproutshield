"""
Optional privacy-safe parent push notifications (ntfy and/or generic JSON webhook).

Fires asynchronously when an alert meets the configured severity threshold
(default: "high") with per-(device, category) cooldown throttling so bursts
do not flood the parent's phone.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from app.core.config import Settings, settings

logger = logging.getLogger(__name__)

SEVERITY_RANK: dict[str, int] = {
    "none": 0,
    "low": 1,
    "medium": 2,
    "review": 3,
    "high": 4,
}


@dataclass(frozen=True)
class AlertNotification:
    alert_id: str
    device_id: str
    device_name: str
    category: str
    severity: str
    summary: str
    confidence: float | None = None


def severity_meets_threshold(severity: str, min_severity: str) -> bool:
    actual = SEVERITY_RANK.get((severity or "").strip().lower(), 0)
    required = SEVERITY_RANK.get((min_severity or "high").strip().lower(), 4)
    return actual >= required


class NotificationService:
    def __init__(
        self,
        config: Settings | None = None,
        clock: Callable[[], float] | None = None,
        http_post: Callable[..., httpx.Response] | None = None,
    ) -> None:
        self._config = config or settings
        self._clock = clock or time.monotonic
        self._http_post = http_post or self._default_http_post
        self._lock = threading.Lock()
        self._last_sent: dict[tuple[str, str], float] = {}

    def reset(self) -> None:
        with self._lock:
            self._last_sent.clear()

    def notify_alert(self, alert: AlertNotification) -> bool:
        if not self._config.notify_enabled:
            return False

        ntfy_url = (self._config.notify_ntfy_url or "").strip()
        webhook_url = (self._config.notify_webhook_url or "").strip()
        if not ntfy_url and not webhook_url:
            return False

        if not severity_meets_threshold(alert.severity, self._config.notify_min_severity):
            return False

        key = (alert.device_id, (alert.category or "").lower())
        now = self._clock()
        with self._lock:
            last = self._last_sent.get(key)
            if last is not None and (now - last) < self._config.notify_cooldown_seconds:
                return False
            self._last_sent[key] = now

        sent_any = False
        if ntfy_url:
            sent_any = self._send_ntfy(ntfy_url, alert) or sent_any
        if webhook_url:
            sent_any = self._send_webhook(webhook_url, alert) or sent_any
        return sent_any

    def _send_ntfy(self, url: str, alert: AlertNotification) -> bool:
        category_label = alert.category.replace("_", " ").replace("-", " ").title()
        title = f"SproutShield {alert.severity.upper()}: {category_label} ({alert.device_name})"
        conf_suffix = f" ({round(alert.confidence * 100)}% confidence)" if alert.confidence is not None else ""
        body = f"{alert.summary}{conf_suffix}"

        priority = "urgent" if alert.severity.lower() == "high" else "high"
        tags = "rotating_light,shield" if alert.severity.lower() == "high" else "warning,shield"

        headers: dict[str, str] = {
            "Title": title,
            "Priority": priority,
            "Tags": tags,
        }
        token = (self._config.notify_ntfy_token or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"

        dashboard_url = (self._config.notify_dashboard_url or "").strip()
        if dashboard_url:
            headers["Click"] = dashboard_url

        try:
            res = self._http_post(url, content=body.encode("utf-8"), headers=headers, timeout=5.0)
            if 200 <= res.status_code < 300:
                return True
            logger.warning("ntfy notification returned HTTP %s", res.status_code)
        except (httpx.HTTPError, OSError) as exc:
            logger.warning("Failed to send ntfy notification: %s", exc)
        return False

    def _send_webhook(self, url: str, alert: AlertNotification) -> bool:
        payload = {
            "event": "sproutshield.alert",
            "alert_id": alert.alert_id,
            "device_id": alert.device_id,
            "device_name": alert.device_name,
            "category": alert.category,
            "severity": alert.severity,
            "summary": alert.summary,
            "confidence": alert.confidence,
            "dashboard_url": (self._config.notify_dashboard_url or "").strip() or None,
        }
        try:
            res = self._http_post(url, json=payload, timeout=5.0)
            if 200 <= res.status_code < 300:
                return True
            logger.warning("Webhook notification returned HTTP %s", res.status_code)
        except (httpx.HTTPError, OSError) as exc:
            logger.warning("Failed to send webhook notification: %s", exc)
        return False

    @staticmethod
    def _default_http_post(url: str, **kwargs) -> httpx.Response:
        return httpx.post(url, **kwargs)


notification_service = NotificationService()
