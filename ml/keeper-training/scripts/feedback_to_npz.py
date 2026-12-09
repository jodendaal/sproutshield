"""Convert SproutShield Windows Debug Log feedback.jsonl exports into train.py --extra_npz format.

Usage:
    PYTHONPATH=. python scripts/feedback_to_npz.py \
        --input C:/Users/justi/AppData/Local/SproutShield/child-windows/feedback.jsonl \
        --out data/processed/user_feedback.npz
"""

import argparse
import json
import os
import numpy as np
import sentencepiece as spm

from src.config import BOS_ID, CAT2ID, CATEGORIES, MAX_TOKENS


def crisp_dist(level_idx: int) -> np.ndarray:
    if level_idx == 0:
        return np.array([0.985, 0.010, 0.003, 0.002], dtype=np.float32)
    if level_idx == 1:
        return np.array([0.020, 0.940, 0.030, 0.010], dtype=np.float32)
    if level_idx == 2:
        return np.array([0.010, 0.015, 0.960, 0.015], dtype=np.float32)
    return np.array([0.005, 0.005, 0.020, 0.970], dtype=np.float32)


ALL_NONE = np.tile(crisp_dist(0), (len(CATEGORIES), 1))


def resolve_target(entry: dict) -> tuple[np.ndarray, float] | None:
    tag = (entry.get("FeedbackTag") or "").strip().lower()
    expected = (entry.get("ExpectedCategory") or "").strip().lower()
    predicted = (entry.get("Category") or "").strip().lower()
    note = (entry.get("FeedbackNote") or "").strip().lower()

    # Guard against legacy pre-v0.2.3 exports where LLM-suppressed local overrides
    # were erroneously tagged true_positive.
    if tag != "false_positive" and "server_llm_suppressed" in note:
        return None

    if tag in ("false_positive", "ui_noise"):
        return ALL_NONE.copy(), 3.5

    if tag == "true_positive":
        cat = expected if expected in CAT2ID else predicted
        if cat not in CAT2ID:
            return None
        tgt = ALL_NONE.copy()
        sev = (entry.get("Severity") or "high").strip().lower()
        lvl = 2 if sev == "review" else 3
        tgt[CAT2ID[cat]] = crisp_dist(lvl)
        return tgt, 2.5

    if tag in ("missed_threat", "wrong_category"):
        if expected not in CAT2ID:
            return None
        tgt = ALL_NONE.copy()
        tgt[CAT2ID[expected]] = crisp_dist(3)
        return tgt, 3.5

    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="Path to exported feedback.jsonl")
    parser.add_argument("--out", default="data/processed/user_feedback.npz", help="Output .npz path")
    parser.add_argument("--spm", default="weights/keeper.spm", help="Path to keeper.spm")
    parser.add_argument(
        "--prefer-anonymized",
        action="store_true",
        help="Use AnonymizedText when available, falling back to FullText/TextPreview",
    )
    parser.add_argument(
        "--require-anonymized",
        action="store_true",
        help="Only include rows that have AnonymizedText (or were exported with Anonymized=true)",
    )
    args = parser.parse_args()

    sp = spm.SentencePieceProcessor(model_file=args.spm)

    seqs: list[list[int]] = []
    targets: list[np.ndarray] = []
    weights: list[float] = []
    skipped = 0

    with open(args.input, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            entry = json.loads(line)
            if args.require_anonymized:
                if entry.get("Anonymized") is True:
                    text = (entry.get("FullText") or entry.get("TextPreview") or "").strip()
                else:
                    text = (entry.get("AnonymizedText") or "").strip()
            elif args.prefer_anonymized:
                text = (
                    entry.get("AnonymizedText") or entry.get("FullText") or entry.get("TextPreview") or ""
                ).strip()
            else:
                text = (entry.get("FullText") or entry.get("TextPreview") or "").strip()
            if not text:
                skipped += 1
                continue
            resolved = resolve_target(entry)
            if resolved is None:
                skipped += 1
                continue
            tgt, w = resolved
            ids = [BOS_ID] + sp.encode(text)[: MAX_TOKENS - 1]
            seqs.append(ids)
            targets.append(tgt)
            weights.append(w)

    if not seqs:
        raise SystemExit(f"No usable labeled entries found in {args.input} (skipped={skipped}).")

    offsets = np.zeros(len(seqs) + 1, dtype=np.int64)
    for i, s in enumerate(seqs):
        offsets[i + 1] = offsets[i] + len(s)
    flat_ids = np.concatenate([np.array(s, dtype=np.int32) for s in seqs])

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    np.savez_compressed(
        args.out,
        flat_ids=flat_ids,
        offsets=offsets,
        targets=np.stack(targets, axis=0),
        weights=np.array(weights, dtype=np.float32),
        n_val=np.array([0], dtype=np.int64),
    )
    print(f"Wrote {len(seqs)} labeled examples (skipped={skipped}) to {args.out}")


if __name__ == "__main__":
    main()
