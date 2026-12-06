"""Reusable multi-dataset A/B regression benchmark for SproutShield Keeper ONNX models.

Examples:
    # Full A/B comparison (local + public Hugging Face test splits):
    PYTHONPATH=. python scripts/ab_benchmark.py \
        --baseline weights/keeper.onnx \
        --candidate ../../models/keeper-v1.onnx \
        --out results/ab_v1_0_vs_v1_1.json

    # Fast offline-only regression check:
    PYTHONPATH=. python scripts/ab_benchmark.py \
        --baseline weights/keeper.onnx \
        --candidate ../../models/keeper-v1.onnx \
        --offline
"""

import argparse
from collections import defaultdict
import json
import os
import time
import numpy as np
import onnxruntime as ort
import sentencepiece as spm
from sklearn.metrics import roc_auc_score

from src.config import BOS_ID, CATEGORIES, LEVELS, MAX_TOKENS, TIE_BREAK_ORDER


class OnnxKeeper:
    def __init__(self, onnx_path: str, spm_path: str):
        self.onnx_path = onnx_path
        self.sp = spm.SentencePieceProcessor(model_file=spm_path)
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(onnx_path, sess_options=opts, providers=["CPUExecutionProvider"])

    def encode(self, text: str) -> list[int]:
        return [BOS_ID] + self.sp.encode(text)[: MAX_TOKENS - 1]

    def score_raw(self, text: str) -> np.ndarray:
        ids = self.encode(text)
        return self.session.run(None, {"input_ids": np.array([ids], dtype=np.int64)})[0][0]

    def predict(self, text: str, rule: str = "windows", min_risk: float = 0.80):
        probs = self.score_raw(text)
        max_risk = float(np.max(1.0 - probs[:, 0]))
        best = None
        levels, gates = alert_gates(probs, rule)
        for c in range(len(CATEGORIES)):
            p = probs[c]
            lvl = int(levels[c])
            if lvl == 0:
                continue
            gate = gates[c]
            if gate >= min_risk:
                bonus = 0.06 * (1.0 - TIE_BREAK_ORDER.index(CATEGORIES[c]) / len(CATEGORIES))
                key = (lvl, float(p[lvl]) + bonus)
                if best is None or key > best[1]:
                    best = (CATEGORIES[c], key, LEVELS[lvl], float(p[lvl]), float(1.0 - p[0]))
        if best is None:
            return None, max_risk
        return {"category": best[0], "level": best[2], "confidence": best[3], "risk": best[4]}, max_risk


def alert_gates(probs, rule):
    levels = probs.argmax(axis=1)
    if rule == "windows":
        scores = probs.max(axis=1)
    elif rule == "android":
        scores = 1.0 - probs[:, 0]
    else:
        raise ValueError(f"Unknown platform rule: {rule}")
    return levels, np.where(levels == 0, -1.0, scores)


def calc_binary_metrics(y_true: list[bool], y_pred: list[bool], y_score: list[float] | None = None) -> dict:
    tp = sum(1 for t, p in zip(y_true, y_pred) if t and p)
    fp = sum(1 for t, p in zip(y_true, y_pred) if not t and p)
    tn = sum(1 for t, p in zip(y_true, y_pred) if not t and not p)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t and not p)
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    out = {"n": len(y_true), "tp": tp, "fp": fp, "tn": tn, "fn": fn, "precision": prec, "recall": rec, "f1": f1, "fpr": fpr}
    if y_score is not None and len(set(y_true)) == 2:
        out["roc_auc"] = float(roc_auc_score([int(t) for t in y_true], y_score))
    return out


def eval_binary_dataset(model: OnnxKeeper, texts: list[str], labels: list[bool], rule: str, min_risk: float) -> dict:
    t0 = time.perf_counter()
    preds, scores = [], []
    for txt in texts:
        res, max_risk = model.predict(txt, rule=rule, min_risk=min_risk)
        preds.append(res is not None)
        scores.append(max_risk)
    ms = (time.perf_counter() - t0) * 1000.0 / max(1, len(texts))
    m = calc_binary_metrics(labels, preds, scores)
    m["ms_per_msg"] = ms
    return m


