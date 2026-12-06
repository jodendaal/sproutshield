import argparse
import copy
import json
import math
import os
import time
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import Dataset, DataLoader, Sampler

from src.config import CATEGORIES, PAD_ID
from src.dataset_split import flat_keys
from src.device import autocast_context, pin_memory_for, select_device
from src.model import KeeperModel


class FlatTokenDataset(Dataset):
    def __init__(self, flat_ids, offsets, targets, weights, indices):
        self.flat_ids = flat_ids
        self.offsets = offsets
        self.targets = targets
        self.weights = weights
        self.indices = indices

    def __len__(self):
        return len(self.indices)

    def __getitem__(self, i):
        idx = int(self.indices[i])
        s = int(self.offsets[idx])
        e = int(self.offsets[idx + 1])
        return self.flat_ids[s:e], self.targets[idx], self.weights[idx]


class BucketBatchSampler(Sampler):
    """Yield batches of similarly sized sequences in randomized order to minimize padding waste."""

    def __init__(self, lengths: np.ndarray, batch_size: int, seed: int = 42, mega_mult: int = 8):
        self.lengths = np.asarray(lengths, dtype=np.int64)
        self.batch_size = batch_size
        self.seed = seed
        self.mega_mult = mega_mult
        self.epoch = 0

    def __len__(self) -> int:
        return (len(self.lengths) + self.batch_size - 1) // self.batch_size

    def __iter__(self):
        rng = np.random.default_rng(self.seed + self.epoch)
        self.epoch += 1
        perm = rng.permutation(len(self.lengths))
        mega = self.batch_size * self.mega_mult
        batches: list[list[int]] = []
        for start in range(0, len(perm), mega):
            chunk = perm[start : start + mega]
            noisy_len = self.lengths[chunk] + rng.integers(0, 32, size=len(chunk))
            chunk = chunk[np.argsort(noisy_len)]
            for b0 in range(0, len(chunk), self.batch_size):
                batches.append(chunk[b0 : b0 + self.batch_size].tolist())
        rng.shuffle(batches)
        for b in batches:
            yield b


class DirectMLAdamW(torch.optim.Optimizer):
    """AdamW implemented with mul_/add_/sqrt/addcdiv_ (avoids DirectML aten::lerp CPU fallback)."""

    def __init__(self, params, lr: float = 1e-3, betas=(0.9, 0.999), eps: float = 1e-8, weight_decay: float = 0.01):
        super().__init__(params, dict(lr=lr, betas=betas, eps=eps, weight_decay=weight_decay))

    @torch.no_grad()
    def step(self, closure=None):
        loss = None
        if closure is not None:
            with torch.enable_grad():
                loss = closure()
        for group in self.param_groups:
            lr = group["lr"]
            beta1, beta2 = group["betas"]
            eps = group["eps"]
            wd = group["weight_decay"]
            for p in group["params"]:
                if p.grad is None:
                    continue
                g = p.grad
                st = self.state[p]
                if not st:
                    st["step"] = 0
                    st["exp_avg"] = torch.zeros_like(p)
                    st["exp_avg_sq"] = torch.zeros_like(p)
                st["step"] += 1
                exp_avg, exp_avg_sq = st["exp_avg"], st["exp_avg_sq"]
                if wd != 0.0:
                    p.mul_(1.0 - lr * wd)
                exp_avg.mul_(beta1).add_(g, alpha=1.0 - beta1)
                exp_avg_sq.mul_(beta2).addcmul_(g, g, value=1.0 - beta2)
                bias1 = 1.0 - beta1 ** st["step"]
                bias2 = 1.0 - beta2 ** st["step"]
                step_size = lr * math.sqrt(bias2) / bias1
                denom = exp_avg_sq.sqrt().add_(eps)
                p.addcdiv_(exp_avg, denom, value=-step_size)
        return loss


def collate_batch(batch):
    max_len = max(len(x[0]) for x in batch)
    B = len(batch)
    input_ids = np.full((B, max_len), PAD_ID, dtype=np.int64)
    targets = np.zeros((B, len(CATEGORIES), 4), dtype=np.float32)
    weights = np.zeros((B,), dtype=np.float32)
    for i, (seq, tgt, w) in enumerate(batch):
        input_ids[i, : len(seq)] = seq
        targets[i] = tgt
        weights[i] = w
    return (
        torch.from_numpy(input_ids),
        torch.from_numpy(targets),
        torch.from_numpy(weights),
    )


