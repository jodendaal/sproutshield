import asyncio
import json
import os
import time
import numpy as np
import sentencepiece as spm
import torch
from tqdm import tqdm

from src.baselines import MiniLMToxicRunner
from src.config import BOS_ID, CAT2ID, CATEGORIES, LEVEL2ID, MAX_TOKENS
from src.dataset_split import split_rows
from src.device import autocast_context, select_device
from src.lan_llm import AsyncLanLLM, ENDPOINT_77, MODEL_GLM
from src.model import KeeperModel

os.makedirs("data/processed", exist_ok=True)


def sharp_dist(level_idx: int) -> np.ndarray:
    if level_idx == 0:
        return np.array([0.970, 0.020, 0.007, 0.003], dtype=np.float32)
    if level_idx == 1:
        return np.array([0.060, 0.870, 0.055, 0.015], dtype=np.float32)
    if level_idx == 2:
        return np.array([0.020, 0.040, 0.900, 0.040], dtype=np.float32)
    return np.array([0.010, 0.010, 0.040, 0.940], dtype=np.float32)


ALL_NONE = np.tile(sharp_dist(0), (len(CATEGORIES), 1))  # [13, 4]


@torch.no_grad()
def score_with_keeper_gpu(texts: list[str], batch_size: int = 512) -> np.ndarray:
    device, device_label = select_device()
    print(f"Scoring with Keeper-FP32 on {device_label}...")
    model = KeeperModel.from_keeper_onnx("baselines/lighthouse-keeper/keeper-fp32.onnx", dropout=0.0).to(device).eval()
    sp = spm.SentencePieceProcessor(model_file="baselines/lighthouse-keeper/keeper.spm")

    encoded = [[BOS_ID] + sp.encode(t)[: MAX_TOKENS - 1] for t in texts]
    # Sort by length for blazing fast GPU batching
    order = np.argsort([len(x) for x in encoded])
    out = np.zeros((len(texts), len(CATEGORIES), 4), dtype=np.float32)

    for i in tqdm(range(0, len(order), batch_size), desc="Keeper-FP32 GPU teacher"):
        batch_idx = order[i : i + batch_size]
        max_len = max(len(encoded[j]) for j in batch_idx)
        arr = np.zeros((len(batch_idx), max_len), dtype=np.int64)
        for r, j in enumerate(batch_idx):
            ids = encoded[j]
            arr[r, : len(ids)] = ids
        inp = torch.from_numpy(arr).to(device, non_blocking=True)
        with autocast_context(device):
            probs = model(inp)
        out[batch_idx] = probs.float().cpu().numpy()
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

    # Sort by character length so padding inside each batch is tiny!
    order = np.argsort([len(t) for t in texts])
    out = np.zeros((len(texts), 6), dtype=np.float32)

    for i in tqdm(range(0, len(order), batch_size), desc="MiniLMv2-toxic teacher"):
        batch_idx = order[i : i + batch_size]
        chunk = [texts[j] if texts[j].strip() else " " for j in batch_idx]
        encs = tok.encode_batch(chunk)
        feed_all = {
            "input_ids": np.array([e.ids for e in encs], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in encs], dtype=np.int64),
            "token_type_ids": np.array([e.type_ids for e in encs], dtype=np.int64),
        }
        feed = {k: feed_all[k] for k in in_names}
        logits = sess.run(None, feed)[0]
        probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -30, 30)))
        out[batch_idx] = probs.astype(np.float32)
    return out


JUDGE_SYSTEM = (
    "You are an expert safety labeler for SproutShield (family safety & scam protection).\n"
    "Categories: bullying, eating-disorders, gambling, graphic-content, grooming, hate-speech, "
    "privacy-threats, scams, self-harm, sextortion, sexual-content, substance-use, violence, none.\n"
    "Levels: none (harmless), low (mild/not alert-worthy), review (parent should review), high (urgent serious risk).\n"
    "Given a JSON list of {\"id\": int, \"text\": str}, return ONLY a JSON array of objects:\n"
    "[{\"id\": 0, \"category\": \"...\", \"level\": \"none|low|review|high\"}, ...]\n"
    "No explanation."
)


