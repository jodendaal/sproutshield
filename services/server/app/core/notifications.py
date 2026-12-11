"""
Privacy-safe parent push notifications (built-in VAPID Web Push + optional generic JSON webhook).

Fires asynchronously when an alert meets the configured severity threshold
with per-(device, category) cooldown throttling so bursts do not flood
the parent's phone.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
from sqlalchemy.orm import Session

from app.core.config import Settings, settings
from app.core.webpush import get_or_create_vapid_keys, send_web_push_message
from app.db.base import SessionLocal
from app.db.models import FamilyMember, PushSubscription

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
    family_id: str = ""


def severity_meets_threshold(severity: str, min_severity: str) -> bool:
    actual = SEVERITY_RANK.get((severity or "").strip().lower(), 0)
    required = SEVERITY_RANK.get((min_severity or "high").strip().lower(), 4)
    return actual >= required


def _build_web_push_payload(alert: AlertNotification) -> tuple[dict[str, Any], str]:
    category_lower = (alert.category or "").strip().lower()
    category_label = alert.category.replace("_", " ").replace("-", " ").title()
    if category_lower == "check_in":
        title = f"SproutShield Check-In ({alert.device_name})"
    elif category_lower == "geofence":
        title = f"SproutShield Location ({alert.device_name})"
    elif category_lower == "time_request":
        title = f"SproutShield Time Request ({alert.device_name})"
    else:
        title = f"SproutShield {alert.severity.upper()}: {category_label} ({alert.device_name})"

    conf_suffix = f" ({round(alert.confidence * 100)}% confidence)" if alert.confidence is not None else ""
    if category_lower in {"geofence", "check_in"}:
        url = "/dashboard/location"
    elif category_lower == "time_request":
        url = "/dashboard/devices"
    else:
        url = "/dashboard/alerts"
    is_urgent = SEVERITY_RANK.get(alert.severity.lower(), 0) >= 3 or category_lower in {
        "check_in",
        "tamper",
        "time_request",
    }
    urgency = "high" if is_urgent else "normal"

    payload: dict[str, Any] = {
        "title": title,
        "body": f"{alert.summary}{conf_suffix}",
        "tag": f"sproutshield-{alert.device_id}-{alert.category}",
        "url": url,
        "alert_id": alert.alert_id,
        "device_id": alert.device_id,
        "category": alert.category,
        "severity": alert.severity,
    }
    return payload, urgency


class NotificationService:
    def __init__(
        self,
        config: Settings | None = None,
        clock: Callable[[], float] | None = None,
        http_post: Callable[..., httpx.Response] | None = None,
        session_factory: Callable[[], Session] | None = None,
    ) -> None:
        self._config = config or settings
        self._clock = clock or time.monotonic
        self._http_post = http_post or self._default_http_post
        self._session_factory = session_factory or SessionLocal
        self._lock = threading.Lock()
        self._last_sent: dict[tuple[str, str], float] = {}

    def set_session_factory(self, factory: Callable[[], Session] | None) -> None:
        self._session_factory = factory or SessionLocal

    def reset(self) -> None:
        with self._lock:
            self._last_sent.clear()

    def notify_alert(self, alert: AlertNotification) -> bool:
        webhook_url = (self._config.notify_webhook_url or "").strip()
        webhook_eligible = bool(
            self._config.notify_enabled
            and webhook_url
            and severity_meets_threshold(alert.severity, self._config.notify_min_severity)
        )

        db: Session | None = None
        matching_subs: list[PushSubscription] = []
        if alert.family_id:
            db = self._session_factory()
            try:
                rows = (
                    db.query(PushSubscription)
                    .join(FamilyMember, FamilyMember.user_id == PushSubscription.user_id)
                    .filter(
                        FamilyMember.family_id == alert.family_id,
                        FamilyMember.role == "parent",
                    )
                    .all()
                )
                matching_subs = [sub for sub in rows if severity_meets_threshold(alert.severity, sub.min_severity)]
                if not matching_subs and not webhook_eligible:
                    return False

                key = (alert.device_id, (alert.category or "").lower())
                now = self._clock()
                with self._lock:
                    last = self._last_sent.get(key)
                    if last is not None and (now - last) < self._config.notify_cooldown_seconds:
                        return False
                    self._last_sent[key] = now

                sent_any = False
                if matching_subs:
                    sent_any = self._send_web_pushes(db, matching_subs, alert) or sent_any
                if webhook_eligible:
                    sent_any = self._send_webhook(webhook_url, alert) or sent_any
                return sent_any
            finally:
                db.close()

        if not webhook_eligible:
            return False

        key = (alert.device_id, (alert.category or "").lower())
        now = self._clock()
        with self._lock:
            last = self._last_sent.get(key)
            if last is not None and (now - last) < self._config.notify_cooldown_seconds:
                return False
            self._last_sent[key] = now

        return self._send_webhook(webhook_url, alert)

    def send_test_push(self, db: Session, user_id: str) -> tuple[int, int]:
        subs = db.query(PushSubscription).filter(PushSubscription.user_id == user_id).all()
        if not subs:
            return 0, 0
        vapid_priv, vapid_pub = get_or_create_vapid_keys(db, self._config)
        payload = {
            "title": "SproutShield Push Active",
            "body": "Instant safety alerts and family check-ins are working on this device.",
            "tag": "sproutshield-test",
            "url": "/dashboard/alerts",
            "severity": "low",
            "category": "test",
        }
        sent = 0
        removed = 0
        for sub in subs:
            res = send_web_push_message(
                endpoint=sub.endpoint,
                p256dh=sub.p256dh,
                auth=sub.auth,
                payload=payload,
                vapid_private_key=vapid_priv,
                vapid_public_key_b64=vapid_pub,
                vapid_subject=self._config.vapid_subject,
                urgency="normal",
                http_post=self._http_post,
            )
            if res.ok:
                sent += 1
            elif res.gone:
                db.delete(sub)
                removed += 1
        if removed:
            db.commit()
        return sent, removed

    def _send_web_pushes(
        self,
        db: Session,
        subs: list[PushSubscription],
        alert: AlertNotification,
    ) -> bool:
        vapid_priv, vapid_pub = get_or_create_vapid_keys(db, self._config)
        payload, urgency = _build_web_push_payload(alert)
        sent_any = False
        removed_any = False
        for sub in subs:
            res = send_web_push_message(
                endpoint=sub.endpoint,
                p256dh=sub.p256dh,
                auth=sub.auth,
                payload=payload,
                vapid_private_key=vapid_priv,
                vapid_public_key_b64=vapid_pub,
                vapid_subject=self._config.vapid_subject,
                urgency=urgency,
                http_post=self._http_post,
            )
            if res.ok:
                sent_any = True
            elif res.gone:
                logger.info("Removing stale push subscription %s (HTTP %s)", sub.id, res.status_code)
                db.delete(sub)
                removed_any = True
            else:
                logger.warning("Web push delivery failed (HTTP %s)", res.status_code)
        if removed_any:
            db.commit()
        return sent_any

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