def compute_loss(
    logits: torch.Tensor,
    targets: torch.Tensor,
    weights: torch.Tensor,
    pos_cat_boost: float = 3.0,
    entropy_reg: float = 0.0,
    cat_balance: torch.Tensor | None = None,
) -> torch.Tensor:
    """
    Soft cross-entropy over [B, 13, 4] with active-category boost so the 12 'none' categories
    do not drown out the 1-2 active risk categories, plus optional conditional-entropy penalty
    over non-none levels so risky predictions commit decisively for both Windows & Android.
    """
    log_probs = F.log_softmax(logits, dim=-1)  # [B, 13, 4]
    ce_per_cat = -(targets * log_probs).sum(dim=-1)  # [B, 13]

    is_active = (1.0 - targets[:, :, 0]) >= 0.35  # [B, 13]
    active_w = torch.full_like(ce_per_cat, pos_cat_boost)
    if cat_balance is not None:
        active_w = active_w * cat_balance.to(logits.device, dtype=ce_per_cat.dtype)
    cat_w = torch.where(is_active, active_w, torch.ones_like(ce_per_cat))
    per_sample = (ce_per_cat * cat_w).sum(dim=-1) / cat_w.sum(dim=-1)  # [B]
    loss = (per_sample * weights).sum() / weights.sum().clamp(min=1e-6)

    if entropy_reg > 0.0:
        # On strongly risky categories (target 1 - p_none >= 0.80), penalize hedging between low/review/high
        risky_mask = ((1.0 - targets[:, :, 0]) >= 0.80).to(logits.dtype)  # [B, 13]
        sub_logits = logits[:, :, 1:]  # [B, 13, 3]
        sub_logp = F.log_softmax(sub_logits, dim=-1)
        sub_p = sub_logp.exp()
        ent = -(sub_p * sub_logp).sum(dim=-1)  # [B, 13]
        ent_loss = (ent * risky_mask).sum() / risky_mask.sum().clamp(min=1.0)
        loss = loss + entropy_reg * ent_loss
    return loss


class ModelEMA:
    def __init__(self, model: nn.Module, decay: float = 0.997):
        self.ema = copy.deepcopy(model).eval()
        self.decay = decay
        for p in self.ema.parameters():
            p.requires_grad_(False)

    @torch.no_grad()
    def update(self, model: nn.Module):
        d = self.decay
        for ema_p, p in zip(self.ema.parameters(), model.parameters()):
            ema_p.mul_(d).add_(p.data, alpha=1.0 - d)


def _default_warm_start() -> str:
    for candidate in (
        "weights/sproutshield_keeper_v1_fp32.pt",
        "weights/sproutshield_keeper_v1_1_fp32.pt",
        "baselines/lighthouse-keeper/keeper-fp32.onnx",
    ):
        if os.path.exists(candidate):
            return candidate
    raise FileNotFoundError("Could not find base checkpoint (.pt) or lighthouse-keeper/keeper-fp32.onnx")


def _load_ckpt_model(ckpt_path: str, dropout: float, target_pool_type: str | None = None) -> KeeperModel:
    state = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    src_pool = state.get("pool_type", "mean")
    model = KeeperModel(
        vocab_size=state.get("vocab_size", 20000),
        max_tokens=state.get("max_tokens", 256),
        d_model=state.get("d_model", 256),
        nhead=state.get("nhead", 4),
        dim_feedforward=state.get("dim_feedforward", 1024),
        num_layers=state.get("num_layers", 4),
        dropout=dropout,
        pool_type=src_pool,
    )
    model.load_state_dict(state["model"])
    if target_pool_type and target_pool_type != src_pool:
        upgraded = model.expand_depth_llama_pro(model.num_layers, pool_type=target_pool_type)
        return upgraded
    return model


