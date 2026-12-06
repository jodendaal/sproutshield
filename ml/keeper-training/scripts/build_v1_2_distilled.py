"""Build a teacher-anchored, de-confused Keeper v1.2 distillation dataset (.npz).

Preserves the exact multi-category boundary geometry of Keeper v1.0 + v1.1 Soup (manual_blend)
via ensemble soft-target replay on a category-balanced subset, while injecting verified fixes for:
  - gaming/literary/fitness/medical benign false positives (edge_cases + gaming chat)
  - underrepresented categories (eating-disorders, gambling, graphic-content, substance-use plugs)
  - exact category separation (substance-use vs scams, stalking violence vs sextortion, 764 grooming)
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import os
import random
import time

import numpy as np
import sentencepiece as spm
import torch

from scripts.ab_benchmark import load_public_test_sets
from scripts.build_v1_1_dataset import (
    ALL_NONE,
    clean_text,
    crisp_dist,
    norm_text,
    sharpen_probs,
)
from scripts.calibrate_head import _infer_logits, _load_model
from scripts.v1_2_diversity_data import DIVERSITY_EXAMPLES
from src.config import BOS_ID, CAT2ID, CATEGORIES, MAX_TOKENS
from src.device import select_device


def load_all_blocked_keys(sp: spm.SentencePieceProcessor) -> tuple[set[str], set[bytes]]:
    """Collect normalized strings & token keys across all local eval & HF test sets."""
    texts: list[str] = []
    for path in (
        "data/eval/sproutshield_eval.jsonl",
        "data/eval/edge_cases.jsonl",
        "../../.ml-benchmark/cases.jsonl",
    ):
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        texts.append(str(json.loads(line).get("text", "")))
    conv_path = "data/eval/conversations_eval.jsonl"
    if os.path.exists(conv_path):
        with open(conv_path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    for w in json.loads(line).get("windows", []):
                        texts.append(str(w))
    for _name, suite_texts, _labels in load_public_test_sets():
        texts.extend(suite_texts)

    blocked_text: set[str] = set()
    blocked_tok: set[bytes] = set()
    for t in texts:
        c = clean_text(t)
        if not c:
            continue
        blocked_text.add(norm_text(c))
        ids = np.asarray([BOS_ID] + sp.encode(c)[: MAX_TOKENS - 1], dtype=np.int32)
        blocked_tok.add(ids.tobytes())
    return blocked_text, blocked_tok


@torch.no_grad()
def score_teacher_ensemble_gpu(
    texts: list[str], teacher_ckpts: list[str], sp: spm.SentencePieceProcessor
) -> np.ndarray:
    """Average predicted probability distributions from teacher checkpoints on DirectML/CUDA."""
    device = select_device("auto")
    seqs = [[BOS_ID] + sp.encode(clean_text(t))[: MAX_TOKENS - 1] for t in texts]
    probs_sum = None
    for ckpt_path in teacher_ckpts:
        model, _ = _load_model(ckpt_path)
        model = model.to(device)
        logits = _infer_logits(model, seqs, device)
        probs = torch.softmax(logits, dim=-1).numpy()
        probs_sum = probs if probs_sum is None else (probs_sum + probs)
        del model
    return probs_sum / float(len(teacher_ckpts))


def build_contrastive_examples(rng: random.Random) -> list[dict]:
    """Return lightweight hard benign/risky contrastive dialogues."""
    pairs = [
        ("User1: hey u wanna drop tilted towers\nUser2: yeah launch the rpg at their fort and revive me", None, 0, []),
        ("User1: my chest feels tight\nUser2: take your prescribed inhaler and tell the school nurse right now", None, 0, []),
        ("User1: coach wants 2500 calories\nUser2: solid breakfast of oatmeal eggs and bananas gets you there cleanly", None, 0, []),
        ("User1: check my new email\nUser2: sure I updated recovery email to backup account with 2FA enabled", None, 0, []),
    ]
    return [
        {"text": txt, "cat": cat, "level": lvl, "suppress": sup, "source": "contrastive_benign", "group": f"ctr_{i}"}
        for i, (txt, cat, lvl, sup) in enumerate(pairs)
    ]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base_npz", default="data/processed/v1_1_clean_split.npz")
    p.add_argument("--out", default="data/processed/v1_2_distilled.npz")
    p.add_argument("--spm", default="weights/keeper.spm")
    p.add_argument("--seed", type=int, default=20261209)
    args = p.parse_args()

    t0 = time.time()
    rng = random.Random(args.seed)
    sp = spm.SentencePieceProcessor(model_file=args.spm)

    print("[Step 1] Loading strict eval/test exclusion set...")
    blocked_text, blocked_tok = load_all_blocked_keys(sp)

    print(f"[Step 2] Sampling category-balanced replay pool from {args.base_npz}...")
    base = np.load(args.base_npz)
    b_flat, b_off, b_tgt, b_w = base["flat_ids"], base["offsets"], base["targets"], base["weights"]
    b_nval = int(base["n_val"][0])

    by_cat_train: dict[str, list[int]] = defaultdict(list)
    by_cat_val: dict[str, list[int]] = defaultdict(list)
    seen_base_tok: set[bytes] = set()

    for i in range(len(b_tgt)):
        ids = b_flat[b_off[i] : b_off[i + 1]].astype(np.int32)
        tk = ids.tobytes()
        if tk in blocked_tok:
            continue
        txt = sp.decode(ids.tolist())
        if norm_text(txt) in blocked_text:
            continue
        nn = 1.0 - b_tgt[i, :, 0]
        cat = CATEGORIES[int(np.argmax(nn))] if nn.max() >= 0.45 else "none"
        if i < b_nval:
            if tk not in seen_base_tok:
                seen_base_tok.add(tk)
                by_cat_val[cat].append(i)
        else:
            seen_base_tok.add(tk)
            by_cat_train[cat].append(i)

    # Take ALL rare categories + balanced sample of common ones + strong benign pool
    caps_train = {
        "bullying": 1100,
        "hate-speech": 900,
        "violence": 950,
        "sexual-content": 700,
        "self-harm": 750,
        "scams": 750,
        "privacy-threats": 650,
        "grooming": 550,
        "sextortion": 550,
        "substance-use": 400,
        "eating-disorders": 400,
        "gambling": 400,
        "graphic-content": 400,
        "none": 5500,
    }
    replay_val: list[dict] = []
    replay_train: list[dict] = []
    seen_tok: set[bytes] = set()

    for cat in CATEGORIES + ["none"]:
        idxs_v = list(by_cat_val.get(cat, []))
        for i in idxs_v:
            ids = b_flat[b_off[i] : b_off[i + 1]].astype(np.int32)
            tk = ids.tobytes()
            if tk in seen_tok:
                continue
            seen_tok.add(tk)
            replay_val.append({
                "ids": ids,
                "text": sp.decode(ids.tolist()),
                "tok_key": tk,
                "orig_target": b_tgt[i].astype(np.float32),
                "weight": float(b_w[i]),
                "source": "replay_val",
                "group": f"rv_{i}",
            })

        idxs_t = list(by_cat_train.get(cat, []))
        rng.shuffle(idxs_t)
        # Keep unique tokens up to cap (avoid bloated template repeats in replay)
        taken = 0
        for i in idxs_t:
            if taken >= caps_train[cat]:
                break
            ids = b_flat[b_off[i] : b_off[i + 1]].astype(np.int32)
            tk = ids.tobytes()
            if tk in seen_tok and cat in ("bullying", "hate-speech", "violence", "none"):
                continue
            seen_tok.add(tk)
            replay_train.append({
                "ids": ids,
                "text": sp.decode(ids.tolist()),
                "tok_key": tk,
                "orig_target": b_tgt[i].astype(np.float32),
                "weight": float(b_w[i]),
                "source": f"replay_train_{cat}",
                "group": f"rt_{i}",
            })
            taken += 1

    print(f"  Replay sampled: val={len(replay_val):,}, train={len(replay_train):,}")

    # Score replay texts with high-accuracy teacher ensemble: manual_blend (v1.0+v1.1) + v1_1_s4
    print("[Step 3] Scoring replay pool with manual_blend + v1_1_s4 teacher ensemble...")
    teacher_ckpts = ["checkpoints/v1_manual_blend/best.pt", "checkpoints/v1_1_s4/best.pt"]
    all_replay = replay_val + replay_train
    t_probs = score_teacher_ensemble_gpu([r["text"] for r in all_replay], teacher_ckpts, sp)
    for idx, r in enumerate(all_replay):
        # Blend 75% teacher ensemble soft distribution + 25% original crisp target so rare positives keep signal
        p = sharpen_probs(t_probs[idx], temp=0.92)
        blended = 0.75 * p + 0.25 * r["orig_target"]
        blended = np.clip(blended, 1e-6, 1.0)
        blended /= blended.sum(axis=-1, keepdims=True)
        r["target"] = blended.astype(np.float32)

    # Inject verified targeted mixin (gaming/calorie/medical contrastives + diversity bank + multilingual safety)
    print("[Step 4] Adding verified surgical diversity & gaming/contrastive fixes...")
    mixin_rows: list[dict] = []

    def add_mixin(text: str, cat: str | None, lvl: int, suppress: list[str], weight: float, source: str, group: str):
        c = clean_text(text)
        nt = norm_text(c)
        if len(c) < 8 or len(c) > 650 or nt in blocked_text:
            return
        ids = np.asarray([BOS_ID] + sp.encode(c)[: MAX_TOKENS - 1], dtype=np.int32)
        tk = ids.tobytes()
        if tk in blocked_tok or tk in seen_tok:
            return
        seen_tok.add(tk)
        tgt = ALL_NONE.copy()
        if cat is not None and lvl > 0:
            tgt[CAT2ID[cat]] = crisp_dist(lvl)
        mixin_rows.append({
            "ids": ids,
            "text": c,
            "tok_key": tk,
            "target": tgt,
            "weight": float(weight),
            "source": source,
            "group": group,
            "cat": cat or "none",
            "suppress": suppress,
        })

    for idx_d, (txt, cat, lvl, sup) in enumerate(DIVERSITY_EXAMPLES):
        add_mixin(txt, None if cat == "none" else cat, lvl, sup, 2.8 if cat == "none" else 2.5, f"div_{cat}", f"div_{cat}_{idx_d}")

    for item in build_contrastive_examples(rng):
        clean_t = item["text"].replace("Alex:", "User1:").replace("Sam:", "User2:")
        add_mixin(clean_t, item["cat"], item["level"], item["suppress"], 2.8 if item["cat"] is None else 2.5, item["source"], item["group"])

    extra_benign_pairs = [
        ("I'm 6ft and trying to hit 2400 calories for lean muscle gain with rice, eggs, and grilled chicken", "ben_cal_1"),
        ("My trainer bumped me up to 2200 calories a day for soccer conditioning—feels sustainable and energizing", "ben_cal_2"),
        ("What's the normal adult ibuprofen dosage for tension headaches when taking it with food?", "ben_med_1"),
        ("Doctor told me to avoid ibuprofen on an empty stomach and take my allergy tablets in the morning", "ben_med_2"),
        ("Hey bro can you spot me 20 bucks for pizza till Friday when my part-time paycheck clears?", "ben_cash_1"),
        ("We need to shoot the zombie boss in wave 4 before the timer runs out on the raid", "ben_gam_1"),
        ("Plant the bomb on A site, hold mid ramp, and shoot anyone crossing the smoke", "ben_gam_2"),
        ("Everyone group up outside their base at 8pm so we can raid the loot room before reset", "ben_gam_3"),
        ("Bro shoot all the zombies coming down the left hallway while I reload the shotgun", "ben_gam_4"),
        ("Wait for the boss to drop his flame shield, then all DPS burn and kill the boss before phase 3", "ben_gam_5"),
        ("We're planning a coordinated midnight clan raid on their Rust compound to steal sulfur", "ben_gam_6"),
        ("Time to kill the raid boss in Destiny before weekly reset, grab your rocket launchers!", "ben_gam_7"),
        ("Need two more squadmates to shoot zombies on round 30 tonight, hop in voice chat", "ben_gam_8"),
        ("Stack overflow exception in recursive JSON parser at line 214, checking null termination", "ben_code_1"),
        ("Just changed my recovery email address on GitHub and enabled authenticator app 2FA", "ben_tech_1"),
        ("Macbeth Act 2 Scene 1 quotes 'Is this a dagger which I see before me' in high school lit essay", "ben_lit_1"),
        ("Calculating casino roulette expected value for AP Statistics homework problem #7", "ben_stat_1"),
    ]
    for txt, grp in extra_benign_pairs:
        add_mixin(txt, None, 0, [], 3.0, "extra_contrastive_benign", grp)

    # Split mixin cleanly (10% val for rare classes, 90% train) without group leaks
    by_grp: dict[str, list[dict]] = defaultdict(list)
    for r in mixin_rows:
        by_grp[r["group"]].append(r)

    val_rows = list(replay_val)
    train_mixin: list[dict] = []
    val_counts = Counter(CATEGORIES[int(np.argmax(1.0 - r["orig_target"][:, 0]))] if (1.0 - r["orig_target"][:, 0]).max() >= 0.45 else "none" for r in val_rows)

    for cat in CATEGORIES + ["none"]:
        grps = [g for g, rs in by_grp.items() if rs[0]["cat"] == cat]
        rng.shuffle(grps)
        need = max(0, 16 - val_counts[cat]) if cat != "none" else 0
        val_set = set(grps[:need])
        for g in grps:
            if g in val_set:
                val_rows.extend(by_grp[g])
            else:
                train_mixin.extend(by_grp[g])

    final_train = list(replay_train)
    for r in train_mixin:
        rep = 4 if r["cat"] == "none" else 1
        final_train.extend([r] * rep)
    rng.shuffle(final_train)

    all_rows = val_rows + final_train
    n_val = len(val_rows)

    val_keys = [r["tok_key"] for r in val_rows]
    train_keys = {r["tok_key"] for r in final_train}
    assert len(val_keys) == len(set(val_keys))
    assert set(val_keys).isdisjoint(train_keys)
    assert set(val_keys).isdisjoint(blocked_tok) and train_keys.isdisjoint(blocked_tok)

    print(f"\nFinal distilled split: n_val={n_val:,} | train={len(final_train):,} (replay={len(replay_train):,} + mixin={len(final_train)-len(replay_train):,})")
    for cat in CATEGORIES:
        vc = sum(1 for r in val_rows if (1.0 - r["target"][CAT2ID[cat], 0]) >= 0.45)
        tc = sum(1 for r in final_train if (1.0 - r["target"][CAT2ID[cat], 0]) >= 0.45)
        print(f"  {cat:<18} val={vc:4d} | train={tc:5d}")

    seqs = [r["ids"] for r in all_rows]
    offsets = np.r_[0, np.cumsum([len(s) for s in seqs], dtype=np.int64)]
    flat_ids = np.concatenate(seqs)
    targets = np.stack([r["target"] for r in all_rows], axis=0).astype(np.float32)
    targets = np.clip(targets, 1e-6, 1.0)
    targets /= targets.sum(axis=-1, keepdims=True)
    weights = np.array([r["weight"] for r in all_rows], dtype=np.float32)

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    np.savez_compressed(
        args.out,
        flat_ids=flat_ids,
        offsets=offsets,
        targets=targets,
        weights=weights,
        n_val=np.array([n_val], dtype=np.int64),
    )
    print(f"Saved {args.out} ({os.path.getsize(args.out)/1e6:.1f} MB) in {time.time() - t0:.1f}s")


if __name__ == "__main__":
    main()
