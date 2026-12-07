"""Shared family policy profile helpers: normalization, seeding, merging, and serialization."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from app.db.models import Device, PolicyProfile
from app.db.models import Policy as PolicyModel
from app.schemas import PolicyProfileOut, WebFilteringSettings


def normalize_domain_host(raw: str) -> str:
    """Normalize a user-entered domain or URL into a clean lowercase hostname."""
    host = (raw or "").strip().lower()
    host = re.sub(r"^https?://", "", host)
    host = host.split("/")[0].split("?")[0].split("#")[0]
    if host.startswith("*."):
        host = host[2:]
    return host.rstrip(".")


def normalize_shared_web_rules(raw_rules: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Normalize and deduplicate shared web rules keyed by normalized hostname."""
    by_host: dict[str, dict[str, Any]] = {}
    for rule in raw_rules or []:
        raw_host = str(rule.get("host") or rule.get("target") or "").strip()
        host = normalize_domain_host(raw_host)
        if not host:
            continue
        action = str(rule.get("action") or "block").strip().lower()
        if action not in {"block", "allow"}:
            action = "block"
        details = rule.get("details") if isinstance(rule.get("details"), dict) else {}
        by_host[host] = {"host": host, "action": action, "details": details}
    return list(by_host.values())


def serialize_profile(profile: PolicyProfile) -> PolicyProfileOut:
    """Serialize a PolicyProfile ORM row with linked device metadata."""
    devices = list(profile.devices or [])
    return PolicyProfileOut(
        id=profile.id,
        family_id=profile.family_id,
        name=profile.name,
        description=profile.description,
        web_filtering=WebFilteringSettings(**(profile.web_filtering or {})),
        web_rules=normalize_shared_web_rules(profile.web_rules),
        device_count=len(devices),
        device_ids=[d.id for d in devices],
        updated_at=profile.updated_at,
    )


def ensure_default_profiles(db: Session, family_id: str) -> list[PolicyProfile]:
    """Lazily seed starter shared Web Safety profiles for families that have none yet."""
    existing = (
        db.query(PolicyProfile)
        .filter(PolicyProfile.family_id == family_id)
        .order_by(PolicyProfile.created_at.asc())
        .all()
    )
    if existing:
        return existing

    starters = [
        PolicyProfile(
            family_id=family_id,
            name="Kids",
            description="Cloudflare Family DNS + SafeSearch + Adult, Malware & Gambling blocked",
            web_filtering=WebFilteringSettings(
                enabled=True,
                dns_profile="family",
                blocked_categories=["adult", "malware_phishing", "gambling"],
                safesearch_enabled=True,
                youtube_restricted_mode="off",
                block_doh_bypass=True,
                friendly_block_alerts=True,
            ).model_dump(),
            web_rules=[],
        ),
        PolicyProfile(
            family_id=family_id,
            name="Teens",
            description="Cloudflare Family DNS + SafeSearch + Adult & Gambling blocked",
            web_filtering=WebFilteringSettings(
                enabled=True,
                dns_profile="family",
                blocked_categories=["adult", "malware_phishing", "gambling"],
                safesearch_enabled=True,
                youtube_restricted_mode="off",
                block_doh_bypass=True,
                friendly_block_alerts=True,
            ).model_dump(),
            web_rules=[],
        ),
        PolicyProfile(
            family_id=family_id,
            name="Elderly / Scam Shield",
            description="Cloudflare Security DNS blocking malware & phishing without search filters",
            web_filtering=WebFilteringSettings(
                enabled=True,
                dns_profile="malware",
                blocked_categories=["malware_phishing"],
                safesearch_enabled=False,
                youtube_restricted_mode="off",
                block_doh_bypass=True,
                friendly_block_alerts=True,
            ).model_dump(),
            web_rules=[],
        ),
    ]
    db.add_all(starters)
    db.commit()
    for profile in starters:
        db.refresh(profile)
    return starters


def ensure_device_policy_row(
    db: Session,
    device: Device,
    ml_defaults: dict[str, Any],
    wf_defaults: dict[str, Any],
) -> PolicyModel:
    """Return existing PolicyModel for a device or initialize one."""
    policy = device.policy
    if policy is None:
        policy = PolicyModel(
            device_id=device.id,
            version=1,
            rules=[],
            app_rules=[],
            web_rules=[],
            time_rules=[],
            location_rules=[],
            ml_settings=ml_defaults,
            web_filtering=wf_defaults,
            override_shared_web_filtering=False,
        )
        db.add(policy)
        db.flush()
    return policy


def merge_profile_and_device_web_rules(
    profile_web_rules: list[dict[str, Any]] | None,
    device_rules: list[dict[str, Any]] | None,
    device_web_rules: list[dict[str, Any]] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Merge shared profile web rules with per-device rules, giving device rules precedence per host."""
    by_host: dict[str, dict[str, Any]] = {}
    for item in normalize_shared_web_rules(profile_web_rules):
        by_host[item["host"]] = item

    # Collect device-level web rules (typed + flat) so device overrides win per host.
    device_only_web: list[dict[str, Any]] = list(device_web_rules or [])
    for rule in device_rules or []:
        if rule.get("type") == "web":
            device_only_web.append(
                {
                    "host": rule.get("target") or "",
                    "action": rule.get("action") or "block",
                    "details": rule.get("details") or {},
                }
            )
    for item in normalize_shared_web_rules(device_only_web):
        by_host[item["host"]] = item

    merged_web_rules = list(by_host.values())

    non_web_rules = [
        rule for rule in (device_rules or []) if rule.get("type") != "web"
    ]
    merged_flat_rules = non_web_rules + [
        {
            "type": "web",
            "action": item["action"],
            "target": item["host"],
            "details": item.get("details") or {},
        }
        for item in merged_web_rules
    ]
    return merged_flat_rules, merged_web_rules
