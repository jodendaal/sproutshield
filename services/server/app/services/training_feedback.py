from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import settings

logger = logging.getLogger(__name__)

KEEPER_CATEGORIES: set[str] = {
    "bullying",
    "eating-disorders",
    "gambling",
    "graphic-content",
    "grooming",
    "hate-speech",
    "privacy-threats",
    "scams",
    "self-harm",
    "sextortion",
    "sexual-content",
    "substance-use",
    "violence",
}

_lock = threading.Lock()
_seen_by_path: dict[Path, set[tuple[str, str]]] = {}


def map_llm_category_to_keeper(
    llm_category: str | None,
    local_category: str | None,
) -> str | None:
    local_norm = (local_category or "").strip().lower().replace("_", "-")
    raw = (llm_category or "").strip().lower().replace(" ", "_")

    mapping = {
        "grooming": "grooming",
        "sextortion": "sextortion",
        "self_harm": "self-harm",
        "self-harm": "self-harm",
        "violence": "violence",
        "sexual": "sexual-content",
        "sexual_content": "sexual-content",
        "sexual-content": "sexual-content",
        "scams": "scams",
        "cyberbullying": "bullying",
        "bullying": "bullying",
        "drugs": "substance-use",
        "substance_use": "substance-use",
        "substance-use": "substance-use",
        "hate": "hate-speech",
        "hate_speech": "hate-speech",
        "hate-speech": "hate-speech",
        "eating_disorders": "eating-disorders",
        "eating-disorders": "eating-disorders",
        "gambling": "gambling",
        "graphic_content": "graphic-content",
        "graphic-content": "graphic-content",
        "privacy_threats": "privacy-threats",
        "privacy-threats": "privacy-threats",
    }

    if raw in mapping:
        return mapping[raw]
    if raw == "extremism":
        return local_norm if local_norm in {"violence", "hate-speech"} else "hate-speech"
    if raw in {"other", ""}:
        return local_norm if local_norm in KEEPER_CATEGORIES else None

    hyphenated = raw.replace("_", "-")
    if hyphenated in KEEPER_CATEGORIES:
        return hyphenated
    return local_norm if local_norm in KEEPER_CATEGORIES else None


def resolve_feedback_file_path() -> Path:
    custom = settings.llm_training_feedback_path.strip()
    if custom:
        return Path(custom)

    db_url = settings.database_url
    if db_url.startswith("sqlite:////"):
        db_file = Path("/" + db_url[len("sqlite:////") :].lstrip("/"))
        return db_file.parent / "feedback.jsonl"
    if db_url.startswith("sqlite:///"):
        raw_part = db_url[len("sqlite:///") :]
        if raw_part and raw_part != ":memory:":
            return Path(raw_part).resolve().parent / "feedback.jsonl"

    return Path("./feedback.jsonl").resolve()


_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\w)(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{3,4}\)?[\s.-]?)\d{3,4}[\s.-]?\d{3,4}(?!\w)")


def _scrub_obvious_pii(text: str) -> str:
    """Deterministic safety net for any email/phone PII missed by the LLM."""
    scrubbed = _EMAIL_RE.sub("[EMAIL]", text)
    scrubbed = _PHONE_RE.sub("[PHONE]", scrubbed)
    return scrubbed


def _make_preview(text: str) -> str:
    single_line = text.replace("\r", " ").replace("\n", " ").strip()
    return single_line if len(single_line) <= 300 else single_line[:300] + "…"