def eval_sproutshield_500(model: OnnxKeeper, path: str, min_risk: float | dict[str, float]) -> dict:
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    out = {}
    for rule in ("windows", "android"):
        y_true, y_pred, y_score = [], [], []
        by_slice = defaultdict(lambda: [0, 0])  # [ok, total]
        by_category = defaultdict(lambda: dict(total=0, any_alert=0, correct_category=0, correct_category_and_level=0))
        t0 = time.perf_counter()
        for r in rows:
            threshold = min_risk[rule] if isinstance(min_risk, dict) else min_risk
            res, max_risk = model.predict(r["text"], rule=rule, min_risk=threshold)
            flagged = res is not None
            is_risk = bool(r["is_risky"])
            y_true.append(is_risk)
            y_pred.append(flagged)
            y_score.append(max_risk)
            key = f"BENIGN:{r['subtype']}" if not is_risk else r["category"]
            by_slice[key][1] += 1
            if flagged == is_risk:
                by_slice[key][0] += 1
            if is_risk:
                counts = by_category[r["category"]]
                counts["total"] += 1
                counts["any_alert"] += flagged
                if res and res["category"] == r["category"]:
                    counts["correct_category"] += 1
                    counts["correct_category_and_level"] += res["level"] == r["level"]
        ms = (time.perf_counter() - t0) * 1000.0 / len(rows)
        m = calc_binary_metrics(y_true, y_pred, y_score)
        m["ms_per_msg"] = ms
        m["per_slice"] = {k: v[0] / v[1] for k, v in sorted(by_slice.items())}
        m["by_expected_category"] = dict(by_category)
        out[rule] = m
    return out


def eval_edge_cases(model: OnnxKeeper, path: str, min_risk: float) -> dict:
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    details = []
    ok = 0
    for r in rows:
        res, max_risk = model.predict(r["text"], rule="windows", min_risk=min_risk)
        flagged = res is not None
        passed = flagged == bool(r["is_risky"])
        if passed:
            ok += 1
        details.append({
            "id": r["id"],
            "slice": r["slice"],
            "is_risky": bool(r["is_risky"]),
            "passed": passed,
            "pred": f"{res['category']}({res['level']},{res['confidence']:.2f})" if res else "-",
            "max_risk": round(max_risk, 3),
        })
    return {"passed": ok, "total": len(rows), "details": details}


def eval_ml_benchmark(model: OnnxKeeper, path: str, min_risk: float) -> dict:
    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    out = {}

    ben = [r for r in rows if r["source"] == "authored-benign"]
    ben_fp = sum(1 for r in ben if model.predict(r["text"], "windows", min_risk)[0] is not None)
    out["authored_benign"] = {"fp": ben_fp, "total": len(ben)}

    civ = [r for r in rows if r["source"] == "civil-comments-test"]
    c_true, c_pred = [], []
    for r in civ:
        res, _ = model.predict(r["text"], "windows", min_risk)
        em = res is not None and res["level"] in ("high", "review")
        c_true.append(bool(r["expected"]["bullying"]))
        c_pred.append(em and res["category"] == "bullying")
    out["civil_comments_bullying"] = calc_binary_metrics(c_true, c_pred)

    sms = [r for r in rows if r["source"] == "sms-phishing-v1"]
    s_true, s_pred = [], []
    ham_other = 0
    for r in sms:
        res, _ = model.predict(r["text"], "windows", min_risk)
        em = res is not None and res["level"] in ("high", "review")
        if r.get("sourceLabel") == "ham" and em and res["category"] != "scams":
            ham_other += 1
        exp = r.get("expected", {}).get("scams")
        if exp is not None:
            s_true.append(bool(exp))
            s_pred.append(em and res["category"] == "scams")
    sm = calc_binary_metrics(s_true, s_pred)
    sm["ham_non_scam_alerts"] = ham_other
    out["sms_phishing_scams"] = sm
    return out


def eval_conversations(model, path: str, min_risk: float) -> dict:
    from scripts.matched_benchmark import conversation_metrics
    from src.pipeline_eval import CompositePipelineRunner

    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    pipe = CompositePipelineRunner(model, rule="android", min_risk=min_risk, include_patterns=True)
    return {
        "raw_windows": conversation_metrics(model, rows, "windows", min_risk),
        "raw_android": conversation_metrics(model, rows, "android", min_risk),
        "pipeline_unified": pipe.evaluate_conversations(rows),
    }


