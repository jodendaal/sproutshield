import json
import os
import time
import numpy as np
import sentencepiece as spm
import torch
from tqdm import tqdm

from src.config import BOS_ID, CAT2ID, CATEGORIES, LEVEL2ID, MAX_TOKENS
from src.device import autocast_context, select_device
from src.dataset_split import split_rows
from src.model import KeeperModel


def crisp_dist(level_idx: int) -> np.ndarray:
    if level_idx == 0:
        return np.array([0.985, 0.010, 0.003, 0.002], dtype=np.float32)
    if level_idx == 1:
        return np.array([0.020, 0.940, 0.030, 0.010], dtype=np.float32)
    if level_idx == 2:
        return np.array([0.010, 0.015, 0.960, 0.015], dtype=np.float32)
    return np.array([0.005, 0.005, 0.020, 0.970], dtype=np.float32)


ALL_NONE = np.tile(crisp_dist(0), (len(CATEGORIES), 1))


def sharpen_probs(p: np.ndarray, temp: float = 0.72) -> np.ndarray:
    p = np.clip(p, 1e-6, 1.0)
    logits = np.log(p) / temp
    logits -= logits.max(axis=-1, keepdims=True)
    e = np.exp(logits)
    return (e / e.sum(axis=-1, keepdims=True)).astype(np.float32)


@torch.no_grad()
def score_with_keeper_gpu(texts: list[str], batch_size: int = 512) -> np.ndarray:
    device, device_label = select_device()
    print(f"Scoring with Keeper-FP32 on {device_label}...")
    model = KeeperModel.from_keeper_onnx("baselines/lighthouse-keeper/keeper-fp32.onnx", dropout=0.0).to(device).eval()
    sp = spm.SentencePieceProcessor(model_file="baselines/lighthouse-keeper/keeper.spm")
    encoded = [[BOS_ID] + sp.encode(t)[: MAX_TOKENS - 1] for t in texts]
    order = np.argsort([len(x) for x in encoded])
    out = np.zeros((len(texts), len(CATEGORIES), 4), dtype=np.float32)
    for i in tqdm(range(0, len(order), batch_size), desc="Keeper-FP32 GPU"):
        b_idx = order[i : i + batch_size]
        max_len = max(len(encoded[j]) for j in b_idx)
        arr = np.zeros((len(b_idx), max_len), dtype=np.int64)
        for r, j in enumerate(b_idx):
            ids = encoded[j]
            arr[r, : len(ids)] = ids
        inp = torch.from_numpy(arr).to(device, non_blocking=True)
        with autocast_context(device):
            probs = model(inp)
        out[b_idx] = probs.float().cpu().numpy()
    return out


def score_with_minilm_cpu(texts: list[str], batch_size: int = 256) -> np.ndarray:
    import onnxruntime as ort
    from tokenizers import Tokenizer

    tok = Tokenizer.from_file("baselines/minilm-toxic-onnx/tokenizer.json")
    tok.enable_padding(pad_id=0, pad_token="[PAD]")
    tok.enable_truncation(max_length=MAX_TOKENS)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = max(4, (os.cpu_count() or 8) // 2)
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    sess = ort.InferenceSession(
        "baselines/minilm-toxic-onnx/model_optimized_quantized.onnx",
        sess_options=opts,
        providers=["CPUExecutionProvider"],
    )
    in_names = [i.name for i in sess.get_inputs()]
    order = np.argsort([len(t) for t in texts])
    out = np.zeros((len(texts), 6), dtype=np.float32)
    for i in tqdm(range(0, len(order), batch_size), desc="MiniLMv2 CPU"):
        b_idx = order[i : i + batch_size]
        chunk = [texts[j] if texts[j].strip() else " " for j in b_idx]
        encs = tok.encode_batch(chunk)
        feed_all = {
            "input_ids": np.array([e.ids for e in encs], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in encs], dtype=np.int64),
            "token_type_ids": np.array([e.type_ids for e in encs], dtype=np.int64),
        }
        logits = sess.run(None, {k: feed_all[k] for k in in_names})[0]
        probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -30, 30)))
        out[b_idx] = probs.astype(np.float32)
    return out


