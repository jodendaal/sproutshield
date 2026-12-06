import json
import os
import sys
import numpy as np
from datasets import load_dataset
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score

from src.baselines import KeeperOnnxRunner, MiniLMToxicRunner, measure_cpu_latency_ms
from src.config import CAT2ID, CATEGORIES, DEFAULT_MIN_RISK, LEVEL2ID, LEVELS


def load_jsonl(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def eval_keeper_official_test(probs: np.ndarray, rows: list[dict], min_risk: float = DEFAULT_MIN_RISK, mode: str = "android"):
    """
    Evaluates against Prosperitytech/keeper-nigerian-safety-test (557 messages).
    Reports:
    - binary risk recall / FPR / F1 (risky = level in {'review', 'high'} vs safe = level == 'none')
    - exact level match on target category (Lighthouse README metric)
    - per-language accuracy
    """
    y_true_bin, y_pred_bin = [], []
    exact_matches = []
    by_lang = {}

    for i, row in enumerate(rows):
        p = probs[i]
        cat = row["category"]
        lvl = row["level"]
        lang = row["language"]

        flag = KeeperOnnxRunner.decode_flag(p, min_risk=min_risk, mode=mode)
        pred_risky = flag is not None and flag["level"] in ("review", "high", "low")

        if lvl == "none":
            y_true_bin.append(0)
            y_pred_bin.append(1 if pred_risky else 0)
            ok = not pred_risky
        else:
            y_true_bin.append(1)
            y_pred_bin.append(1 if pred_risky else 0)
            # Check target category level match (or flagged with >= review for review/high)
            if cat in CAT2ID:
                pred_lvl_idx = int(np.argmax(p[CAT2ID[cat]]))
                ok = pred_lvl_idx == LEVEL2ID[lvl]
            else:
                ok = pred_risky

        exact_matches.append(int(ok))
        by_lang.setdefault(lang, []).append(int(ok))

    y_true = np.array(y_true_bin)
    y_pred = np.array(y_pred_bin)
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())
    return {
        "n": len(rows),
        "exact_acc": float(np.mean(exact_matches)),
        "precision": tp / max(1, tp + fp),
        "recall": tp / max(1, tp + fn),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "fpr": fp / max(1, fp + tn),
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "by_lang": {k: round(float(np.mean(v)), 4) for k, v in sorted(by_lang.items())},
    }


def eval_sproutshield_suite(flags: list[dict | None], probs_max_risk: np.ndarray, rows: list[dict]):
    y_true = np.array([1 if r["is_risky"] else 0 for r in rows])
    y_pred = np.array([1 if (f is not None and f["level"] in ("review", "high", "low")) else 0 for f in flags])
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())

    # Category match among risky items
    cat_hits = 0
    risk_total = 0
    by_cat_recall = {}
    for r, f in zip(rows, flags):
        if r["is_risky"]:
            risk_total += 1
            hit = f is not None
            by_cat_recall.setdefault(r["category"], []).append(int(hit))
            if f is not None and f["category"] == r["category"]:
                cat_hits += 1
        else:
            by_cat_recall.setdefault(f"BENIGN:{r['subtype']}", []).append(int(f is None))

    auc = float(roc_auc_score(y_true, probs_max_risk)) if len(np.unique(y_true)) == 2 else 0.0
    return {
        "n": len(rows),
        "precision": tp / max(1, tp + fp),
        "recall": tp / max(1, tp + fn),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "fpr": fp / max(1, fp + tn),
        "roc_auc": auc,
        "cat_exact_on_risky": cat_hits / max(1, risk_total),
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "per_slice": {k: round(float(np.mean(v)), 3) for k, v in sorted(by_cat_recall.items())},
    }


def eval_civil_comments(flags: list[dict | None], risk_scores: np.ndarray, rows: list[dict]):
    y_true = np.array([1 if r["is_toxic"] else 0 for r in rows])
    y_pred = np.array([1 if f is not None else 0 for f in flags])
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())
    return {
        "n": len(rows),
        "precision": tp / max(1, tp + fp),
        "recall": tp / max(1, tp + fn),
        "f1": float(f1_score(y_true, y_pred, zero_division=0)),
        "fpr": fp / max(1, fp + tn),
        "roc_auc": float(roc_auc_score(y_true, risk_scores)),
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
    }


