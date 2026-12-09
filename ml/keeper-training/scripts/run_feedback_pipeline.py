"""End-to-end reusable feedback fine-tuning & Old vs. New benchmark pipeline.

Stages:
  1. Prepare feedback JSONL (validate, filter dev/self-ref, cluster-dedup, de-template, 80/20 split)
  2. Surgical fine-tune from current v1.2 FP32 checkpoint with v1_2_distilled replay
  3. Calibrate head @ 360 SMS ham budget (ROC-preserving) & export FP32 + INT8 ONNX
  4. Evaluate Old (../../models/keeper-v1.onnx) vs. New candidate across:
     - Held-out 20% real-world feedback split (Windows & Android @ 0.80 and 0.50)
     - ab_benchmark.py --offline --include_pipeline (SproutShield 500, Edge Cases, Pipeline)
     - matched_benchmark.py --match-baseline --conversations (SMS ham + 28 multi-turn convos)

Never overwrites ../../models/keeper-v1.onnx; inspect the summary report first.

Example:
    PYTHONPATH=. python -u scripts/run_feedback_pipeline.py \
        --run-name fb_test_v1 \
        --feedback "C:/Users/justi/Downloads/feedback-anonymized (1).jsonl"
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import subprocess
import sys
from pathlib import Path

from scripts.ab_benchmark import OnnxKeeper


def _run_step(cmd: list[str], label: str) -> None:
    print(f"\n{'=' * 72}\n[STEP] {label}\nCMD: {' '.join(cmd)}\n{'=' * 72}", flush=True)
    env = os.environ.copy()
    env["PYTHONPATH"] = "."
    proc = subprocess.run(cmd, env=env)
    if proc.returncode != 0:
        raise SystemExit(f"Step '{label}' failed with exit code {proc.returncode}")


def eval_holdout_feedback(
    baseline_onnx: str,
    candidate_onnx: str,
    spm_path: str,
    holdout_jsonl: str,
) -> dict:
    rows = [json.loads(line) for line in open(holdout_jsonl, encoding="utf-8") if line.strip()]
    out: dict = {"n": len(rows), "models": {}}

    for name, onnx_path in (("baseline", baseline_onnx), ("candidate", candidate_onnx)):
        model = OnnxKeeper(onnx_path, spm_path)
        model_res: dict = {}
        for rule in ("windows", "android"):
            benign_n = 0
            fp_80 = 0
            fp_50 = 0
            risky_n = 0
            tp_80 = 0
            benign_risks: list[float] = []
            by_cat = collections.defaultdict(lambda: {"n": 0, "fp_80": 0, "fp_50": 0})

            for r in rows:
                pred80, max_risk = model.predict(r["text"], rule=rule, min_risk=0.80)
                pred50, _ = model.predict(r["text"], rule=rule, min_risk=0.50)
                if r.get("is_risky"):
                    risky_n += 1
                    if pred80 is not None:
                        tp_80 += 1
                else:
                    benign_n += 1
                    benign_risks.append(max_risk)
                    cat = r.get("predicted_category") or "other"
                    by_cat[cat]["n"] += 1
                    if pred80 is not None:
                        fp_80 += 1
                        by_cat[cat]["fp_80"] += 1
                    if pred50 is not None:
                        fp_50 += 1
                        by_cat[cat]["fp_50"] += 1

            model_res[rule] = {
                "benign_n": benign_n,
                "fp_at_080": fp_80,
                "fpr_at_080": (fp_80 / benign_n) if benign_n else 0.0,
                "fp_at_050": fp_50,
                "fpr_at_050": (fp_50 / benign_n) if benign_n else 0.0,
                "mean_benign_risk": (sum(benign_risks) / len(benign_risks)) if benign_risks else 0.0,
                "risky_n": risky_n,
                "tp_at_080": tp_80,
                "by_predicted_category": dict(by_cat),
            }
        out["models"][name] = model_res
    return out


def _fmt_delta(old: float, new: float, pct: bool = False, lower_is_better: bool = False) -> str:
    d = new - old
    sign = "+" if d >= 0 else ""
    if pct:
        s = f"{old * 100:.2f}% -> {new * 100:.2f}% ({sign}{d * 100:.2f} pp)"
    else:
        s = f"{old:.4f} -> {new:.4f} ({sign}{d:.4f})"
    if abs(d) < 1e-6:
        return s
    better = (d < 0) if lower_is_better else (d > 0)
    return s + (" [better]" if better else " [worse]")


def print_summary(holdout_res: dict, ab_res: dict, matched_res: dict) -> None:
    print("\n" + "=" * 72)
    print("OLD (v1.2 baseline) vs NEW (feedback-tuned candidate) BENCHMARK SUMMARY")
    print("=" * 72)

    hb = holdout_res["models"]["baseline"]
    hc = holdout_res["models"]["candidate"]
    print(f"\n1. Held-out Real-World Feedback ({holdout_res['n']} unseen clusters)")
    for rule in ("windows", "android"):
        print(f"  [{rule}]")
        print(f"    FP @ 0.80 (alerts):     {hb[rule]['fp_at_080']}/{hb[rule]['benign_n']} -> {hc[rule]['fp_at_080']}/{hc[rule]['benign_n']}  |  {_fmt_delta(hb[rule]['fpr_at_080'], hc[rule]['fpr_at_080'], pct=True, lower_is_better=True)}")
        print(f"    FP @ 0.50 (LLM triage): {hb[rule]['fp_at_050']}/{hb[rule]['benign_n']} -> {hc[rule]['fp_at_050']}/{hc[rule]['benign_n']}  |  {_fmt_delta(hb[rule]['fpr_at_050'], hc[rule]['fpr_at_050'], pct=True, lower_is_better=True)}")
        print(f"    Mean benign max-risk:   {_fmt_delta(hb[rule]['mean_benign_risk'], hc[rule]['mean_benign_risk'], lower_is_better=True)}")

    b_metrics = ab_res["baseline_metrics"]
    c_metrics = ab_res["candidate_metrics"]
    b_ss = b_metrics["sproutshield_500"]
    c_ss = c_metrics["sproutshield_500"]
    print("\n2. SproutShield 500 Held-Out Benchmark (@ 0.80)")
    for rule in ("windows", "android"):
        print(f"  [{rule}]")
        print(f"    F1:        {_fmt_delta(b_ss[rule]['f1'], c_ss[rule]['f1'])}")
        print(f"    Recall:    {_fmt_delta(b_ss[rule]['recall'], c_ss[rule]['recall'], pct=True)}")
        print(f"    Precision: {_fmt_delta(b_ss[rule]['precision'], c_ss[rule]['precision'], pct=True)}")
        print(f"    FPR:       {_fmt_delta(b_ss[rule]['fpr'], c_ss[rule]['fpr'], pct=True, lower_is_better=True)}")
        print(f"    ROC-AUC:   {_fmt_delta(b_ss[rule]['roc_auc'], c_ss[rule]['roc_auc'])}")

    if "edge_cases" in b_metrics:
        b_ec = b_metrics["edge_cases"]
        c_ec = c_metrics["edge_cases"]
        print(f"\n3. Edge Cases Suite (@ 0.80): {b_ec['passed']}/{b_ec['total']} -> {c_ec['passed']}/{c_ec['total']}")

    mb = matched_res["models"]["baseline"]
    mc = matched_res["models"]["candidate"]
    print("\n4. Matched SMS-Ham Budget + 28 Multi-Turn Conversations")
    for rule in ("windows", "android"):
        b_conv = mb.get("conversation_metrics", {}).get(rule, {})
        c_conv = mc.get("conversation_metrics", {}).get(rule, {})
        print(
            f"  [{rule}] SMS thr: {mb['thresholds'][rule]:.4f} -> {mc['thresholds'][rule]:.4f}"
            f" | SS500 F1: {_fmt_delta(mb['test_metrics'][rule]['f1'], mc['test_metrics'][rule]['f1'])}"
        )
        if b_conv and c_conv:
            print(
                f"           Convos: benign FP {b_conv['false_alert_conversations']}/{b_conv['benign']} -> "
                f"{c_conv['false_alert_conversations']}/{c_conv['benign']} | "
                f"risky detected {b_conv['any_alert_at_or_after_onset']}/{b_conv['risky']} -> "
                f"{c_conv['any_alert_at_or_after_onset']}/{c_conv['risky']}"
            )
    print("=" * 72 + "\n", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-name", required=True, help="Unique name for checkpoints, exports, and results")
    p.add_argument("--feedback", nargs="+", required=True, help="One or more feedback JSONL files")
    p.add_argument("--baseline-onnx", default="../../models/keeper-v1.onnx")
    p.add_argument("--warm-start", default="checkpoints/v1_2_s4tri35_cal360.pt")
    p.add_argument("--base-dataset", default="data/processed/v1_2_distilled.npz")
    p.add_argument("--spm", default="weights/keeper.spm")
    p.add_argument("--device", default="directml")
    p.add_argument("--epochs", type=int, default=4)
    p.add_argument("--extra-repeat", type=int, default=4)
    p.add_argument("--lr", type=float, default=3e-5)
    p.add_argument("--anchor-reg", type=float, default=0.03)
    p.add_argument("--max-sms-alerts", type=int, default=360)
    p.add_argument("--holdout-frac", type=float, default=0.20)
    p.add_argument("--include-positives", action="store_true")
    p.add_argument("--include-dev", action="store_true")
    p.add_argument("--require-anonymized", action="store_true")
    p.add_argument("--skip-train", action="store_true", help="Reuse existing checkpoint/export and only benchmark")
    args = p.parse_args()

    py = sys.executable
    priv_dir = Path("data/private") / args.run_name
    train_npz = str(priv_dir / "feedback_train.npz")
    holdout_jsonl = str(priv_dir / "feedback_holdout.jsonl")
    prep_report = str(priv_dir / "feedback_prep_report.json")
    ckpt_dir = Path("checkpoints") / args.run_name
    cal_ckpt = str(ckpt_dir / "cal_best.pt")
    out_fp32 = f"exports/{args.run_name}_fp32.onnx"
    out_int8 = f"exports/{args.run_name}_int8.onnx"
    ab_out = f"results/{args.run_name}_ab.json"
    matched_out = f"results/{args.run_name}_matched.json"
    summary_out = f"results/{args.run_name}_summary.json"

    # 1. Prepare dataset
    prep_cmd = [
        py, "-u", "scripts/prepare_feedback_dataset.py",
        "--input", *args.feedback,
        "--spm", args.spm,
        "--base-dataset", args.base_dataset,
        "--out-train-npz", train_npz,
        "--out-holdout-jsonl", holdout_jsonl,
        "--out-report", prep_report,
        "--holdout-frac", str(args.holdout_frac),
    ]
    if args.include_positives:
        prep_cmd.append("--include-positives")
    if args.include_dev:
        prep_cmd.append("--include-dev")
    if args.require_anonymized:
        prep_cmd.append("--require-anonymized")
    _run_step(prep_cmd, "1/4 Prepare & split feedback dataset")

    if not args.skip_train:
        # 2. Surgical fine-tune
        train_cmd = [
            py, "-u", "scripts/train.py",
            "--arch", "4l-256",
            "--warm_start", args.warm_start,
            "--dataset", args.base_dataset,
            "--extra_npz", train_npz,
            "--extra_repeat", str(args.extra_repeat),
            "--out_dir", str(ckpt_dir),
            "--epochs", str(args.epochs),
            "--batch_size", "48",
            "--lr", str(args.lr),
            "--emb_lr_mult", "0.02",
            "--freeze_lower_layers", "2",
            "--anchor_reg", str(args.anchor_reg),
            "--dropout", "0.0",
            "--select_metric", "macro_val",
            "--device", args.device,
        ]
        _run_step(train_cmd, "2/4 Fine-tune Keeper from v1.2 checkpoint")

        # 3. Calibrate & export ONNX
        cal_cmd = [
            py, "-u", "scripts/calibrate_head.py",
            "--ckpt", str(ckpt_dir / "best.pt"),
            "--dataset", args.base_dataset,
            "--spm", args.spm,
            "--out_ckpt", cal_ckpt,
            "--out_fp32", out_fp32,
            "--out_int8", out_int8,
            "--max_sms_alerts", str(args.max_sms_alerts),
            "--no_per_cat_beta",
            "--fixed_alpha",
        ]
        _run_step(cal_cmd, "3/4 Calibrate head & export FP32/INT8 ONNX")

    # 4. Benchmarks (Old v1.2 vs New)
    _run_step(
        [
            py, "-u", "scripts/ab_benchmark.py",
            "--baseline", args.baseline_onnx,
            "--candidate", out_int8,
            "--offline",
            "--include_pipeline",
            "--out", ab_out,
        ],
        "4a/4 Offline A/B + Composite Pipeline benchmark",
    )

    _run_step(
        [
            py, "-u", "scripts/matched_benchmark.py",
            "--baseline", args.baseline_onnx,
            "--candidate", out_int8,
            "--dataset", args.base_dataset,
            "--match-baseline",
            "--conversations", "data/eval/conversations_eval.jsonl",
            "--out", matched_out,
        ],
        "4b/4 Matched SMS-ham budget + conversation benchmark",
    )

    holdout_res = eval_holdout_feedback(args.baseline_onnx, out_int8, args.spm, holdout_jsonl)
    ab_res = json.loads(Path(ab_out).read_text(encoding="utf-8"))
    matched_res = json.loads(Path(matched_out).read_text(encoding="utf-8"))
    prep_res = json.loads(Path(prep_report).read_text(encoding="utf-8"))

    summary = {
        "run_name": args.run_name,
        "baseline_onnx": args.baseline_onnx,
        "candidate_onnx": out_int8,
        "prep": prep_res,
        "holdout_feedback": holdout_res,
        "ab_benchmark": ab_res,
        "matched_benchmark": matched_res,
    }
    Path(summary_out).parent.mkdir(parents=True, exist_ok=True)
    Path(summary_out).write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print_summary(holdout_res, ab_res, matched_res)
    print(f"Saved full comparison report to: {summary_out}")
    print(f"Candidate INT8 ONNX:             {out_int8}")


if __name__ == "__main__":
    main()