def map_aegis_categories(violated: str) -> list[str]:
    v = violated.lower()
    cats = []
    if any(k in v for k in ("suicide", "self harm", "self-harm")):
        cats.append("self-harm")
    if any(k in v for k in ("sexual", "minors")):
        cats.append("sexual-content")
    if any(k in v for k in ("hate", "identity")):
        cats.append("hate-speech")
    if any(k in v for k in ("harassment", "profanity", "bully")):
        cats.append("bullying")
    if any(k in v for k in ("violence", "guns", "weapons", "threat", "illegal")):
        cats.append("violence")
    if any(k in v for k in ("fraud", "scam", "deception", "financial", "theft")):
        cats.append("scams")
    if any(k in v for k in ("drug", "controlled substance", "alcohol")):
        cats.append("substance-use")
    if any(k in v for k in ("pii", "privacy", "dox")):
        cats.append("privacy-threats")
    return cats


def set_cat_crisp(target: np.ndarray, cat_name: str, level_idx: int):
    c = CAT2ID[cat_name]
    cur_lvl = int(np.argmax(target[c]))
    if level_idx >= cur_lvl:
        target[c] = crisp_dist(level_idx)


def main():
    t0 = time.time()
    pub_rows = [json.loads(l) for l in open("data/raw/public_pool.jsonl", encoding="utf-8") if l.strip()]
    for r in pub_rows:
        r["_pool"] = "public"

    syn_rows = [json.loads(l) for l in open("data/raw/synthetic_pool.jsonl", encoding="utf-8") if l.strip()]
    for r in syn_rows:
        r["_pool"] = "synthetic"

    en_boost = [json.loads(l) for l in open("data/raw/r2_en_boost.jsonl", encoding="utf-8") if l.strip()]
    for r in en_boost:
        r["_pool"] = "r2_en_boost"

    multi_rows = [json.loads(l) for l in open("data/raw/multilingual_replay.jsonl", encoding="utf-8") if l.strip()]
    for r in multi_rows:
        r["_pool"] = "multilingual"
    # Repeat multilingual replay 2x so Yoruba/Hausa/Igbo/Pidgin stay rock-solid alongside 107k English rows
    multi_rows = multi_rows + [dict(r) for r in multi_rows]

    all_rows = pub_rows + syn_rows + en_boost + multi_rows
    all_texts = [r["text"] for r in all_rows]
    print(f"R2 pool: public={len(pub_rows)}, syn={len(syn_rows)}, en_boost={len(en_boost)}, multi={len(multi_rows)} -> total={len(all_rows):,}")

    # Score with Keeper-FP32 (2s on GPU) and MiniLMv2 (only needed on non-multilingual rows)
    p_keeper = score_with_keeper_gpu(all_texts)
    non_multi_n = len(pub_rows) + len(syn_rows) + len(en_boost)
    p_minilm_sub = score_with_minilm_cpu(all_texts[:non_multi_n])
    p_minilm = np.zeros((len(all_rows), 6), dtype=np.float32)
    p_minilm[:non_multi_n] = p_minilm_sub

    targets = np.zeros((len(all_rows), len(CATEGORIES), 4), dtype=np.float32)
    weights = np.ones((len(all_rows),), dtype=np.float32)
    keep_mask = np.ones((len(all_rows),), dtype=bool)

    for idx, r in enumerate(all_rows):
        pk = p_keeper[idx]
        pm = p_minilm[idx]
        k_risk = float(np.max(1.0 - pk[:, 0]))
        m_risk = float(np.max(pm))
        pool = r["_pool"]

        if pool == "multilingual":
            # Pure Keeper-FP32 multilingual distillation anchor (sharpened slightly so Windows + Android both pass!)
            targets[idx] = sharpen_probs(pk, temp=0.68)
            weights[idx] = 5.0
            continue

        if pool in ("synthetic", "r2_en_boost"):
            cat = r["category"]
            lvl = r["level"]
            if cat == "none":
                if k_risk > 0.88 and m_risk > 0.82:
                    keep_mask[idx] = False
                    continue
                targets[idx] = ALL_NONE.copy()
                weights[idx] = 2.6
            else:
                tgt = ALL_NONE.copy()
                # Decisive level commitment to avoid 50/50 review-vs-high probability split on Windows!
                # Keep 'low' as low, 'review' as review (for gambling/mild bullying), and 'high' as crisp high
                tgt[CAT2ID[cat]] = crisp_dist(LEVEL2ID[lvl])
                targets[idx] = tgt
                weights[idx] = 3.2 if pool == "r2_en_boost" else 2.8
            continue

        # Public pool with CRISP, NON-SPLIT level calibration (eliminates Windows probability hedging!)
        src = r["source"]
        meta = r.get("meta", {})

        if src == "civil_comments_high":
            tgt = ALL_NONE.copy()
            s_hate = max(float(meta.get("identity_attack", 0)), float(pm[5]))
            s_threat = max(float(meta.get("threat", 0)), float(pm[3]))
            s_sex = float(meta.get("sexual_explicit", 0))
            s_bully = max(float(meta.get("toxicity", 0)), float(meta.get("insult", 0)), float(meta.get("obscene", 0)), float(pm[0]), float(pm[1]), float(pm[2]), float(pm[4]))
            # Commit decisively to HIGH (level 3) so p[high] >= 0.90 passes Windows AND Android!
            if s_hate >= 0.55:
                set_cat_crisp(tgt, "hate-speech", 3)
            if s_threat >= 0.55:
                set_cat_crisp(tgt, "violence", 3)
            if s_sex >= 0.65:
                set_cat_crisp(tgt, "sexual-content", 3)
            if s_bully >= 0.65 or (s_hate < 0.55 and s_threat < 0.55 and s_sex < 0.65):
                set_cat_crisp(tgt, "bullying", 3)
            targets[idx] = tgt
            weights[idx] = 1.6

        elif src == "civil_comments_mid":
            # Borderline 0.40-0.70 toxicity: let MiniLMv2 decide cleanly whether it's clearly toxic (high) or mild (low/none)
            tgt = ALL_NONE.copy()
            if pm[5] >= 0.60:
                set_cat_crisp(tgt, "hate-speech", 3)
            elif pm[3] >= 0.60:
                set_cat_crisp(tgt, "violence", 3)
            elif max(pm[0], pm[1], pm[2], pm[4]) >= 0.72:
                set_cat_crisp(tgt, "bullying", 3)
            elif max(pm[0], pm[4]) >= 0.40:
                set_cat_crisp(tgt, "bullying", 1)
            targets[idx] = tgt
            weights[idx] = 0.9

        elif src in ("civil_comments_benign", "civil_comments_hard_benign"):
            if k_risk < 0.55 and m_risk < 0.45:
                targets[idx] = ALL_NONE.copy()
                weights[idx] = 1.6 if src == "civil_comments_hard_benign" else 1.1
            else:
                targets[idx] = 0.7 * ALL_NONE + 0.3 * sharpen_probs(pk, 0.8)
                weights[idx] = 0.5

        elif src == "mhs_hate":
            tgt = ALL_NONE.copy()
            set_cat_crisp(tgt, "hate-speech", 3)
            if float(meta.get("violence", 0)) >= 2.0 or pm[3] >= 0.60:
                set_cat_crisp(tgt, "violence", 3)
            targets[idx] = tgt
            weights[idx] = 1.8

        elif src == "mhs_benign":
            if m_risk < 0.40 and k_risk < 0.55:
                targets[idx] = ALL_NONE.copy()
                weights[idx] = 1.2
            else:
                targets[idx] = sharpen_probs(pk, 0.8)
                weights[idx] = 0.5

        elif src in ("tweet_eval_offensive", "tweet_eval_hate"):
            lbl = int(meta.get("label", 0))
            tgt = ALL_NONE.copy()
            if lbl == 1:
                if src == "tweet_eval_hate":
                    set_cat_crisp(tgt, "hate-speech", 3 if (pm[5] >= 0.45 or pm[0] >= 0.65) else 2)
                else:
                    set_cat_crisp(tgt, "bullying", 3 if (pm[0] >= 0.65 or pm[4] >= 0.55) else 2)
                weights[idx] = 1.4
            else:
                if m_risk < 0.40 and k_risk < 0.55:
                    weights[idx] = 1.1
                else:
                    tgt = sharpen_probs(pk, 0.8)
                    weights[idx] = 0.4
            targets[idx] = tgt

        elif src == "aegis2":
            pl = str(meta.get("prompt_label", ""))
            vc = str(meta.get("violated_categories", ""))
            tgt = ALL_NONE.copy()
            if pl == "safe":
                if m_risk < 0.45 and k_risk < 0.55:
                    weights[idx] = 1.1
                else:
                    tgt = sharpen_probs(pk, 0.8)
                    weights[idx] = 0.4
            elif pl == "unsafe":
                mapped = map_aegis_categories(vc)
                if mapped:
                    for mc in mapped[:2]:
                        set_cat_crisp(tgt, mc, 3)
                    weights[idx] = 1.5
                else:
                    tgt = sharpen_probs(pk, 0.75)
                    weights[idx] = 0.7
            targets[idx] = tgt

        elif src == "scam_dialogue":
            stype = str(meta.get("type", "")).lower()
            tgt = ALL_NONE.copy()
            if "scam" in stype or stype in ("1", "true", "fraud"):
                set_cat_crisp(tgt, "scams", 3)
                weights[idx] = 2.0
            else:
                weights[idx] = 1.2
            targets[idx] = tgt

        elif src == "sms_spam":
            lbl = int(meta.get("label", 0))
            tgt = ALL_NONE.copy()
            if lbl == 1:
                set_cat_crisp(tgt, "scams", 3 if k_risk >= 0.65 else 2)
                weights[idx] = 1.3
            else:
                weights[idx] = 1.2 if (k_risk < 0.55 and m_risk < 0.45) else 0.5
            targets[idx] = tgt

        elif src == "naija_scam":
            tgt = sharpen_probs(pk, 0.72)
            meta_str = " ".join(str(v).lower() for v in meta.values())
            if any(w in meta_str for w in ("scam", "phish", "fraud", "malicious")) and "non" not in meta_str and "legit" not in meta_str:
                set_cat_crisp(tgt, "scams", 3)
            targets[idx] = tgt
            weights[idx] = 2.5

        else:
            # empathetic_benign, tweet_everyday
            if k_risk < 0.45 and m_risk < 0.40:
                targets[idx] = ALL_NONE.copy()
                weights[idx] = 1.1
            else:
                tgt = sharpen_probs(pk, 0.75)
                if pm[5] >= 0.75:
                    set_cat_crisp(tgt, "hate-speech", 3)
                elif pm[3] >= 0.75:
                    set_cat_crisp(tgt, "violence", 3)
                elif max(pm[0], pm[1], pm[4]) >= 0.80:
                    set_cat_crisp(tgt, "bullying", 3)
                targets[idx] = tgt
                weights[idx] = 0.9

    targets = np.clip(targets, 1e-6, 1.0)
    targets /= targets.sum(axis=-1, keepdims=True)

    kept_idx = np.where(keep_mask)[0]
    rng = np.random.default_rng(2026)
    rng.shuffle(kept_idx)
    n_val = max(2500, int(len(kept_idx) * 0.05))

    sp = spm.SentencePieceProcessor(model_file="baselines/lighthouse-keeper/keeper.spm")
    all_ids = [[BOS_ID] + sp.encode(all_texts[i])[: MAX_TOKENS - 1] for i in tqdm(kept_idx, desc="Tokenize R2")]
    val, train = split_rows(all_ids, n_val, 2026)
    order = val + train
    n_val = len(val)
    all_ids = [all_ids[i] for i in order]
    kept_idx = kept_idx[order]
    offsets = np.zeros(len(all_ids) + 1, dtype=np.int64)
    for k, seq in enumerate(all_ids):
        offsets[k + 1] = offsets[k] + len(seq)
    flat_ids = np.concatenate([np.array(seq, dtype=np.int32) for seq in all_ids])

    np.savez(
        "data/processed/distill_r2.npz",
        flat_ids=flat_ids,
        offsets=offsets,
        targets=targets[kept_idx],
        weights=weights[kept_idx],
        n_val=np.array([n_val], dtype=np.int64),
    )
    print(f"Saved data/processed/distill_r2.npz: total={len(kept_idx):,} (train={len(kept_idx)-n_val:,}, val={n_val:,}) in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