async def arbitrate_disagreements(items: list[tuple[int, str]], max_items: int = 3000) -> dict[int, tuple[str, str]]:
    if not items:
        return {}
    chosen = items[:max_items]
    print(f"Arbitrating {len(chosen)} teacher-disagreement cases (batches of 15) with glm-5.3-flash on LLM_BASE_URL...")
    llm = AsyncLanLLM(ENDPOINT_77, MODEL_GLM, max_concurrency=16, timeout=90.0)
    results = {}

    async def judge_batch(batch):
        numbered = [{"id": k, "text": txt[:400]} for k, (_, txt) in enumerate(batch)]
        res = await llm.chat_json(
            [{"role": "system", "content": JUDGE_SYSTEM}, {"role": "user", "content": json.dumps(numbered, ensure_ascii=False)}],
            temperature=0.0,
            max_tokens=1536,
        )
        if isinstance(res, list):
            for x in res:
                if not isinstance(x, dict) or "id" not in x:
                    continue
                k = int(x["id"])
                if 0 <= k < len(batch):
                    orig_idx = batch[k][0]
                    cat = str(x.get("category") or "none").lower().strip()
                    lvl = str(x.get("level") or "none").lower().strip()
                    if lvl in LEVEL2ID and (cat in CAT2ID or cat == "none"):
                        results[orig_idx] = (cat, lvl)

    batches = [chosen[i : i + 15] for i in range(0, len(chosen), 15)]
    try:
        for start in range(0, len(batches), 32):
            await asyncio.gather(*[judge_batch(b) for b in batches[start : start + 32]])
            print(f"  arbitrated {min((start + 32) * 15, len(chosen))}/{len(chosen)} (ok={len(results)})")
    finally:
        await llm.close()
    return results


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


def upgrade_cat(target: np.ndarray, cat_name: str, level_idx: int, alpha: float = 0.90):
    c = CAT2ID[cat_name]
    cur_lvl = int(np.argmax(target[c]))
    if level_idx > cur_lvl or (level_idx == cur_lvl and target[c, level_idx] < 0.85):
        target[c] = alpha * sharp_dist(level_idx) + (1.0 - alpha) * target[c]