def normalize_text_hash(text: str) -> str:
    normalized = re.sub(r"\s+", " ", text.strip()).upper()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _load_seen_locked(path: Path) -> set[tuple[str, str]]:
    cached = _seen_by_path.get(path)
    if cached is not None:
        return cached

    seen: set[tuple[str, str]] = set()
    if path.exists():
        try:
            with path.open("r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    fam = str(row.get("FamilyId") or "")
                    text_hash = row.get("TextHash") or normalize_text_hash(
                        row.get("FullText") or row.get("TextPreview") or ""
                    )
                    if text_hash:
                        seen.add((fam, text_hash))
        except OSError as exc:
            logger.warning("Failed reading existing training feedback file %s: %s", path, exc)

    _seen_by_path[path] = seen
    return seen


def record_triage_training_feedback(
    *,
    family_id: str,
    device_id: str,
    device_name: str,
    platform: str,
    source: str,
    domain: str | None,
    text: str,
    local_category: str | None,
    local_severity: str | None,
    local_confidence: float | None,
    fingerprint: str | None,
    verdict: dict[str, Any],
    alert_created: bool,
    alert_id: str | None,
) -> bool:
    if not text or not text.strip():
        return False

    llm_confirmed = bool(verdict.get("should_alert")) and verdict.get("severity") in {"review", "high"}
    local_override = alert_created and not llm_confirmed
    local_norm = (local_category or "").strip().lower().replace("_", "-")

    if local_override:
        # Policy forced an alert despite the LLM suppressing it. The LLM verdict is the
        # preferred training label; the local model misfired.
        category = local_norm if local_norm in KEEPER_CATEGORIES else "other"
        expected_category = "none"
        tag = "false_positive"
        severity = (local_severity or "review").strip().lower()
        if severity not in {"review", "high"}:
            severity = "review"
    elif not llm_confirmed:
        tag = "false_positive"
        expected_category = "none"
        category = (
            local_norm
            if local_norm in KEEPER_CATEGORIES
            else (map_llm_category_to_keeper(verdict.get("category"), local_norm) or local_norm or "other")
        )
        severity = (local_severity or "review").strip().lower()
        if severity not in {"review", "high"}:
            severity = "review"
    else:
        mapped = map_llm_category_to_keeper(verdict.get("category"), local_norm)
        if mapped is None:
            return False
        if local_norm in KEEPER_CATEGORIES:
            category = local_norm
            tag = "true_positive" if mapped == local_norm else "wrong_category"
        else:
            category = mapped
            tag = "true_positive"
        expected_category = mapped
        if alert_created and local_norm in KEEPER_CATEGORIES:
            severity = (local_severity or "review").strip().lower()
            if severity not in {"review", "high"}:
                severity = "review"
        else:
            verdict_sev = str(verdict.get("severity") or "").strip().lower()
            severity = verdict_sev if verdict_sev in {"review", "high"} else "high"

    preview = _make_preview(text)
    raw_anon = verdict.get("anonymized_text")
    anonymized_text = _scrub_obvious_pii(raw_anon.strip()) if isinstance(raw_anon, str) and raw_anon.strip() else None
    anonymized_preview = _make_preview(anonymized_text) if anonymized_text else None
    text_hash = normalize_text_hash(text)
    path = resolve_feedback_file_path()

    entry = {
        "Id": uuid.uuid4().hex[:12],
        "Timestamp": datetime.now(UTC).isoformat(),
        "FamilyId": family_id,
        "DeviceId": device_id,
        "DeviceName": device_name,
        "Platform": platform,
        "Source": source,
        "ModelProfile": verdict.get("model"),
        "TextPreview": preview,
        "FullText": text,
        "AnonymizedPreview": anonymized_preview,
        "AnonymizedText": anonymized_text,
        "TextLength": len(text),
        "Category": category,
        "Severity": severity,
        "Confidence": verdict.get("confidence"),
        "LocalConfidence": local_confidence,
        "AlertSent": bool(alert_created),
        "AlertId": alert_id,
        "Details": (
            f"LLM triage ({verdict.get('model')}): "
            f"{'local_override' if local_override else ('alert_created' if alert_created else 'suppressed')}; "
            f"llm_category={verdict.get('category')}; "
            f"domain={domain or ''}; fingerprint={fingerprint or ''}"
        ),
        "FeedbackTag": tag,
        "ExpectedCategory": expected_category,
        "FeedbackNote": (
            f"auto:server_llm_confirmed(llm={verdict.get('category')})"
            if llm_confirmed
            else (
                f"auto:server_llm_suppressed_but_local_override(llm={verdict.get('category')})"
                if local_override
                else f"auto:server_llm_suppressed(llm={verdict.get('category')})"
            )
        ),
        "TextHash": text_hash,
    }

    with _lock:
        seen = _load_seen_locked(path)
        dedupe_key = (family_id, text_hash)
        if dedupe_key in seen:
            return False

        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            seen.add(dedupe_key)
            return True
        except OSError as exc:
            logger.warning("Failed writing training feedback to %s: %s", path, exc)
            return False


def _read_family_rows_locked(path: Path, allowed_family_ids: set[str]) -> list[dict[str, Any]]:
    if not path.exists() or not allowed_family_ids:
        return []

    rows: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if row.get("FamilyId") in allowed_family_ids:
                    rows.append(row)
    except OSError as exc:
        logger.warning("Failed reading training feedback file %s: %s", path, exc)
    return rows


def get_training_feedback_stats(allowed_family_ids: set[str]) -> dict[str, Any]:
    path = resolve_feedback_file_path()
    with _lock:
        rows = _read_family_rows_locked(path, allowed_family_ids)

    false_positives = sum(1 for r in rows if r.get("FeedbackTag") == "false_positive")
    true_positives = sum(1 for r in rows if r.get("FeedbackTag") == "true_positive")
    wrong_category = sum(1 for r in rows if r.get("FeedbackTag") == "wrong_category")
    anonymized_entries = sum(
        1 for r in rows if isinstance(r.get("AnonymizedText"), str) and r["AnonymizedText"].strip()
    )
    return {
        "enabled": bool(settings.llm_enabled and settings.llm_log_training_feedback),
        "total_entries": len(rows),
        "false_positives": false_positives,
        "true_positives": true_positives,
        "wrong_category": wrong_category,
        "anonymized_entries": anonymized_entries,
    }


def export_training_feedback_jsonl(allowed_family_ids: set[str], *, anonymized: bool = False) -> str:
    path = resolve_feedback_file_path()
    with _lock:
        rows = _read_family_rows_locked(path, allowed_family_ids)

    lines: list[str] = []
    for row in rows:
        if anonymized:
            anon_text = row.get("AnonymizedText")
            if not isinstance(anon_text, str) or not anon_text.strip():
                continue
            anon_text = anon_text.strip()
            anon_preview = row.get("AnonymizedPreview") or _make_preview(anon_text)
            exported = {
                k: v
                for k, v in row.items()
                if k not in {"FamilyId", "TextHash", "DeviceId", "DeviceName", "AnonymizedText", "AnonymizedPreview"}
            }
            exported["FullText"] = anon_text
            exported["TextPreview"] = anon_preview
            exported["TextLength"] = len(anon_text)
            exported["Anonymized"] = True
        else:
            exported = {k: v for k, v in row.items() if k not in {"FamilyId", "TextHash"}}
        lines.append(json.dumps(exported, ensure_ascii=False))
    return ("\n".join(lines) + "\n") if lines else ""


def clear_training_feedback(allowed_family_ids: set[str]) -> int:
    path = resolve_feedback_file_path()
    if not allowed_family_ids:
        return 0

    with _lock:
        if not path.exists():
            return 0

        kept_lines: list[str] = []
        removed = 0
        try:
            with path.open("r", encoding="utf-8") as f:
                for line in f:
                    raw = line.strip()
                    if not raw:
                        continue
                    try:
                        row = json.loads(raw)
                    except json.JSONDecodeError:
                        kept_lines.append(raw)
                        continue
                    if row.get("FamilyId") in allowed_family_ids:
                        removed += 1
                    else:
                        kept_lines.append(raw)

            if removed > 0:
                content = ("\n".join(kept_lines) + "\n") if kept_lines else ""
                path.write_text(content, encoding="utf-8")
                _seen_by_path.pop(path, None)
        except OSError as exc:
            logger.warning("Failed clearing training feedback file %s: %s", path, exc)
            return 0

    return removed
