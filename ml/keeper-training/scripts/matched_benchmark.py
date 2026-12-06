"""Compare local ONNX models on untouched test labels at a common benign SMS alert budget."""

import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from scripts.ab_benchmark import OnnxKeeper, alert_gates, eval_sproutshield_500
from src.config import CATEGORIES
from src.dataset_split import flat_keys


def choose_threshold(scores, budget):
    if not scores or not 0 <= budget < 1 or not np.isfinite(scores).all():
        raise ValueError("Need finite calibration scores and an alert budget in [0, 1)")
    return threshold_for_count(scores, math.floor(len(scores) * budget))


def threshold_for_count(scores, allowed):
    if not scores or not 0 <= allowed <= len(scores) or not np.isfinite(scores).all():
        raise ValueError("Invalid calibration scores or allowed alert count")
    if allowed == len(scores):
        return 0.0
    boundary = sorted(scores, reverse=True)[allowed]
    threshold = max(0.0, float(np.nextafter(np.float32(boundary), np.float32(np.inf))))
    if threshold > 1:
        raise ValueError("No threshold in [0, 1] meets the requested budget")
    return threshold


def conversation_metrics(model, rows, rule, threshold):
    benign = false_alerts = risky = early = detected = 0
    delays = []
    for row in rows:
        windows, onset, category = row["windows"], row["first_actionable_turn"], row["category"]
        if not isinstance(windows, list) or not windows or not all(isinstance(w, str) and w.strip() for w in windows):
            raise ValueError("Each conversation needs at least one nonempty text window")
        if onset is None:
            if category != "none":
                raise ValueError("Benign conversations must have category 'none'")
            benign += 1
        elif type(onset) is not int or not 1 <= onset <= len(windows) or category not in CATEGORIES:
            raise ValueError("Expected a known risk and a 1-based first_actionable_turn within windows")
        else:
            risky += 1
        preds = [model.predict(w, rule, threshold)[0] for w in windows]
        if onset is None:
            false_alerts += any(preds)
        else:
            early += any(preds[:onset - 1])
            after = preds[onset - 1:]
            detected += any(after)
            for delay, pred in enumerate(after):
                if pred and pred["category"] == category:
                    delays.append(delay)
                    break
    if not benign or not risky:
        raise ValueError("Reviewed suite needs both benign and risky conversations")
    return {"benign": benign, "false_alert_conversations": false_alerts,
            "false_alerts_per_1000_benign_conversations": 1000 * false_alerts / benign,
            "risky": risky, "any_alert_before_onset": early, "any_alert_at_or_after_onset": detected,
            "correct_category_at_or_after_onset": len(delays), "missed_correct_category": risky - len(delays),
            "median_turns_to_correct_alert_among_detected": float(np.median(delays)) if delays else None}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--baseline", default="weights/keeper.onnx")
    p.add_argument("--candidate", default="../../models/keeper-v1.onnx")
    p.add_argument("--spm", default="weights/keeper.spm")
    p.add_argument("--calibration", default="../../.ml-benchmark/cases.jsonl")
    p.add_argument("--test", default="data/eval/sproutshield_eval.jsonl")
    p.add_argument("--dataset", default="data/processed/v1_1_dataset.npz")
    policy = p.add_mutually_exclusive_group()
    policy.add_argument("--budget", type=float, default=0.01)
    policy.add_argument("--match-baseline", action="store_true",
                        help="Match the baseline's calibration alert count at its 0.80 operating point, per platform")
    p.add_argument("--conversations", type=Path, help="Optional independently reviewed JSONL of ordered device text windows")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    with np.load(args.dataset) as data:
        blocked = set(flat_keys(data["flat_ids"].astype(np.int32), data["offsets"]))
    report = {"budget": "baseline at 0.80" if args.match_baseline else args.budget, "calibration_source": "sms-phishing-v1:ham",
              "test": Path(args.test).name, "models": {}}
    baseline_counts = {}
    conversations = []
    if args.conversations:
        conversations = [json.loads(line) for line in args.conversations.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not conversations:
            raise ValueError("Empty conversation suite")
    for name, path in (("baseline", args.baseline), ("candidate", args.candidate)):
        model = OnnxKeeper(path, args.spm)
        def key(text):
            return np.asarray(model.encode(text), dtype=np.int32).tobytes()
        with open(args.test, encoding="utf-8") as f:
            test = {key(json.loads(line)["text"]) for line in f if line.strip()}
        if not test.isdisjoint(blocked):
            raise ValueError("Test inputs overlap the supplied development dataset")
        reviewed = {key(w) for row in conversations for w in row["windows"]}
        if not reviewed.isdisjoint(blocked | test):
            raise ValueError("Reviewed conversation inputs overlap the development or 500-case suite")
        seen = blocked | test | reviewed
        scores = {"windows": [], "android": []}
        with open(args.calibration, encoding="utf-8") as f:
            for line in f:
                row = json.loads(line)
                if (row["source"], row["sourceLabel"]) != ("sms-phishing-v1", "ham"):
                    continue
                k = key(row["text"])
                if k in seen:
                    continue
                seen.add(k)
                probs = model.score_raw(row["text"])
                for rule in scores:
                    scores[rule].append(float(alert_gates(probs, rule)[1].max()))
        if args.match_baseline:
            if name == "baseline":
                if not all(s and np.isfinite(s).all() for s in scores.values()):
                    raise ValueError("Missing or nonfinite calibration scores")
                thresholds = {r: float(np.float32(0.8)) for r in scores}
                baseline_counts = {r: sum(x >= thresholds[r] for x in s) for r, s in scores.items()}
            else:
                thresholds = {r: threshold_for_count(s, baseline_counts[r]) for r, s in scores.items()}
        else:
            thresholds = {r: choose_threshold(s, args.budget) for r, s in scores.items()}
        metrics = eval_sproutshield_500(model, args.test, thresholds)
        report["models"][name] = {
            "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
            "calibration_n": len(scores["windows"]), "thresholds": thresholds,
            "calibration_alerts": {r: sum(x >= thresholds[r] for x in s) for r, s in scores.items()},
            "test_metrics": metrics,
        }
        if conversations:
            report["models"][name]["conversation_metrics"] = {
                r: conversation_metrics(model, conversations, r, t) for r, t in thresholds.items()
            }
        for r, m in metrics.items():
            print(f"{name} {r}: threshold={thresholds[r]:.5f}, test TP={m['tp']}, FP={m['fp']}")
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