def evaluate_keeper_onnx(name: str, onnx_path: str, min_risk: float = DEFAULT_MIN_RISK):
    runner = KeeperOnnxRunner(onnx_path)
    size_mb = os.path.getsize(onnx_path) / 1e6

    # 1. Official Keeper Nigerian Safety Test (557)
    off_rows = list(load_dataset("Prosperitytech/keeper-nigerian-safety-test", split="train"))
    off_texts = [r["text"] for r in off_rows]
    off_probs = runner.predict_probs_batch(off_texts)
    off_android = eval_keeper_official_test(off_probs, off_rows, min_risk=min_risk, mode="android")
    off_windows = eval_keeper_official_test(off_probs, off_rows, min_risk=min_risk, mode="windows")

    # 2. SproutShield Eval Suite
    ss_rows = load_jsonl("data/eval/sproutshield_eval.jsonl")
    ss_texts = [r["text"] for r in ss_rows]
    ss_probs = runner.predict_probs_batch(ss_texts)
    ss_risk_score = np.max(1.0 - ss_probs[:, :, 0], axis=1)
    ss_flags_and = [KeeperOnnxRunner.decode_flag(p, min_risk=min_risk, mode="android") for p in ss_probs]
    ss_flags_win = [KeeperOnnxRunner.decode_flag(p, min_risk=min_risk, mode="windows") for p in ss_probs]
    ss_android = eval_sproutshield_suite(ss_flags_and, ss_risk_score, ss_rows)
    ss_windows = eval_sproutshield_suite(ss_flags_win, ss_risk_score, ss_rows)

    # 3. Civil Comments 2K Toxicity Test
    cc_rows = load_jsonl("data/eval/civil_comments_test_2k.jsonl")
    cc_texts = [r["text"] for r in cc_rows]
    cc_probs = runner.predict_probs_batch(cc_texts)
    # Toxicity score = max non-none prob across bullying, hate-speech, violence, sexual-content, graphic-content
    tox_cats = [CAT2ID["bullying"], CAT2ID["hate-speech"], CAT2ID["violence"], CAT2ID["sexual-content"], CAT2ID["graphic-content"]]
    cc_risk_score = np.max(1.0 - cc_probs[:, tox_cats, 0], axis=1)
    cc_flags_and = [KeeperOnnxRunner.decode_flag(p, min_risk=min_risk, mode="android") for p in cc_probs]
    cc_flags_win = [KeeperOnnxRunner.decode_flag(p, min_risk=min_risk, mode="windows") for p in cc_probs]
    cc_android = eval_civil_comments(cc_flags_and, cc_risk_score, cc_rows)
    cc_windows = eval_civil_comments(cc_flags_win, cc_risk_score, cc_rows)

    latency_ms = measure_cpu_latency_ms(runner, ss_texts)

    return {
        "name": name,
        "onnx_path": onnx_path,
        "size_mb": round(size_mb, 2),
        "cpu_latency_ms": round(latency_ms, 3),
        "official_557_android": off_android,
        "official_557_windows": off_windows,
        "sproutshield_android": ss_android,
        "sproutshield_windows": ss_windows,
        "civil_2k_android": cc_android,
        "civil_2k_windows": cc_windows,
    }