def build_model(
    arch: str,
    dropout: float,
    resume_ckpt: str | None,
    pool_type: str = "mean",
    warm_start: str | None = None,
) -> tuple[KeeperModel, bool]:
    if resume_ckpt:
        return _load_ckpt_model(resume_ckpt, dropout, target_pool_type=pool_type), True

    warm_started = True
    ws_path = warm_start or _default_warm_start()
    if ws_path.endswith(".onnx"):
        base = KeeperModel.from_keeper_onnx(ws_path, dropout=dropout, pool_type=pool_type)
    else:
        base = _load_ckpt_model(ws_path, dropout=dropout, target_pool_type=pool_type)

    if arch == "4l-256":
        model = base if base.num_layers == 4 else base.expand_depth_llama_pro(4, pool_type=pool_type)
    elif arch == "6l-256":
        model = base if base.num_layers == 6 else base.expand_depth_llama_pro(6, pool_type=pool_type)
    elif arch == "8l-256":
        model = base if base.num_layers == 8 else base.expand_depth_llama_pro(8, pool_type=pool_type)
    elif arch == "6l-384":
        model = KeeperModel(d_model=384, nhead=6, dim_feedforward=1536, num_layers=6, dropout=dropout, pool_type=pool_type)
        warm_started = False
    else:
        raise ValueError(f"Unknown arch: {arch}")

    return model, warm_started


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--arch", type=str, default="6l-256", choices=["4l-256", "6l-256", "8l-256", "6l-384"])
    parser.add_argument("--pool_type", type=str, default="mean", choices=["mean", "attn"])
    parser.add_argument("--warm_start", type=str, default=None, help="Optional .pt or .onnx warm-start path")
    parser.add_argument("--dataset", type=str, default="data/processed/distill_dataset.npz")
    parser.add_argument("--extra_npz", type=str, default=None, help="Optional Round-2 mined hard-negatives npz to mix into train")
    parser.add_argument("--extra_repeat", type=int, default=3)
    parser.add_argument("--resume_ckpt", type=str, default=None)
    parser.add_argument("--out_dir", type=str, default="checkpoints/6l-256")
    parser.add_argument("--epochs", type=int, default=6)
    parser.add_argument("--batch_size", type=int, default=256)
    parser.add_argument("--lr", type=float, default=3e-4)
    parser.add_argument("--emb_lr_mult", type=float, default=0.25)
    parser.add_argument("--weight_decay", type=float, default=0.01)
    parser.add_argument("--dropout", type=float, default=0.1)
    parser.add_argument("--pos_cat_boost", type=float, default=3.5)
    parser.add_argument("--entropy_reg", type=float, default=0.0)
    parser.add_argument("--anchor_reg", type=float, default=0.0, help="L2 tether to warm-started weights to preserve rare subword priors")
    parser.add_argument("--freeze_lower_layers", type=int, default=0, help="Freeze tok, pos, norm, and first K encoder layers")
    parser.add_argument("--no_bucket", action="store_true", help="Use standard i.i.d. batch shuffling instead of length bucketing")
    parser.add_argument("--cat_weights_auto", action="store_true", help="Balance per-category boost on train split by inverse-sqrt pos count")
    parser.add_argument("--select_metric", type=str, default="macro_val", choices=["val_loss", "macro_val"])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", type=str, default="auto", help="auto|cuda|rocm|directml|mps|cpu")
    args = parser.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    device, device_label = select_device(args.device)

    print(f"Loading dataset {args.dataset}...")
    data = np.load(args.dataset)
    flat_ids = data["flat_ids"]
    offsets = data["offsets"]
    targets = data["targets"]
    weights = data["weights"]
    n_val = int(data["n_val"][0])
    total = len(targets)

    val_indices = np.arange(0, n_val, dtype=np.int64)
    train_indices = np.arange(n_val, total, dtype=np.int64)

    if args.extra_npz:
        print(f"Mixing extra dataset {args.extra_npz} (repeat={args.extra_repeat})...")
        ex = np.load(args.extra_npz)
        ex_flat = ex["flat_ids"]
        ex_off = ex["offsets"] + len(flat_ids)
        ex_tgt = ex["targets"]
        ex_w = ex["weights"]
        base_n = total
        flat_ids = np.concatenate([flat_ids, ex_flat])
        offsets = np.concatenate([offsets, ex_off[1:]])
        targets = np.concatenate([targets, ex_tgt], axis=0)
        weights = np.concatenate([weights, ex_w], axis=0)
        ex_idx = np.arange(base_n, base_n + len(ex_tgt), dtype=np.int64)
        train_indices = np.concatenate([train_indices, np.tile(ex_idx, args.extra_repeat)])
        print(f"  Added {len(ex_tgt)} extra rows (x{args.extra_repeat}) -> train={len(train_indices):,}")

    keys = flat_keys(flat_ids, offsets)
    val_keys = set(keys[:n_val])
    if not 0 < n_val < total or len(val_keys) != n_val or not val_keys.isdisjoint(keys[n_val:]):
        raise ValueError("Validation must be nonempty, unique and disjoint from training (including extra_npz). "
                         "Rebuild the dataset or use scripts/repair_split.py for a legacy base dataset.")
    del keys, val_keys
    train_ds = FlatTokenDataset(flat_ids, offsets, targets, weights, train_indices)
    val_ds = FlatTokenDataset(flat_ids, offsets, targets, weights, val_indices)

    cat_balance_t = None
    if args.cat_weights_auto:
        tr_pos = ((1.0 - targets[train_indices, :, 0]) >= 0.35).sum(axis=0).astype(np.float32)
        med = float(np.median(np.maximum(tr_pos, 1.0)))
        bal = np.clip((med / np.maximum(tr_pos, 1.0)) ** 0.35, 0.88, 1.75).astype(np.float32)
        cat_balance_t = torch.from_numpy(bal).view(1, -1).to(device)
        print("Auto category balance multipliers:", [round(float(x), 2) for x in bal])

    use_pin = pin_memory_for(device)
    val_lengths = np.array([offsets[i + 1] - offsets[i] for i in val_indices], dtype=np.int64)
    val_sorted = val_indices[np.argsort(val_lengths)]
    val_ds = FlatTokenDataset(flat_ids, offsets, targets, weights, val_sorted)
    if args.no_bucket:
        train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True, num_workers=0, collate_fn=collate_batch, pin_memory=use_pin)
    else:
        tr_lengths = np.array([offsets[i + 1] - offsets[i] for i in train_indices], dtype=np.int64)
        train_sampler = BucketBatchSampler(tr_lengths, batch_size=args.batch_size, seed=args.seed)
        train_loader = DataLoader(train_ds, batch_sampler=train_sampler, num_workers=0, collate_fn=collate_batch, pin_memory=use_pin)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size * 2, shuffle=False, num_workers=0, collate_fn=collate_batch, pin_memory=use_pin)

    model, warm_started = build_model(args.arch, args.dropout, args.resume_ckpt, pool_type=args.pool_type, warm_start=args.warm_start)
    model = model.to(device)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"Arch={args.arch} pool={model.pool_type} params={n_params:,} warm_started={warm_started} device={device_label}")

    # Differential LR: protect multilingual token embeddings when warm-started from Keeper!
    emb_params, other_params = [], []
    frozen_prefixes = ("tok.", "pos.", "norm.") + tuple(f"layers.{k}." for k in range(args.freeze_lower_layers))
    for name, p in model.named_parameters():
        if args.freeze_lower_layers > 0 and name.startswith(frozen_prefixes):
            p.requires_grad = False
        if not p.requires_grad:
            continue
        if warm_started and (name.startswith("tok.") or name.startswith("pos.")):
            emb_params.append(p)
        else:
            other_params.append(p)

    param_groups = [{"params": other_params, "lr": args.lr}]
    if emb_params:
        param_groups.append({"params": emb_params, "lr": args.lr * args.emb_lr_mult})

    if device.type == "privateuseone":
        optimizer = DirectMLAdamW(param_groups, lr=args.lr, weight_decay=args.weight_decay, betas=(0.9, 0.98))
    else:
        optimizer = torch.optim.AdamW(param_groups, lr=args.lr, weight_decay=args.weight_decay, betas=(0.9, 0.98))
    total_steps = len(train_loader) * args.epochs
    warmup_steps = max(40, int(0.08 * total_steps))

    def lr_lambda(step):
        if step < warmup_steps:
            return float(step + 1) / float(warmup_steps)
        prog = float(step - warmup_steps) / float(max(1, total_steps - warmup_steps))
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * prog))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)
    ema = ModelEMA(model, decay=0.992)

    anchor_params = []
    if warm_started and args.anchor_reg > 0.0:
        anchor_params = [
            (p, p.detach().clone())
            for name, p in model.named_parameters()
            if p.requires_grad and not name.startswith("head.")
        ]

    best_val = float("inf")
    history = []
    t0 = time.time()

    for epoch in range(1, args.epochs + 1):
        model.train()
        tr_loss_t = torch.zeros((), device=device)
        tr_steps = 0
        for input_ids, tgt, w in train_loader:
            input_ids = input_ids.to(device, non_blocking=True)
            tgt = tgt.to(device, non_blocking=True)
            w = w.to(device, non_blocking=True)

            optimizer.zero_grad(set_to_none=True)
            with autocast_context(device):
                logits = model.forward_logits(input_ids)
                loss = compute_loss(
                    logits,
                    tgt,
                    w,
                    pos_cat_boost=args.pos_cat_boost,
                    entropy_reg=args.entropy_reg,
                    cat_balance=cat_balance_t,
                )
                if anchor_params:
                    l2 = sum((p - p0).pow(2).sum() for p, p0 in anchor_params)
                    loss = loss + args.anchor_reg * l2
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            ema.update(model)

            tr_loss_t += loss.detach()
            tr_steps += 1
        tr_loss = float(tr_loss_t.item())

        # Evaluate both raw & EMA model on val (overall weighted loss + macro category-balanced CE)
        def eval_model(m):
            m.eval()
            vloss, vn = 0.0, 0
            cat_pos_sum = np.zeros(13, dtype=np.float64)
            cat_pos_cnt = np.zeros(13, dtype=np.float64)
            cat_neg_sum, cat_neg_cnt = 0.0, 0
            with torch.no_grad():
                for input_ids, tgt, w in val_loader:
                    input_ids = input_ids.to(device, non_blocking=True)
                    tgt_dev = tgt.to(device, non_blocking=True)
                    w_dev = w.to(device, non_blocking=True)
                    with autocast_context(device):
                        logits = m.forward_logits(input_ids)
                        loss = compute_loss(logits, tgt_dev, w_dev, pos_cat_boost=args.pos_cat_boost)
                    log_p = F.log_softmax(logits.float().cpu(), dim=-1)
                    ce = -(tgt.float() * log_p).sum(dim=-1)  # [B, 13]
                    pos_mask = (1.0 - tgt[:, :, 0]) >= 0.45  # [B, 13]
                    ce_np = ce.numpy()
                    pm_np = pos_mask.numpy()
                    cat_pos_sum += (ce_np * pm_np).sum(axis=0)
                    cat_pos_cnt += pm_np.sum(axis=0)
                    ben_mask = (~pm_np.any(axis=1))
                    if ben_mask.any():
                        cat_neg_sum += float(ce_np[ben_mask].mean(axis=1).sum())
                        cat_neg_cnt += int(ben_mask.sum())
                    vloss += float(loss.item()) * len(w)
                    vn += len(w)
            overall_val = vloss / max(1, vn)
            active_cats = cat_pos_cnt > 0
            macro_pos = float((cat_pos_sum[active_cats] / cat_pos_cnt[active_cats]).mean()) if active_cats.any() else overall_val
            neg_ce = (cat_neg_sum / cat_neg_cnt) if cat_neg_cnt > 0 else overall_val
            macro_val = 0.70 * macro_pos + 0.30 * neg_ce
            return overall_val, macro_val

        val_raw, macro_raw = eval_model(model)
        val_ema, macro_ema = eval_model(ema.ema)
        if args.select_metric == "macro_val":
            use_ema = macro_ema <= macro_raw
            score_raw, score_ema = macro_raw, macro_ema
        else:
            use_ema = val_ema <= val_raw
            score_raw, score_ema = val_raw, val_ema
        val_best_ep = min(score_raw, score_ema)
        elapsed = time.time() - t0
        print(
            f"Epoch {epoch}/{args.epochs} ({elapsed:.1f}s) | "
            f"train_loss={tr_loss/max(1,tr_steps):.4f} val_raw={val_raw:.4f} val_ema={val_ema:.4f} "
            f"macro_raw={macro_raw:.4f} macro_ema={macro_ema:.4f}"
        )
        history.append({
            "epoch": epoch,
            "train_loss": tr_loss / max(1, tr_steps),
            "val_raw": val_raw,
            "val_ema": val_ema,
            "macro_raw": macro_raw,
            "macro_ema": macro_ema,
        })

        if val_best_ep < best_val:
            best_val = val_best_ep
            raw_state = ema.ema.state_dict() if use_ema else model.state_dict()
            best_state = {k: v.detach().cpu() for k, v in raw_state.items()}
            torch.save(
                {
                    "arch": args.arch,
                    "pool_type": model.pool_type,
                    "vocab_size": model.vocab_size,
                    "max_tokens": model.max_tokens,
                    "d_model": model.d_model,
                    "nhead": model.nhead,
                    "dim_feedforward": model.dim_feedforward,
                    "num_layers": model.num_layers,
                    "val_loss": val_ema if use_ema else val_raw,
                    "macro_val": macro_ema if use_ema else macro_raw,
                    "epoch": epoch,
                    "model": best_state,
                },
                os.path.join(args.out_dir, "best.pt"),
            )

    with open(os.path.join(args.out_dir, "history.json"), "w", encoding="utf-8") as f:
        json.dump(history, f, indent=2)
    print(f"Done! Best val_loss={best_val:.4f} saved to {args.out_dir}/best.pt ({time.time()-t0:.1f}s)")


if __name__ == "__main__":
    main()