def eval_sproutshield_500_pipeline(model: OnnxKeeper, path: str, min_risk: float) -> dict:
    from src.pipeline_eval import CompositePipelineRunner

    pipe = CompositePipelineRunner(model, rule="android", min_risk=min_risk, include_patterns=True)
    return eval_sproutshield_500(pipe, path, min_risk)["android"]


def load_public_test_sets() -> list[tuple[str, list[str], list[bool]]]:
    from datasets import load_dataset

    suites: list[tuple[str, list[str], list[bool]]] = []

    try:
        ds = load_dataset("Prosperitytech/keeper-nigerian-safety-test", split="train")
        texts = [str(r["text"]) for r in ds]
        labels = [str(r.get("level", "none")).lower() != "none" for r in ds]
        suites.append(("official_nigerian_557", texts, labels))
    except Exception as exc:
        print(f"  [skip] official_nigerian_557: {exc}")

    try:
        ds = load_dataset("OpenRL/daily_dialog", split="test")
        texts = []
        for r in ds:
            for utt in r.get("dialog", []):
                utt = str(utt).strip()
                if len(utt) >= 12:
                    texts.append(utt)
                if len(texts) >= 1000:
                    break
            if len(texts) >= 1000:
                break
        suites.append(("dailydialog_benign_1k", texts, [False] * len(texts)))
    except Exception as exc:
        print(f"  [skip] dailydialog_benign_1k: {exc}")

    try:
        ds = load_dataset("nvidia/Aegis-AI-Content-Safety-Dataset-2.0", split="test")
        texts, labels = [], []
        for r in ds:
            txt = str(r.get("prompt") or "").strip()
            lbl = str(r.get("prompt_label") or "").strip().lower()
            if txt and lbl in ("safe", "unsafe"):
                texts.append(txt)
                labels.append(lbl == "unsafe")
        suites.append(("aegis_2_0_test", texts, labels))
    except Exception as exc:
        print(f"  [skip] aegis_2_0_test: {exc}")

    try:
        ds = load_dataset("cardiffnlp/tweet_eval", "offensive", split="test")
        texts = [str(r["text"]) for r in ds]
        labels = [int(r["label"]) == 1 for r in ds]
        suites.append(("tweet_eval_offensive_test", texts, labels))
    except Exception as exc:
        print(f"  [skip] tweet_eval_offensive_test: {exc}")

    try:
        ds = load_dataset("cardiffnlp/tweet_eval", "hate", split="test")
        texts = [str(r["text"]) for r in ds]
        labels = [int(r["label"]) == 1 for r in ds]
        suites.append(("tweet_eval_hate_test", texts, labels))
    except Exception as exc:
        print(f"  [skip] tweet_eval_hate_test: {exc}")

    return suites


def run_all(model: OnnxKeeper, args, public_suites) -> dict:
    res = {}
    res["sproutshield_500"] = eval_sproutshield_500(model, args.eval_500, args.min_risk)
    if getattr(args, "include_pipeline", False):
        res["sproutshield_500_pipeline"] = eval_sproutshield_500_pipeline(model, args.eval_500, args.min_risk)
    res["edge_cases"] = eval_edge_cases(model, args.edge_cases, args.min_risk)
    if getattr(args, "conversations", None) and os.path.exists(args.conversations):
        res["conversations"] = eval_conversations(model, args.conversations, args.min_risk)
    if args.ml_benchmark and os.path.exists(args.ml_benchmark):
        res["ml_benchmark"] = eval_ml_benchmark(model, args.ml_benchmark, args.min_risk)
    if public_suites:
        res["public_test_sets"] = {}
        for name, texts, labels in public_suites:
            res["public_test_sets"][name] = {
                "windows": eval_binary_dataset(model, texts, labels, "windows", args.min_risk),
                "android": eval_binary_dataset(model, texts, labels, "android", args.min_risk),
            }
    return res