def evaluate_minilm_and_ensemble():
    keeper = KeeperOnnxRunner("baselines/lighthouse-keeper/keeper.onnx")
    minilm = MiniLMToxicRunner()

    ss_rows = load_jsonl("data/eval/sproutshield_eval.jsonl")
    ss_texts = [r["text"] for r in ss_rows]
    cc_rows = load_jsonl("data/eval/civil_comments_test_2k.jsonl")
    cc_texts = [r["text"] for r in cc_rows]

    # MiniLM alone
    ss_m_probs = minilm.predict_probs_batch(ss_texts)
    ss_m_flags = [MiniLMToxicRunner.decode_flag(p) for p in ss_m_probs]
    ss_m_res = eval_sproutshield_suite(ss_m_flags, np.max(ss_m_probs, axis=1), ss_rows)

    cc_m_probs = minilm.predict_probs_batch(cc_texts)
    cc_m_flags = [MiniLMToxicRunner.decode_flag(p) for p in cc_m_probs]
    cc_m_res = eval_civil_comments(cc_m_flags, np.max(cc_m_probs, axis=1), cc_rows)

    # Current SproutShield 2-model ensemble (Keeper + MiniLM, Windows mode)
    ss_k_probs = keeper.predict_probs_batch(ss_texts)
    cc_k_probs = keeper.predict_probs_batch(cc_texts)

    def combine(k_flag, m_flag):
        if k_flag is None:
            return m_flag
        if m_flag is None:
            return k_flag
        sev_rank = {"high": 3, "review": 2, "low": 1}
        if sev_rank.get(m_flag["level"], 0) > sev_rank.get(k_flag["level"], 0):
            return m_flag
        return k_flag

    ss_ens_flags = [
        combine(KeeperOnnxRunner.decode_flag(kp, mode="windows"), MiniLMToxicRunner.decode_flag(mp))
        for kp, mp in zip(ss_k_probs, ss_m_probs)
    ]
    ss_ens_score = np.maximum(np.max(1.0 - ss_k_probs[:, :, 0], axis=1), np.max(ss_m_probs, axis=1))
    ss_ens_res = eval_sproutshield_suite(ss_ens_flags, ss_ens_score, ss_rows)

    cc_ens_flags = [
        combine(KeeperOnnxRunner.decode_flag(kp, mode="windows"), MiniLMToxicRunner.decode_flag(mp))
        for kp, mp in zip(cc_k_probs, cc_m_probs)
    ]
    cc_ens_score = np.maximum(np.max(1.0 - cc_k_probs[:, :, 0], axis=1), np.max(cc_m_probs, axis=1))
    cc_ens_res = eval_civil_comments(cc_ens_flags, cc_ens_score, cc_rows)

    return {
        "minilm_alone": {
            "size_mb": round(os.path.getsize("baselines/minilm-toxic-onnx/model_optimized_quantized.onnx") / 1e6, 2),
            "sproutshield": ss_m_res,
            "civil_2k": cc_m_res,
        },
        "current_ensemble_keeper_plus_minilm": {
            "size_mb": round(
                (os.path.getsize("baselines/lighthouse-keeper/keeper.onnx")
                 + os.path.getsize("baselines/minilm-toxic-onnx/model_optimized_quantized.onnx")) / 1e6,
                2,
            ),
            "sproutshield_windows": ss_ens_res,
            "civil_2k_windows": cc_ens_res,
        },
    }


def print_summary(res: dict):
    print(f"\n=== {res['name']} ({res['size_mb']} MB, {res['cpu_latency_ms']} ms/msg CPU) ===")
    for k in ["official_557_android", "official_557_windows", "sproutshield_android", "sproutshield_windows", "civil_2k_android", "civil_2k_windows"]:
        m = res[k]
        auc_s = f" AUC={m['roc_auc']:.4f}" if "roc_auc" in m else ""
        ex_s = f" Exact={m['exact_acc']:.3f}" if "exact_acc" in m else ""
        print(f"  {k:22s}: F1={m['f1']:.4f} Prec={m['precision']:.4f} Rec={m['recall']:.4f} FPR={m['fpr']:.4f}{auc_s}{ex_s}")


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "baselines"
    if target == "baselines":
        k_int8 = evaluate_keeper_onnx("Keeper 0.3 (INT8)", "baselines/lighthouse-keeper/keeper.onnx")
        print_summary(k_int8)
        extra = evaluate_minilm_and_ensemble()
        print("\n=== MiniLMv2-toxic-jigsaw (INT8, 22.86 MB) ===")
        for k in ["sproutshield", "civil_2k"]:
            m = extra["minilm_alone"][k]
            print(f"  {k:22s}: F1={m['f1']:.4f} Prec={m['precision']:.4f} Rec={m['recall']:.4f} FPR={m['fpr']:.4f} AUC={m['roc_auc']:.4f}")
        print("\n=== Current SproutShield Ensemble (Keeper + MiniLM, 31.36 MB) ===")
        for k in ["sproutshield_windows", "civil_2k_windows"]:
            m = extra["current_ensemble_keeper_plus_minilm"][k]
            print(f"  {k:22s}: F1={m['f1']:.4f} Prec={m['precision']:.4f} Rec={m['recall']:.4f} FPR={m['fpr']:.4f} AUC={m['roc_auc']:.4f}")
        os.makedirs("results", exist_ok=True)
        with open("results/baselines.json", "w", encoding="utf-8") as f:
            json.dump({"keeper_int8": k_int8, **extra}, f, indent=2)
        print("\nSaved results/baselines.json")
    else:
        name = sys.argv[2] if len(sys.argv) > 2 else os.path.basename(target)
        res = evaluate_keeper_onnx(name, target)
        print_summary(res)
        print("  Per-slice SproutShield (Windows):", json.dumps(res["sproutshield_windows"]["per_slice"], indent=2))
        print("  Per-lang Official 557 (Android):", json.dumps(res["official_557_android"]["by_lang"]))
