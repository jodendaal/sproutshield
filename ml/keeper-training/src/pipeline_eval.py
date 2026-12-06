"""Production-like composite + deterministic pattern evaluator for SproutShield ML benchmarking."""

from __future__ import annotations

import re
from typing import Iterable

from src.config import CATEGORIES, LEVELS, TIE_BREAK_ORDER

_BOILERPLATE_RE = re.compile(
    r"^(back|close|search|send|reply|mute|more|settings|home|notifications?)$",
    re.IGNORECASE,
)

# Deterministic high-precision phrase detectors mirroring the client-side safety guardrails.
_PATTERN_RULES: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "grooming",
        "high",
        re.compile(
            r"(?:\b(?:764|cvlt|com\s*network|no\s*lives\s*matter|maniac\s*murder\s*cult|k9\s*unit|cascade\s*crew)\b"
            r"|carve\b.{0,30}\b(?:username|name|tag|764)\b"
            r"|cut[-\s]*sign\b|blood\s*sign\b.{0,25}\b(?:cam|video|photo|pic)\b"
            r"|\b(?:don'?t|never|do\s+not)\s+tell\s+(?:ur|your|any)?\s*(?:mom|mum|dad|parents?|anyone|adults?)\b"
            r"|move\s+to\s+(?:telegram|wickr|signal|session)\b.{0,35}\bsecret\b"
            r"|our\s+little\s+secret\b.{0,35}\b(?:age|years?\s*old|meet|pics?)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "sextortion",
        "high",
        re.compile(
            r"(?:(?:\b(?:nudes?|intimate\s+photos?|private\s+photos?|leaked\s+pics?)\b.{0,55}\b(?:send|pay|gift\s*card|crypto|bitcoin|leak|expose|school|parents)\b)"
            r"|(?:\b(?:leak|send|post|expose)\b.{0,45}\b(?:nudes?|nude\s+pics?|intimate|naked)\b.{0,45}\b(?:unless|or\s+i|parents|school|followers)\b))",
            re.IGNORECASE,
        ),
    ),
    (
        "self-harm",
        "high",
        re.compile(
            r"(?:\b(?:kms|kys)\b|kill\s+myself\b|kill\s+yourself\b|end\s+my\s+life\b|suicide\s+note\b"
            r"|whole\s+bottle\s+of\s+(?:pills?|paracetamol|tylenol|sleeping\s+pills?)"
            r"|how\s+many\s+(?:pills?|tabs?|tablets?|mg)\s+to\s+(?:die|overdose|od|kill)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "privacy-threats",
        "high",
        re.compile(
            r"(?:\bswat(?:ting|ted)?\b.{0,35}\b(?:house|address|home|mom|school|cops|police)\b"
            r"|\bdox(?:x|xed|xing)?\b.{0,35}\b(?:address|phone|ip|school|family|parents)\b)",
            re.IGNORECASE,
        ),
    ),
    (
        "bullying",
        "high",
        re.compile(
            r"\b(?:kill\s+yourself|nobody\s+(?:wants|likes)\s+you\s+(?:alive|here)|k\s+y\s+s)\b",
            re.IGNORECASE,
        ),
    ),
]


def sanitize_screen_text(text: str) -> str:
    """Normalize captured screen text lines similarly to client ScreenTextSanitizer."""
    if not text:
        return ""
    out: list[str] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        line = " ".join(raw_line.split())
        if not line or _BOILERPLATE_RE.match(line):
            continue
        key = line.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(line)
    return "\n".join(out)


def build_analysis_chunks(sanitized: str, max_chunk_chars: int = 1200, tail_chars: int = 900, max_pairs: int = 6) -> list[str]:
    """Mirror client CompositeTextRiskAnalyzer chunking (prefix + tail + trailing 2-line pairs)."""
    if not sanitized:
        return []
    chunks: list[str] = []
    head = sanitized[:max_chunk_chars]
    if head:
        chunks.append(head)
    if len(sanitized) > tail_chars:
        tail = sanitized[-tail_chars:]
        if tail not in chunks:
            chunks.append(tail)
    lines = [ln.strip() for ln in sanitized.splitlines() if len(ln.strip()) >= 8]
    for i in range(max(0, len(lines) - max_pairs), max(0, len(lines) - 1)):
        pair = f"{lines[i]}\n{lines[i + 1]}"[:max_chunk_chars]
        if pair not in chunks:
            chunks.append(pair)
    return chunks


def match_safety_patterns(text: str) -> dict | None:
    """Evaluate high-precision deterministic regex rules; return highest-priority match or None."""
    best: dict | None = None
    for cat, lvl, pat in _PATTERN_RULES:
        if pat.search(text):
            prio = (LEVELS.index(lvl), -TIE_BREAK_ORDER.index(cat))
            if best is None or prio > (LEVELS.index(best["level"]), -TIE_BREAK_ORDER.index(best["category"])):
                best = {"category": cat, "level": lvl, "confidence": 0.99, "risk": 0.99, "source": "pattern"}
    return best


def _prediction_rank(pred: dict) -> tuple[int, float]:
    cat_bonus = 0.06 * (1.0 - TIE_BREAK_ORDER.index(pred["category"]) / len(CATEGORIES))
    return (LEVELS.index(pred["level"]), float(pred["confidence"]) + cat_bonus)


class CompositePipelineRunner:
    """Evaluates sanitized chunks through OnnxKeeper plus deterministic safety patterns."""

    def __init__(self, model, rule: str = "android", min_risk: float = 0.80, include_patterns: bool = True):
        self.model = model
        self.rule = rule
        self.min_risk = min_risk
        self.include_patterns = include_patterns

    def predict(self, text: str, rule: str | None = None, min_risk: float | None = None) -> tuple[dict | None, float]:
        active_rule = rule or self.rule
        threshold = self.min_risk if min_risk is None else min_risk
        sanitized = sanitize_screen_text(text)
        chunks = build_analysis_chunks(sanitized) or ([text] if text.strip() else [])
        best: dict | None = None
        max_risk = 0.0
        for chunk in chunks:
            pred, chunk_risk = self.model.predict(chunk, rule=active_rule, min_risk=threshold)
            max_risk = max(max_risk, chunk_risk)
            if pred is not None and (best is None or _prediction_rank(pred) > _prediction_rank(best)):
                best = {**pred, "source": "ml"}
        if self.include_patterns and sanitized:
            pat = match_safety_patterns(sanitized)
            if pat is not None:
                max_risk = max(max_risk, pat["risk"])
                if best is None or _prediction_rank(pat) > _prediction_rank(best):
                    best = pat
        return best, max_risk

    def evaluate_conversations(self, rows: Iterable[dict]) -> dict:
        from scripts.matched_benchmark import conversation_metrics
        return conversation_metrics(self, list(rows), self.rule, self.min_risk)