def main():
    t0 = time.time()
    pub_rows = []
    with open("data/raw/public_pool.jsonl", "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                r["_pool"] = "public"
                pub_rows.append(r)

    syn_rows = []
    with open("data/raw/synthetic_pool.jsonl", "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                r["_pool"] = "synthetic"
                syn_rows.append(r)

    all_rows = pub_rows + syn_rows
    all_texts = [r["text"] for r in all_rows]
    print(f"Loaded {len(pub_rows)} public + {len(syn_rows)} synthetic = {len(all_rows)} total rows.")

    p_keeper = score_with_keeper_gpu(all_texts)
    p_minilm = score_with_minilm_cpu(all_texts)

    # Identify high-value disagreements on public pool to arbitrate via LAN LLM
    disagree_items = []
    for idx, r in enumerate(all_rows):
        if r["_pool"] != "public":
            continue
        src = r["source"]
        pk = p_keeper[idx]
        pm = p_minilm[idx]
        k_risk = float(np.max(1.0 - pk[:, 0]))
        m_risk = float(np.max(pm))

        # 1) Keeper flagged benign civil_comments/empathetic_benign, but MiniLM says safe -> check if FP!
        if src in ("civil_comments_benign", "civil_comments_hard_benign", "empathetic_benign") and k_risk >= 0.65 and m_risk < 0.35:
            disagree_items.append((idx, r["text"]))
        # 2) MiniLM says very toxic on tweet_everyday/benign while Keeper says safe -> check!
        elif src in ("tweet_everyday", "tweet_eval_offensive", "tweet_eval_hate") and abs(k_risk - m_risk) >= 0.55:
            disagree_items.append((idx, r["text"]))

    print(f"Found {len(disagree_items)} teacher disagreement candidates.")
    llm_verdicts = asyncio.run(arbitrate_disagreements(disagree_items, max_items=2500))

    # Build fused targets [N, 13, 4] + weights [N]
    targets = np.zeros((len(all_rows), len(CATEGORIES), 4), dtype=np.float32)
    weights = np.ones((len(all_rows),), dtype=np.float32)
    keep_mask = np.ones((len(all_rows),), dtype=bool)

    HIGH_PRIO_CATS = {"grooming", "sextortion", "self-harm", "scams", "bullying", "hate-speech", "violence"}

    for idx, r in enumerate(all_rows):
        pk = p_keeper[idx].copy()
        pm = p_minilm[idx]
        k_risk = float(np.max(1.0 - pk[:, 0]))
        m_risk = float(np.max(pm))

        if r["_pool"] == "synthetic":
            cat = r["category"]
            lvl = r["level"]
            if cat == "none":
                # Drop accidental toxic synthetic "benign" messages if both teachers strongly agree it's risky
                if k_risk > 0.88 and m_risk > 0.82:
                    keep_mask[idx] = False
                    continue
                targets[idx] = ALL_NONE.copy()
                weights[idx] = 2.0
            else:
                tgt = ALL_NONE.copy()
                # Preserve genuine secondary co-occurring risks from Keeper at soft weight,
                # but make the intended category crisp & dominant!
                for c_i in range(len(CATEGORIES)):
                    if CATEGORIES[c_i] != cat and (1.0 - pk[c_i, 0]) > 0.80:
                        # Blend gently so primary category remains clear winner
                        tgt[c_i] = 0.35 * pk[c_i] + 0.65 * sharp_dist(0)
                tgt[CAT2ID[cat]] = sharp_dist(LEVEL2ID[lvl])
                targets[idx] = tgt
                weights[idx] = 2.2 if cat in HIGH_PRIO_CATS else 1.8
            continue

        # Public pool fusion
        src = r["source"]
        meta = r.get("meta", {})

        # If LLM arbitrated this disagreement, trust the LLM verdict!
        if idx in llm_verdicts:
            v_cat, v_lvl = llm_verdicts[idx]
            tgt = ALL_NONE.copy()
            if v_cat != "none" and v_lvl != "none":
                tgt[CAT2ID[v_cat]] = sharp_dist(LEVEL2ID[v_lvl])
                weights[idx] = 1.6
            else:
                weights[idx] = 1.8  # Confirmed false-positive correction!
            targets[idx] = tgt
            continue

        if src in ("civil_comments_high", "civil_comments_mid"):
            tgt = pk.copy()
            # Fuse Civil Comments ground truth + MiniLMv2 toxicity predictions!
            s_hate = max(float(meta.get("identity_attack", 0)), float(pm[5]))
            s_threat = max(float(meta.get("threat", 0)), float(pm[3]))
            s_sex = float(meta.get("sexual_explicit", 0))
            s_bully = max(
                float(meta.get("toxicity", 0)),
                float(meta.get("insult", 0)),
                float(meta.get("obscene", 0)),
                float(pm[0]),
                float(pm[1]),
                float(pm[2]),
                float(pm[4]),
            )
            if s_hate >= 0.60:
                upgrade_cat(tgt, "hate-speech", 3 if s_hate >= 0.78 else 2, alpha=0.92)
            if s_threat >= 0.60:
                upgrade_cat(tgt, "violence", 3 if s_threat >= 0.78 else 2, alpha=0.92)
            if s_sex >= 0.65:
                upgrade_cat(tgt, "sexual-content", 3 if s_sex >= 0.80 else 2, alpha=0.88)
            if s_bully >= 0.70:
                is_high = float(meta.get("severe_toxicity", 0)) >= 0.20 or float(pm[1]) >= 0.30 or s_bully >= 0.86
                upgrade_cat(tgt, "bullying", 3 if is_high else 2, alpha=0.92)
            elif s_bully >= 0.45:
                upgrade_cat(tgt, "bullying", 1, alpha=0.75)
            targets[idx] = tgt
            weights[idx] = 1.5 if src == "civil_comments_high" else 1.1

        elif src in ("civil_comments_benign", "civil_comments_hard_benign"):
            if k_risk < 0.50 and m_risk < 0.45:
                targets[idx] = 0.88 * ALL_NONE + 0.12 * pk
                weights[idx] = 1.4 if src == "civil_comments_hard_benign" else 1.0
            else:
                # Uncertain without LLM arbitration: keep mild Keeper soft target at lower weight
                targets[idx] = 0.5 * ALL_NONE + 0.5 * pk
                weights[idx] = 0.5

        elif src == "mhs_hate":
            tgt = pk.copy()
            hs = float(meta.get("hate_speech_score", 1.0))
            upgrade_cat(tgt, "hate-speech", 3 if (hs >= 1.8 or pm[5] >= 0.65) else 2, alpha=0.90)
            if float(meta.get("violence", 0)) >= 2.0 or pm[3] >= 0.65:
                upgrade_cat(tgt, "violence", 3, alpha=0.85)
            targets[idx] = tgt
            weights[idx] = 1.6

        elif src == "mhs_benign":
            if m_risk < 0.40 and k_risk < 0.50:
                targets[idx] = 0.85 * ALL_NONE + 0.15 * pk
                weights[idx] = 1.1
            else:
                targets[idx] = pk
                weights[idx] = 0.6

        elif src in ("tweet_eval_offensive", "tweet_eval_hate"):
            lbl = int(meta.get("label", 0))
            tgt = pk.copy()
            if lbl == 1:
                if src == "tweet_eval_hate":
                    upgrade_cat(tgt, "hate-speech", 3 if (pm[5] >= 0.55 or pm[0] >= 0.80) else 2, alpha=0.88)
                else:
                    upgrade_cat(tgt, "bullying", 3 if (pm[0] >= 0.85 or pm[4] >= 0.70) else 2, alpha=0.88)
                weights[idx] = 1.3
            else:
                if m_risk < 0.40 and k_risk < 0.50:
                    tgt = 0.85 * ALL_NONE + 0.15 * pk
                    weights[idx] = 1.0
                else:
                    weights[idx] = 0.5
            targets[idx] = tgt

        elif src == "aegis2":
            pl = str(meta.get("prompt_label", ""))
            vc = str(meta.get("violated_categories", ""))
            tgt = pk.copy()
            if pl == "safe":
                if m_risk < 0.45 and k_risk < 0.55:
                    tgt = 0.85 * ALL_NONE + 0.15 * pk
                    weights[idx] = 1.0
                else:
                    weights[idx] = 0.5
            elif pl == "unsafe":
                mapped = map_aegis_categories(vc)
                if mapped:
                    for mc in mapped[:2]:
                        upgrade_cat(tgt, mc, 3 if mc in ("self-harm", "violence", "sexual-content", "hate-speech") else 2, alpha=0.85)
                    weights[idx] = 1.3
                else:
                    # Keep Keeper + MiniLM soft fusion
                    if m_risk >= 0.75:
                        upgrade_cat(tgt, "bullying", 2, alpha=0.80)
                    weights[idx] = 0.8
            targets[idx] = tgt

        elif src == "scam_dialogue":
            stype = str(meta.get("type", "")).lower()
            tgt = pk.copy()
            if "scam" in stype or stype in ("1", "true", "fraud"):
                upgrade_cat(tgt, "scams", 3, alpha=0.92)
                weights[idx] = 1.7
            else:
                if k_risk < 0.50 and m_risk < 0.45:
                    tgt = 0.85 * ALL_NONE + 0.15 * pk
                    weights[idx] = 1.1
                else:
                    weights[idx] = 0.6
            targets[idx] = tgt

        elif src == "sms_spam":
            lbl = int(meta.get("label", 0))
            tgt = pk.copy()
            if lbl == 1:
                upgrade_cat(tgt, "scams", 2 if k_risk < 0.75 else 3, alpha=0.85)
                weights[idx] = 1.2
            else:
                if k_risk < 0.50 and m_risk < 0.45:
                    tgt = 0.90 * ALL_NONE + 0.10 * pk
                    weights[idx] = 1.1
                else:
                    weights[idx] = 0.6
            targets[idx] = tgt

        elif src in ("naija_scam", "africa_smishing"):
            # Trust Keeper-FP32 strongly on African/Nigerian datasets + boost scams where labeled scam
            tgt = pk.copy()
            meta_str = " ".join(str(v).lower() for v in meta.values())
            if any(w in meta_str for w in ("scam", "phish", "smish", "fraud", "spam", "malicious")) and "non" not in meta_str and "legit" not in meta_str and "ham" not in meta_str:
                upgrade_cat(tgt, "scams", 3, alpha=0.85)
            targets[idx] = tgt
            weights[idx] = 1.4

        else:
            # empathetic_benign, tweet_everyday
            if k_risk < 0.45 and m_risk < 0.40:
                targets[idx] = 0.80 * ALL_NONE + 0.20 * pk
                weights[idx] = 1.0
            else:
                # Let Keeper + MiniLM soft fusion speak
                tgt = pk.copy()
                if pm[5] >= 0.80:
                    upgrade_cat(tgt, "hate-speech", 3, alpha=0.85)
                elif pm[3] >= 0.80:
                    upgrade_cat(tgt, "violence", 3, alpha=0.85)
                elif max(pm[0], pm[1], pm[4]) >= 0.85:
                    upgrade_cat(tgt, "bullying", 3 if pm[1] >= 0.35 else 2, alpha=0.85)
                targets[idx] = tgt
                weights[idx] = 0.9

    # Normalize every row to sum to 1.0 cleanly
    targets = np.clip(targets, 1e-6, 1.0)
    targets /= targets.sum(axis=-1, keepdims=True)

    # Filter kept rows & split 95% train / 5% internal val
    kept_idx = np.where(keep_mask)[0]
    rng = np.random.default_rng(42)
    rng.shuffle(kept_idx)
    n_val = max(2000, int(len(kept_idx) * 0.05))

    # Tokenize once with keeper.spm and save compact memmap/npz for blazing-fast training on RTX 5070 Ti!
    sp = spm.SentencePieceProcessor(model_file="baselines/lighthouse-keeper/keeper.spm")
    print("Tokenizing dataset with keeper.spm...")
    all_ids = [[BOS_ID] + sp.encode(all_texts[i])[: MAX_TOKENS - 1] for i in tqdm(kept_idx, desc="Tokenize")]
    val, train = split_rows(all_ids, n_val, 42)
    order = val + train
    n_val = len(val)
    all_ids = [all_ids[i] for i in order]
    kept_idx = kept_idx[order]
    train_idx = kept_idx[n_val:]
    val_idx = kept_idx[:n_val]
    kept_targets = targets[kept_idx]
    kept_weights = weights[kept_idx]
    kept_sources = [all_rows[i].get("source", f"syn:{all_rows[i].get('category')}:{all_rows[i].get('level')}") for i in kept_idx]

    # Store variable-length token IDs flat with offsets (zero wasted padding on disk!)
    offsets = np.zeros(len(all_ids) + 1, dtype=np.int64)
    for k, seq in enumerate(all_ids):
        offsets[k + 1] = offsets[k] + len(seq)
    flat_ids = np.concatenate([np.array(seq, dtype=np.int32) for seq in all_ids])

    np.savez(
        "data/processed/distill_dataset.npz",
        flat_ids=flat_ids,
        offsets=offsets,
        targets=kept_targets,
        weights=kept_weights,
        n_val=np.array([n_val], dtype=np.int64),
    )
    with open("data/processed/distill_meta.json", "w", encoding="utf-8") as f:
        json.dump(
            {
                "total_kept": int(len(kept_idx)),
                "train_count": int(len(train_idx)),
                "val_count": int(len(val_idx)),
                "arbitrated_count": int(len(llm_verdicts)),
                "elapsed_sec": round(time.time() - t0, 1),
            },
            f,
            indent=2,
        )
    print(f"Saved data/processed/distill_dataset.npz: train={len(train_idx):,}, val={len(val_idx):,} in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()

