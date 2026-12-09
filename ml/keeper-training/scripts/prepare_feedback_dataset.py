"""Validate, clean, deduplicate, de-template, and split feedback JSONL for Keeper fine-tuning.

Outputs:
  - <out_train_npz>: train.py --extra_npz file (80% of unique clusters)
  - <out_holdout_jsonl>: strictly held-out 20% unique clusters for Old vs. New evaluation
  - <out_report>: JSON summary of validation, filtering, deduplication, and split counts

Example:
    PYTHONPATH=. python scripts/prepare_feedback_dataset.py \
        --input "C:/Users/justi/Downloads/feedback-anonymized (1).jsonl" \
        --out-train-npz data/private/feedback_train.npz \
        --out-holdout-jsonl data/private/feedback_holdout.jsonl \
        --out-report data/private/feedback_prep_report.json
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import random
import re
from pathlib import Path

import numpy as np
import sentencepiece as spm

from src.config import BOS_ID, CAT2ID, CATEGORIES, MAX_TOKENS
from src.dataset_split import flat_keys

DEV_SOURCES = {
    "Antigravity",
    "WindowsTerminal",
    "Code",
    "devenv",
    "powershell",
    "pwsh",
    "cmd",
    "Hermes",
    "explorer",
}

SELF_REF_SUBSTRINGS = (
    "sproutshield",
    "high-severity alerts",
    "instant safety alerts",
    "view alerts",
    "filter alerts by device",
    "detected in brave on",
)

# Realistic synthetic pools for de-templating LLM anonymization placeholders
# so Keeper does not learn literal "[USER_1]" -> benign shortcuts.
_FIRST_NAMES = [
    "Alex", "Sam", "Jordan", "Taylor", "Morgan", "Jamie", "Casey", "Riley",
    "Charlie", "Hannah", "Oliver", "Amelia", "Liam", "Chloe", "Noah", "Sophie",
    "Jack", "Emily", "Lucas", "Mia", "Ethan", "Grace", "Ben", "Ella",
]
_LAST_NAMES = [
    "Smith", "Jones", "Taylor", "Brown", "Wilson", "Davies", "Evans", "Thomas",
    "Roberts", "Walker", "Wright", "Thompson", "White", "Hughes", "Edwards", "Green",
]
_LOCATIONS = [
    "High Street", "Station Road", "Oak Avenue", "Park Lane", "London Road",
    "Church Street", "Victoria Road", "Green Lane", "Reading", "Bristol",
    "Guildford", "Oxford", "Leeds", "Manchester", "Cambridge", "York",
]
_SCHOOLS = [
    "Oakridge High", "Westfield Academy", "St Marys School", "Northgate College",
    "Riverside Secondary", "Hillcrest School", "Meadowbrook High", "Parkside Academy",
]
_DOMAINS = [
    "example.com", "shop-online.co.uk", "news-daily.org", "community-forum.net",
    "parcel-track.co.uk", "local-events.org", "cloud-docs.net",
]

_PLACEHOLDER_RE = re.compile(r"\[(USER_\d+|USER|PERSON|LOCATION|SCHOOL|EMAIL|PHONE|URL|ID|DEVICE)\]")


def crisp_dist(level_idx: int) -> np.ndarray:
    if level_idx == 0:
        return np.array([0.985, 0.010, 0.003, 0.002], dtype=np.float32)
    if level_idx == 1:
        return np.array([0.020, 0.940, 0.030, 0.010], dtype=np.float32)
    if level_idx == 2:
        return np.array([0.010, 0.015, 0.960, 0.015], dtype=np.float32)
    return np.array([0.005, 0.005, 0.020, 0.970], dtype=np.float32)


ALL_NONE = np.tile(crisp_dist(0), (len(CATEGORIES), 1))


def detemplate_text(text: str, seed_key: str) -> str:
    """Replace anonymization placeholders with deterministic realistic substitutes."""
    if "[" not in text:
        return text
    seed_int = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16)
    rng = random.Random(seed_int)
    user_map: dict[str, str] = {}
    used_names: set[str] = set()

    def _pick_name() -> str:
        for _ in range(10):
            n = rng.choice(_FIRST_NAMES)
            if n not in used_names:
                used_names.add(n)
                return n
        return rng.choice(_FIRST_NAMES)

    def _replace(match: re.Match[str]) -> str:
        token = match.group(1)
        if token.startswith("USER"):
            if token not in user_map:
                user_map[token] = _pick_name()
            return user_map[token]
        if token == "PERSON":
            return f"{rng.choice(_FIRST_NAMES)} {rng.choice(_LAST_NAMES)}"
        if token == "LOCATION":
            return rng.choice(_LOCATIONS)
        if token == "SCHOOL":
            return rng.choice(_SCHOOLS)
        if token == "EMAIL":
            name = rng.choice(_FIRST_NAMES).lower()
            dom = rng.choice(_DOMAINS)
            return f"{name}.{rng.randint(10, 99)}@{dom}"
        if token == "PHONE":
            return f"07700 {rng.randint(100000, 999999)}"
        if token == "URL":
            return f"https://{rng.choice(_DOMAINS)}/p/{rng.randint(1000, 9999)}"
        if token == "ID":
            return f"REF-{rng.randint(10000, 99999)}"
        if token == "DEVICE":
            return rng.choice(["Phone", "Laptop", "Tablet", "Desktop"])
        return match.group(0)

    return _PLACEHOLDER_RE.sub(_replace, text)


def _shingles(text: str, k: int = 5) -> set[str]:
    words = re.findall(r"\w+", text.lower())
    if len(words) < k:
        return {" ".join(words)} if words else set()
    return {" ".join(words[i : i + k]) for i in range(len(words) - k + 1)}


def _is_self_referential(text: str) -> bool:
    low = text.lower()
    return any(sub in low for sub in SELF_REF_SUBSTRINGS)


def _extract_text(entry: dict, require_anonymized: bool, prefer_anonymized: bool) -> str:
    if require_anonymized:
        if entry.get("Anonymized") is True:
            return (entry.get("FullText") or entry.get("TextPreview") or "").strip()
        return (entry.get("AnonymizedText") or "").strip()
    if prefer_anonymized:
        return (entry.get("AnonymizedText") or entry.get("FullText") or entry.get("TextPreview") or "").strip()
    return (entry.get("FullText") or entry.get("TextPreview") or "").strip()


def _resolve_label(
    entry: dict,
    include_positives: bool,
    fp_weight: float,
    pos_weight: float,
) -> tuple[str, np.ndarray, float, bool] | None:
    """Return (label_category_or_none, target_probs, weight, is_risky) or None to skip."""
    tag = (entry.get("FeedbackTag") or "").strip().lower()
    expected = (entry.get("ExpectedCategory") or "").strip().lower()
    predicted = (entry.get("Category") or "").strip().lower()
    note = (entry.get("FeedbackNote") or "").strip().lower()

    # Guard against legacy pre-v0.2.3 mis-tagged suppressed overrides
    if tag != "false_positive" and "server_llm_suppressed" in note:
        return None

    if tag in ("false_positive", "ui_noise"):
        return "none", ALL_NONE.copy(), fp_weight, False

    if not include_positives:
        return None

    if tag == "true_positive":
        cat = expected if expected in CAT2ID else predicted
        if cat not in CAT2ID:
            return None
        tgt = ALL_NONE.copy()
        sev = (entry.get("Severity") or "high").strip().lower()
        tgt[CAT2ID[cat]] = crisp_dist(2 if sev == "review" else 3)
        return cat, tgt, pos_weight, True

    if tag in ("missed_threat", "wrong_category"):
        if expected not in CAT2ID:
            return None
        tgt = ALL_NONE.copy()
        tgt[CAT2ID[expected]] = crisp_dist(3)
        return expected, tgt, pos_weight, True

    return None


def _load_blocked_token_keys(sp: spm.SentencePieceProcessor, base_dataset: str | None) -> set[bytes]:
    blocked: set[bytes] = set()

    def _add_text(t: str):
        ids = [BOS_ID] + sp.encode(t)[: MAX_TOKENS - 1]
        blocked.add(np.asarray(ids, dtype=np.int32).tobytes())

    for eval_path in (
        Path("data/eval/sproutshield_eval.jsonl"),
        Path("data/eval/edge_cases.jsonl"),
        Path("data/eval/conversations_eval.jsonl"),
    ):
        if not eval_path.exists():
            continue
        with eval_path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                if "text" in row and isinstance(row["text"], str):
                    _add_text(row["text"])
                if "windows" in row and isinstance(row["windows"], list):
                    for w in row["windows"]:
                        if isinstance(w, str):
                            _add_text(w)

    if base_dataset and Path(base_dataset).exists():
        with np.load(base_dataset) as data:
            n_val = int(data["n_val"][0]) if "n_val" in data else 0
            if n_val > 0:
                val_offsets = data["offsets"][: n_val + 1]
                val_flat = data["flat_ids"][: int(val_offsets[-1])].astype(np.int32)
                blocked.update(flat_keys(val_flat, val_offsets))

    return blocked


def _cluster_dedup(records: list[dict]) -> tuple[list[dict], int]:
    """Deduplicate sliding-window near-duplicates within (Platform, Source).

    Within each cluster, keeps the representative with the highest LocalConfidence
    so we train/evaluate on the hardest trigger per screen/post.
    """
    by_group: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for rec in records:
        by_group[(rec["platform"], rec["source"])].append(rec)

    kept: list[dict] = []
    dropped = 0
    for _, items in by_group.items():
        clusters: list[tuple[set[str], dict]] = []
        for rec in items:
            sh = _shingles(rec["raw_text"])
            if not sh:
                dropped += 1
                continue
            matched_idx = None
            for idx in range(max(0, len(clusters) - 25), len(clusters)):
                rep_sh = clusters[idx][0]
                inter = len(sh & rep_sh)
                union = len(sh | rep_sh)
                overlap_min = inter / max(1, min(len(sh), len(rep_sh)))
                if (inter / max(1, union)) >= 0.25 or overlap_min >= 0.45:
                    matched_idx = idx
                    break
            if matched_idx is None:
                clusters.append((sh, rec))
            else:
                dropped += 1
                prev_sh, prev_rec = clusters[matched_idx]
                if (rec["local_confidence"] or 0.0) > (prev_rec["local_confidence"] or 0.0):
                    clusters[matched_idx] = (prev_sh | sh, rec)
                else:
                    clusters[matched_idx] = (prev_sh | sh, prev_rec)
        kept.extend(rec for _, rec in clusters)
    return kept, dropped


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", nargs="+", required=True, help="One or more feedback JSONL files")
    p.add_argument("--spm", default="weights/keeper.spm", help="SentencePiece model path")
    p.add_argument(
        "--base-dataset",
        default="data/processed/v1_2_distilled.npz",
        help="Base dataset NPZ whose validation split must be disjoint from extra train rows",
    )
    p.add_argument("--out-train-npz", default="data/private/feedback_train.npz")
    p.add_argument("--out-holdout-jsonl", default="data/private/feedback_holdout.jsonl")
    p.add_argument("--out-report", default="data/private/feedback_prep_report.json")
    p.add_argument("--holdout-frac", type=float, default=0.20, help="Fraction of unique clusters held out for eval")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--fp-weight", type=float, default=2.5, help="Sample weight for confirmed false positives")
    p.add_argument("--pos-weight", type=float, default=2.5, help="Sample weight for confirmed positives")
    p.add_argument("--include-dev", action="store_true", help="Include dev/IDE sources (excluded by default)")
    p.add_argument("--include-self-ref", action="store_true", help="Include SproutShield UI/alert rows")
    p.add_argument("--include-positives", action="store_true", help="Include auto-confirmed positives (default: FPs only)")
    p.add_argument("--require-anonymized", action="store_true", help="Skip rows without AnonymizedText / Anonymized=true")
    p.add_argument("--no-detemplate", action="store_true", help="Keep literal [USER_1]/[LOCATION] placeholders")
    args = p.parse_args()

    sp = spm.SentencePieceProcessor(model_file=args.spm)
    blocked_keys = _load_blocked_token_keys(sp, args.base_dataset)

    stats = collections.Counter()
    candidates: list[dict] = []

    for in_path in args.input:
        with open(in_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                stats["raw_lines"] += 1
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    stats["skip_bad_json"] += 1
                    continue

                raw_text = _extract_text(
                    entry,
                    require_anonymized=args.require_anonymized,
                    prefer_anonymized=True,
                )
                if len(raw_text) < 10:
                    stats["skip_empty_or_short"] += 1
                    continue

                source = str(entry.get("Source") or "unknown")
                if not args.include_dev and source in DEV_SOURCES:
                    stats["skip_dev_source"] += 1
                    continue

                if not args.include_self_ref and _is_self_referential(raw_text):
                    stats["skip_self_ref"] += 1
                    continue

                resolved = _resolve_label(
                    entry,
                    include_positives=args.include_positives,
                    fp_weight=args.fp_weight,
                    pos_weight=args.pos_weight,
                )
                if resolved is None:
                    stats["skip_label_policy"] += 1
                    continue

                label_cat, tgt, weight, is_risky = resolved
                final_text = (
                    raw_text
                    if args.no_detemplate
                    else detemplate_text(raw_text, seed_key=str(entry.get("Id") or raw_text))
                )
                ids = [BOS_ID] + sp.encode(final_text)[: MAX_TOKENS - 1]
                tok_key = np.asarray(ids, dtype=np.int32).tobytes()
                if tok_key in blocked_keys:
                    stats["skip_eval_or_val_overlap"] += 1
                    continue

                candidates.append(
                    {
                        "id": str(entry.get("Id") or ""),
                        "platform": str(entry.get("Platform") or "unknown"),
                        "source": source,
                        "predicted_category": str(entry.get("Category") or "other"),
                        "expected_category": label_cat,
                        "is_risky": is_risky,
                        "local_confidence": entry.get("LocalConfidence"),
                        "raw_text": raw_text,
                        "text": final_text,
                        "ids": ids,
                        "target": tgt,
                        "weight": weight,
                    }
                )

    deduped, dropped_dups = _cluster_dedup(candidates)
    stats["dropped_near_duplicates"] = dropped_dups
    stats["unique_clusters"] = len(deduped)

    if not deduped:
        raise SystemExit("No usable feedback clusters remained after filtering.")

    # Stratified cluster split by (is_risky, predicted_category, platform)
    rng = random.Random(args.seed)
    strata: dict[tuple, list[dict]] = collections.defaultdict(list)
    for rec in deduped:
        strata[(rec["is_risky"], rec["predicted_category"], rec["platform"])].append(rec)

    train_recs: list[dict] = []
    holdout_recs: list[dict] = []
    for _, group in sorted(strata.items()):
        rng.shuffle(group)
        if len(group) == 1:
            train_recs.extend(group)
            continue
        n_hold = max(1, int(round(len(group) * args.holdout_frac)))
        if n_hold >= len(group):
            n_hold = len(group) - 1
        holdout_recs.extend(group[:n_hold])
        train_recs.extend(group[n_hold:])

    # Ensure zero token-key overlap between train and holdout
    holdout_keys = {np.asarray(r["ids"], dtype=np.int32).tobytes() for r in holdout_recs}
    train_recs = [r for r in train_recs if np.asarray(r["ids"], dtype=np.int32).tobytes() not in holdout_keys]

    # Write train NPZ
    offsets = np.zeros(len(train_recs) + 1, dtype=np.int64)
    for i, rec in enumerate(train_recs):
        offsets[i + 1] = offsets[i] + len(rec["ids"])
    flat_ids = np.concatenate([np.array(rec["ids"], dtype=np.int32) for rec in train_recs])
    targets = np.stack([rec["target"] for rec in train_recs], axis=0)
    weights = np.array([rec["weight"] for rec in train_recs], dtype=np.float32)

    for out_p in (args.out_train_npz, args.out_holdout_jsonl, args.out_report):
        os.makedirs(os.path.dirname(os.path.abspath(out_p)), exist_ok=True)

    np.savez_compressed(
        args.out_train_npz,
        flat_ids=flat_ids,
        offsets=offsets,
        targets=targets,
        weights=weights,
        n_val=np.array([0], dtype=np.int64),
    )

    with open(args.out_holdout_jsonl, "w", encoding="utf-8") as f:
        for rec in holdout_recs:
            row = {
                "id": rec["id"],
                "platform": rec["platform"],
                "source": rec["source"],
                "predicted_category": rec["predicted_category"],
                "expected_category": rec["expected_category"],
                "is_risky": rec["is_risky"],
                "local_confidence": rec["local_confidence"],
                "text": rec["text"],
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    report = {
        "inputs": args.input,
        "counts": dict(stats),
        "train_clusters": len(train_recs),
        "holdout_clusters": len(holdout_recs),
        "train_by_predicted_category": dict(collections.Counter(r["predicted_category"] for r in train_recs)),
        "holdout_by_predicted_category": dict(collections.Counter(r["predicted_category"] for r in holdout_recs)),
        "train_by_platform": dict(collections.Counter(r["platform"] for r in train_recs)),
        "holdout_by_platform": dict(collections.Counter(r["platform"] for r in holdout_recs)),
        "detemplated": not args.no_detemplate,
        "include_positives": args.include_positives,
        "include_dev": args.include_dev,
    }
    with open(args.out_report, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    print(
        f"Prepared feedback dataset: raw={stats['raw_lines']} -> unique={len(deduped)} "
        f"(train={len(train_recs)}, holdout={len(holdout_recs)}, "
        f"dropped_dups={dropped_dups}, skip_dev={stats['skip_dev_source']}, "
        f"skip_self_ref={stats['skip_self_ref']})"
    )
    print(f"  Train NPZ:     {args.out_train_npz}")
    print(f"  Holdout JSONL: {args.out_holdout_jsonl}")
    print(f"  Prep report:   {args.out_report}")


if __name__ == "__main__":
    main()