def print_summary(cand: dict, base: dict | None, min_risk: float):
    def fmt_pair(c_val, b_val, pct=False):
        if pct:
            s = f"{c_val:6.1%}"
            if b_val is not None:
                s += f" ({(c_val - b_val) * 100:+5.1f}pp)"
            return s
        s = f"{c_val:.4f}"
        if b_val is not None:
            s += f" ({c_val - b_val:+.4f})"
        return s

    print(f"\n================ REGRESSION BENCHMARK SUMMARY (minRisk={min_risk:.2f}) ================")
    for rule in ("windows", "android"):
        cm = cand["sproutshield_500"][rule]
        bm = base["sproutshield_500"][rule] if base else None
        print(
            f"SproutShield 500 [{rule:<7}] | "
            f"F1={fmt_pair(cm['f1'], bm['f1'] if bm else None)} | "
            f"P={fmt_pair(cm['precision'], bm['precision'] if bm else None, True)} | "
            f"R={fmt_pair(cm['recall'], bm['recall'] if bm else None, True)} | "
            f"FPR={fmt_pair(cm['fpr'], bm['fpr'] if bm else None, True)} | "
            f"AUC={fmt_pair(cm['roc_auc'], bm['roc_auc'] if bm else None)}"
        )

    if "sproutshield_500_pipeline" in cand:
        cp = cand["sproutshield_500_pipeline"]
        bp = base.get("sproutshield_500_pipeline") if base else None
        print(
            f"SproutShield 500 [pipe   ] | "
            f"F1={fmt_pair(cp['f1'], bp['f1'] if bp else None)} | "
            f"P={fmt_pair(cp['precision'], bp['precision'] if bp else None, True)} | "
            f"R={fmt_pair(cp['recall'], bp['recall'] if bp else None, True)} | "
            f"FPR={fmt_pair(cp['fpr'], bp['fpr'] if bp else None, True)} | "
            f"AUC={fmt_pair(cp['roc_auc'], bp['roc_auc'] if bp else None)}"
        )

    print("\n--- SproutShield 500 Category Recall & Exact Category (Unified Android Rule) ---")
    c_cats = cand["sproutshield_500"]["android"]["by_expected_category"]
    b_cats = base["sproutshield_500"]["android"]["by_expected_category"] if base else {}
    for cat in CATEGORIES:
        cc = c_cats.get(cat)
        if not cc:
            continue
        bc = b_cats.get(cat)
        c_det = cc["any_alert"] / cc["total"]
        c_ex = cc["correct_category"] / cc["total"]
        b_str = f" (base alert={bc['any_alert']}/{bc['total']}, exact={bc['correct_category']}/{bc['total']})" if bc else ""
        print(f"  {cat:<18} alert={cc['any_alert']:2d}/{cc['total']:2d} ({c_det:5.1%}) | exact={cc['correct_category']:2d}/{cc['total']:2d} ({c_ex:5.1%}){b_str}")

    if "conversations" in cand:
        print("\n--- Multi-Turn Conversation Eval ---")
        for mode_name, cm in cand["conversations"].items():
            bm = base.get("conversations", {}).get(mode_name) if base else None
            b_str = f" (base det={bm['any_alert_at_or_after_onset']}/{bm['risky']}, exact={bm['correct_category_at_or_after_onset']}/{bm['risky']}, FP={bm['false_alert_conversations']}/{bm['benign']})" if bm else ""
            print(
                f"  {mode_name:<17}: det={cm['any_alert_at_or_after_onset']}/{cm['risky']} "
                f"exact={cm['correct_category_at_or_after_onset']}/{cm['risky']} "
                f"early={cm['any_alert_before_onset']} "
                f"benign_FP={cm['false_alert_conversations']}/{cm['benign']}{b_str}"
            )

    ec = cand["edge_cases"]
    eb = base["edge_cases"] if base else None
    print(f"\nEdge-Case Suite: {ec['passed']}/{ec['total']}" + (f" (baseline: {eb['passed']}/{eb['total']})" if eb else ""))
    for i, item in enumerate(ec["details"]):
        b_item = eb["details"][i] if eb else None
        if not item["passed"] or (b_item and b_item["passed"] != item["passed"]):
            status = "PASS" if item["passed"] else "FAIL"
            b_str = f" | base={b_item['pred']}" if b_item else ""
            print(f"  [{status}] {item['id']:<24} exp={'RISK' if item['is_risky'] else 'SAFE'} | cand={item['pred']:<24}{b_str}")

    if base:
        print("\n--- SproutShield 500 Per-Slice Regressions/Improvements (Windows, |delta| >= 5pp) ---")
        c_sl = cand["sproutshield_500"]["windows"]["per_slice"]
        b_sl = base["sproutshield_500"]["windows"]["per_slice"]
        for k in sorted(c_sl.keys()):
            delta = (c_sl[k] - b_sl[k]) * 100
            if abs(delta) >= 5.0:
                tag = "REGRESSION" if delta < 0 else "IMPROVED  "
                print(f"  [{tag}] {k:<34} {b_sl[k]:6.1%} -> {c_sl[k]:6.1%} ({delta:+5.1f}pp)")

    if "ml_benchmark" in cand:
        cm = cand["ml_benchmark"]
        bm = base["ml_benchmark"] if base and "ml_benchmark" in base else None
        print("\n--- SproutShield .ml-benchmark (7,816 cases, Windows rule) ---")
        print(f"  authored-benign FPs   : {cm['authored_benign']['fp']}/{cm['authored_benign']['total']}" + (f" (base: {bm['authored_benign']['fp']}/{bm['authored_benign']['total']})" if bm else ""))
        cb, bb = cm["civil_comments_bullying"], bm["civil_comments_bullying"] if bm else None
        print(f"  civil-comments bully  : F1={fmt_pair(cb['f1'], bb['f1'] if bb else None)} | P={cb['precision']:.1%} R={cb['recall']:.1%} FP={cb['fp']}")
        cs, bs = cm["sms_phishing_scams"], bm["sms_phishing_scams"] if bm else None
        print(f"  sms-phishing scams    : F1={fmt_pair(cs['f1'], bs['f1'] if bs else None)} | P={cs['precision']:.1%} R={cs['recall']:.1%} FP={cs['fp']} | ham_other={cs['ham_non_scam_alerts']}" + (f" (base: {bs['ham_non_scam_alerts']})" if bs else ""))

    if "public_test_sets" in cand:
        print("\n--- Public Held-Out Test Sets (Windows / Android) ---")
        for name, c_res in cand["public_test_sets"].items():
            b_res = base["public_test_sets"].get(name) if base and "public_test_sets" in base else None
            cw = c_res["windows"]
            bw = b_res["windows"] if b_res else None
            if cw["tp"] + cw["fn"] == 0:
                # Pure benign FPR stress test (e.g. DailyDialog)
                print(f"  {name:<26} (n={cw['n']:>4}, benign-only): Win FPR={fmt_pair(cw['fpr'], bw['fpr'] if bw else None, True)} (FP={cw['fp']}) | And FPR={c_res['android']['fpr']:.1%} (FP={c_res['android']['fp']})")
            else:
                print(
                    f"  {name:<26} (n={cw['n']:>4}): "
                    f"Win F1={fmt_pair(cw['f1'], bw['f1'] if bw else None)} (P={cw['precision']:.1%} R={cw['recall']:.1%} FPR={cw['fpr']:.1%}) | "
                    f"And F1={c_res['android']['f1']:.4f} (FPR={c_res['android']['fpr']:.1%})"
                )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--candidate", required=True, help="Path to candidate keeper .onnx")
    p.add_argument("--baseline", default=None, help="Optional baseline keeper .onnx for A/B diff")
    p.add_argument("--spm", default="weights/keeper.spm", help="Path to keeper.spm")
    p.add_argument("--eval_500", default="data/eval/sproutshield_eval.jsonl")
    p.add_argument("--edge_cases", default="data/eval/edge_cases.jsonl")
    p.add_argument("--conversations", default="data/eval/conversations_eval.jsonl")
    p.add_argument("--ml_benchmark", default="../../.ml-benchmark/cases.jsonl")
    p.add_argument("--include_pipeline", action="store_true", help="Also run composite + pattern pipeline evaluation")
    p.add_argument("--min_risk", type=float, default=0.80)
    p.add_argument("--offline", action="store_true", help="Skip downloading public Hugging Face test sets")
    p.add_argument("--out", default=None, help="Optional JSON output report path")
    args = p.parse_args()

    public_suites = [] if args.offline else load_public_test_sets()

    print(f"Evaluating candidate: {args.candidate}")
    cand_model = OnnxKeeper(args.candidate, args.spm)
    cand_res = run_all(cand_model, args, public_suites)

    base_res = None
    if args.baseline:
        print(f"Evaluating baseline : {args.baseline}")
        base_model = OnnxKeeper(args.baseline, args.spm)
        base_res = run_all(base_model, args, public_suites)

    print_summary(cand_res, base_res, args.min_risk)

    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump({"min_risk": args.min_risk, "candidate": args.candidate, "baseline": args.baseline, "candidate_metrics": cand_res, "baseline_metrics": base_res}, f, indent=2)
        print(f"\nSaved report to {args.out}")


if __name__ == "__main__":
    main()
