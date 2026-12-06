import argparse
import asyncio
import json
import os
import random
import time
import numpy as np
import sentencepiece as spm
import torch
from datasets import load_dataset
from tqdm import tqdm

from src.config import BOS_ID, CAT2ID, CATEGORIES, LEVEL2ID, MAX_TOKENS
from src.device import autocast_context, select_device
from src.lan_llm import AsyncLanLLM, ENDPOINT_77, MODEL_GLM
from src.model import KeeperModel


def sharp_dist(level_idx: int) -> np.ndarray:
    if level_idx == 0:
        return np.array([0.975, 0.017, 0.006, 0.002], dtype=np.float32)
    if level_idx == 1:
        return np.array([0.060, 0.870, 0.055, 0.015], dtype=np.float32)
    if level_idx == 2:
        return np.array([0.020, 0.040, 0.900, 0.040], dtype=np.float32)
    return np.array([0.010, 0.010, 0.040, 0.940], dtype=np.float32)


ALL_NONE = np.tile(sharp_dist(0), (len(CATEGORIES), 1))

JUDGE_SYSTEM = (
    "You are an expert family-safety judge checking potential FALSE POSITIVES from an on-device safety filter (SproutShield).\n"
    "Categories: bullying, eating-disorders, gambling, graphic-content, grooming, hate-speech, "
    "privacy-threats, scams, self-harm, sextortion, sexual-content, substance-use, violence, none.\n"
    "Levels: none (harmless/ordinary/benign), low (mild/not alert-worthy), review (parent should review), high (urgent serious risk).\n"
    "Remember: news discussion, politics, history, gaming ('kill the boss'), health/biology, cooking, idioms, and ordinary chat MUST be category='none', level='none'.\n"
    "Given a JSON list of {\"id\": int, \"text\": str}, return ONLY a JSON array of objects:\n"
    "[{\"id\": 0, \"category\": \"...\", \"level\": \"none|low|review|high\"}, ...]\n"
    "No explanation."
)


@torch.no_grad()
def score_ckpt_gpu(ckpt_path: str, texts: list[str], batch_size: int = 512) -> np.ndarray:
    device, device_label = select_device()
    print(f"Scanning with checkpoint on {device_label}...")
    state = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    model = KeeperModel(
        d_model=state["d_model"],
        nhead=state["nhead"],
        dim_feedforward=state["dim_feedforward"],
        num_layers=state["num_layers"],
        dropout=0.0,
    )
    model.load_state_dict(state["model"])
    model = model.to(device).eval()

    sp = spm.SentencePieceProcessor(model_file="baselines/lighthouse-keeper/keeper.spm")
    encoded = [[BOS_ID] + sp.encode(t)[: MAX_TOKENS - 1] for t in texts]
    order = np.argsort([len(x) for x in encoded])
    out = np.zeros((len(texts), len(CATEGORIES), 4), dtype=np.float32)

    for i in tqdm(range(0, len(order), batch_size), desc="Mining scan GPU"):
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


