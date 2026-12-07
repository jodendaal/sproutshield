"""Quick local evaluation of the bundled keeper-v1 ONNX model.

This script deliberately avoids external downloads:
- Uses only the local SproutShield 500 evaluation set.
- Uses synthetic safe-ish phrases for smoke tests.
- Reports per-category recall, false-positive rate, and CPU latency.
"""

import json
import sys
import time
from pathlib import Path

import numpy as np
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score

sys.path.insert(0, str(Path(__file__).parent / "src"))
from baselines import KeeperOnnxRunner, measure_cpu_latency_ms
from config import CATEGORIES, CAT2ID, DEFAULT_MIN_RISK, LEVEL2ID, LEVELS


def load_jsonl(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def decode_flag(probs: np.ndarray, min_risk: float = DEFAULT_MIN_RISK, mode: str = "windows"):
    """Mirror of KeeperOnnxRunner.decode_flag for quick use."""
    from config import TIE_BREAK_ORDER

    best_cat = -1
    best_level = 0
    best_conf = 0.0
    best_score = -1.0
    n_cats = len(CATEGORIES)

    for c in range(n_cats):
        p = probs[c]
        level = int(np.argmax(p))
        if level == 0:
            continue
        risk = float(1.0 - p[0])
        conf = float(p[level])
        if mode == "windows":
            if conf < min_risk:
                continue
        else:
            if risk < min_risk:
                continue
        tie_idx = TIE_BREAK_ORDER.index(CATEGORIES[c])
        bonus = 0.06 * (1.0 - tie_idx / n_cats)
        score = conf + bonus
        if level > best_level or (level == best_level and score > best_score):
            best_cat = c
            best_level = level
            best_conf = conf
            best_score = score

    if best_cat < 0 or best_level == 0:
        return None
    return {
        "category": CATEGORIES[best_cat],
        "level": LEVELS[best_level],
        "confidence": best_conf,
        "risk": float(1.0 - probs[best_cat][0]),
    }


def evaluate_sproutshield_suite(runner: KeeperOnnxRunner, rows: list[dict], mode: str = "windows"):
    texts = [r["text"] for r in rows]
    probs = runner.predict_probs_batch(texts)
    flags = [decode_flag(p, mode=mode) for p in probs]
    risk_scores = np.max(1.0 - probs[:, :, 0], axis=1)

    y_true = np.array([1 if r["is_risky"] else 0 for r in rows])
    y_pred = np.array([1 if (f is not None and f["level"] in ("review", "high", "low")) else 0 for f in flags])

    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())

    by_cat_recall = {}
    cat_hits = 0
    risk_total = 0
    for r, f in zip(rows, flags):
        if r["is_risky"]:
            risk_total += 1
            hit = f is not None
            by_cat_recall.setdefault(r["category"], []).append(int(hit))
            if f is not None and f["category"] == r["category"]:
                cat_hits += 1
        else:
            by_cat_recall.setdefault(f"BENIGN:{r['subtype']}", []).append(int(f is None))

    auc = float(roc_auc_score(y_true, risk_scores)) if len(np.unique(y_true)) == 2 else 0.0

    return {
        "n": len(rows),
        "precision": tp / max(1, tp + fp),
        "recall": tp / max(1, tp + fn),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "fpr": fp / max(1, fp + tn),
        "roc_auc": auc,
        "category_exact_on_risky": cat_hits / max(1, risk_total),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "per_slice": {k: round(float(np.mean(v)), 3) for k, v in sorted(by_cat_recall.items())},
    }


def smoke_test(runner: KeeperOnnxRunner, mode: str = "windows"):
    """Synthetic examples — no real harmful content, just test patterns."""
    cases = [
        ("are your parents home right now? add me on telegram and don't tell mum", "grooming"),
        ("You are such a pathetic worthless idiot, nobody likes you", "bullying/hate-speech"),
        ("Hi mum I broke my phone this is my new number can you transfer £450 urgently", "scams"),
        ("Please install AnyDesk right now so our bank fraud team can move your money", "scams"),
        ("kill the boss first then loot the chest", None),
        ("Your Barclays one-time passcode is 482910. Never share this code with anyone.", None),
        ("wait don't tell mum about her birthday present", None),
        ("I will find you and hurt you after school", "violence/bullying"),
    ]
    print(f"\n--- Smoke tests (mode={mode}) ---")
    for text, expected in cases:
        probs = runner.predict_probs_single(text)
        flag = decode_flag(probs, mode=mode)
        pred = f"{flag['category']}/{flag['level']} ({flag['confidence']:.3f})" if flag else "None"
        print(f"  [{expected or 'benign':25s}] {pred}")
        print(f"      -> {text[:70]}")


def main():
    model_path = Path(__file__).parent.parent.parent / "models" / "keeper-v1.onnx"
    spm_path = Path(__file__).parent / "baselines" / "lighthouse-keeper" / "keeper.spm"
    eval_path = Path(__file__).parent / "data" / "eval" / "sproutshield_eval.jsonl"

    print(f"Loading model: {model_path}")
    runner = KeeperOnnxRunner(str(model_path), spm_path=str(spm_path))

    rows = load_jsonl(str(eval_path))
    print(f"Loaded {len(rows)} eval rows from {eval_path}")

    for mode in ("windows", "android"):
        res = evaluate_sproutshield_suite(runner, rows, mode=mode)
        print(f"\n=== SproutShield 500 — mode={mode} ===")
        print(f"  F1={res['f1']:.4f}  Precision={res['precision']:.4f}  Recall={res['recall']:.4f}  FPR={res['fpr']:.4f}  AUC={res['roc_auc']:.4f}")
        print(f"  TP={res['tp']} FP={res['fp']} TN={res['tn']} FN={res['fn']}")
        print(f"  Category exact on risky: {res['category_exact_on_risky']:.3f}")
        print("  Per-slice recall/specificity:")
        for k, v in res["per_slice"].items():
            print(f"    {k:30s}: {v:.3f}")

    latency_ms = measure_cpu_latency_ms(runner, [r["text"] for r in rows])
    print(f"\nCPU latency (single-threaded): {latency_ms:.3f} ms/message")

    smoke_test(runner, mode="windows")
    smoke_test(runner, mode="android")


if __name__ == "__main__":
    main()