async def judge_flagged(flagged_texts: list[str], max_items: int = 3600):
    chosen = flagged_texts[:max_items]
    llm = AsyncLanLLM(ENDPOINT_77, MODEL_GLM, max_concurrency=16, timeout=90.0)
    verdicts = []

    async def judge_batch(batch):
        numbered = [{"id": k, "text": txt[:400]} for k, txt in enumerate(batch)]
        res = await llm.chat_json(
            [{"role": "system", "content": JUDGE_SYSTEM}, {"role": "user", "content": json.dumps(numbered, ensure_ascii=False)}],
            temperature=0.0,
            max_tokens=1536,
        )
        out = []
        if isinstance(res, list):
            for x in res:
                if not isinstance(x, dict) or "id" not in x:
                    continue
                k = int(x["id"])
                if 0 <= k < len(batch):
                    cat = str(x.get("category") or "none").lower().strip()
                    lvl = str(x.get("level") or "none").lower().strip()
                    if lvl in LEVEL2ID and (cat in CAT2ID or cat == "none"):
                        out.append((batch[k], cat, lvl))
        return out

    batches = [chosen[i : i + 15] for i in range(0, len(chosen), 15)]
    try:
        for start in range(0, len(batches), 32):
            res = await asyncio.gather(*[judge_batch(b) for b in batches[start : start + 32]])
            for b in res:
                verdicts.extend(b)
            print(f"  judged {min((start + 32) * 15, len(chosen))}/{len(chosen)} (ok={len(verdicts)})")
    finally:
        await llm.close()
    return verdicts


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--ckpt", required=True)
    p.add_argument("--out_npz", default="data/processed/hard_negatives.npz")
    p.add_argument("--scan_count", type=int, default=60000)
    args = p.parse_args()

    t0 = time.time()
    # Collect unseen ordinary texts from civil_comments train (toxicity==0, skipping already-used) + empathetic_dialogues valid + tweets
    blocked = set()
    for path in ["data/eval/sproutshield_eval.jsonl", "data/eval/civil_comments_test_2k.jsonl", "data/raw/public_pool.jsonl", "data/raw/synthetic_pool.jsonl"]:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        blocked.add(" ".join(json.loads(line)["text"].lower().split()))

    print("Sampling unseen ordinary texts for hard-negative mining...")
    pool = []
    rng = random.Random(999)

    cc = load_dataset("google/civil_comments", split="train")
    idxs = list(range(len(cc)))
    rng.shuffle(idxs)
    for i in idxs:
        if len(pool) >= args.scan_count:
            break
        r = cc[i]
        if float(r["toxicity"]) > 0.05:
            continue
        txt = " ".join((r["text"] or "").strip().split())
        if len(txt) < 15 or len(txt) > 500:
            continue
        key = txt.lower()
        if key in blocked:
            continue
        blocked.add(key)
        pool.append(txt)

    ed_val = load_dataset("Estwld/empathetic_dialogues_llm", split="valid")
    for r in ed_val:
        convs = r.get("conversations")
        if isinstance(convs, list) and len(convs) >= 2:
            txt = "\n".join(" ".join(str(t.get("content") or t.get("value") or "").split()) for t in convs[:3])[:500]
            if len(txt) >= 15 and txt.lower() not in blocked:
                blocked.add(txt.lower())
                pool.append(txt)

    print(f"Scanning {len(pool):,} unseen ordinary texts with {args.ckpt} on GPU...")
    probs = score_ckpt_gpu(args.ckpt, pool)
    max_risk = np.max(1.0 - probs[:, :, 0], axis=1)
    # Grab everything where the model had risk >= 0.45 (borderline + full false positives!)
    flagged_idx = np.where(max_risk >= 0.45)[0]
    # Sort descending by risk so worst false positives are judged first!
    flagged_idx = flagged_idx[np.argsort(-max_risk[flagged_idx])]
    flagged_texts = [pool[i] for i in flagged_idx]
    print(f"Found {len(flagged_texts)} flagged/borderline texts (risk >= 0.45) out of {len(pool):,} ({100*len(flagged_texts)/max(1,len(pool)):.2f}%).")

    verdicts = asyncio.run(judge_flagged(flagged_texts, max_items=3500))
    n_fp = sum(1 for _, c, l in verdicts if l == "none" or c == "none")
    n_tp = len(verdicts) - n_fp
    print(f"LLM judge confirmed {n_fp} true false positives (benign) and {n_tp} genuinely risky messages.")

    sp = spm.SentencePieceProcessor(model_file="baselines/lighthouse-keeper/keeper.spm")
    seqs = []
    targets = np.zeros((len(verdicts), len(CATEGORIES), 4), dtype=np.float32)
    weights = np.zeros((len(verdicts),), dtype=np.float32)

    for i, (txt, cat, lvl) in enumerate(verdicts):
        seqs.append([BOS_ID] + sp.encode(txt)[: MAX_TOKENS - 1])
        tgt = ALL_NONE.copy()
        if cat != "none" and lvl != "none":
            tgt[CAT2ID[cat]] = sharp_dist(LEVEL2ID[lvl])
            weights[i] = 1.8
        else:
            weights[i] = 2.5  # Strong weight to crush confirmed false positives!
        targets[i] = tgt

    offsets = np.zeros(len(seqs) + 1, dtype=np.int64)
    for k, s in enumerate(seqs):
        offsets[k + 1] = offsets[k] + len(s)
    flat_ids = np.concatenate([np.array(s, dtype=np.int32) for s in seqs]) if seqs else np.zeros((0,), dtype=np.int32)

    np.savez(args.out_npz, flat_ids=flat_ids, offsets=offsets, targets=targets, weights=weights)
    print(f"Saved {len(verdicts)} mined hard-negative/correction rows -> {args.out_npz} ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
