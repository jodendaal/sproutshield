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
from torch.utils.data import Dataset, DataLoader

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
) -> torch.Tensor:
    """
    Soft cross-entropy over [B, 13, 4] with active-category boost so the 12 'none' categories
    do not drown out the 1-2 active risk categories, plus optional conditional-entropy penalty
    over non-none levels so risky predictions commit decisively for both Windows & Android.
    """
    log_probs = F.log_softmax(logits, dim=-1)  # [B, 13, 4]
    ce_per_cat = -(targets * log_probs).sum(dim=-1)  # [B, 13]

    is_active = (1.0 - targets[:, :, 0]) >= 0.35  # [B, 13]
    cat_w = torch.where(is_active, torch.full_like(ce_per_cat, pos_cat_boost), torch.ones_like(ce_per_cat))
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


def build_model(arch: str, dropout: float, resume_ckpt: str | None) -> tuple[KeeperModel, bool]:
    if resume_ckpt:
        state = torch.load(resume_ckpt, map_location="cpu", weights_only=True)
        model = KeeperModel(
            d_model=state.get("d_model", 256),
            nhead=state.get("nhead", 4),
            dim_feedforward=state.get("dim_feedforward", 1024),
            num_layers=state.get("num_layers", 4),
            dropout=dropout,
        )
        model.load_state_dict(state["model"])
        return model, True

    warm_started = True
    if arch == "4l-256":
        model = KeeperModel.from_keeper_onnx("baselines/lighthouse-keeper/keeper-fp32.onnx", dropout=dropout)
    elif arch == "6l-256":
        base = KeeperModel.from_keeper_onnx("baselines/lighthouse-keeper/keeper-fp32.onnx", dropout=dropout)
        model = base.expand_depth_llama_pro(6)
    elif arch == "8l-256":
        base = KeeperModel.from_keeper_onnx("baselines/lighthouse-keeper/keeper-fp32.onnx", dropout=dropout)
        model = base.expand_depth_llama_pro(8)
    elif arch == "6l-384":
        model = KeeperModel(d_model=384, nhead=6, dim_feedforward=1536, num_layers=6, dropout=dropout)
        warm_started = False
    else:
        raise ValueError(f"Unknown arch: {arch}")

    return model, warm_started


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--arch", type=str, default="6l-256", choices=["4l-256", "6l-256", "8l-256", "6l-384"])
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

    use_pin = pin_memory_for(device)
    train_loader = DataLoader(train_ds, batch_size=args.batch_size, shuffle=True, num_workers=0, collate_fn=collate_batch, pin_memory=use_pin)
    val_loader = DataLoader(val_ds, batch_size=args.batch_size * 2, shuffle=False, num_workers=0, collate_fn=collate_batch, pin_memory=use_pin)

    model, warm_started = build_model(args.arch, args.dropout, args.resume_ckpt)
    model = model.to(device)
    n_params = sum(p.numel() for p in model.parameters())
    print(f"Arch={args.arch} params={n_params:,} warm_started={warm_started} device={device_label}")

    # Differential LR: protect multilingual token embeddings when warm-started from Keeper!
    emb_params, other_params = [], []
    for name, p in model.named_parameters():
        if not p.requires_grad:
            continue
        if warm_started and (name.startswith("tok.") or name.startswith("pos.")):
            emb_params.append(p)
        else:
            other_params.append(p)

    param_groups = [{"params": other_params, "lr": args.lr}]
    if emb_params:
        param_groups.append({"params": emb_params, "lr": args.lr * args.emb_lr_mult})

    adamw_kwargs = dict(weight_decay=args.weight_decay, betas=(0.9, 0.98))
    if device.type == "privateuseone":
        # DirectML lacks aten::lerp.Scalar_out used by foreach AdamW
        adamw_kwargs["foreach"] = False
    optimizer = torch.optim.AdamW(param_groups, **adamw_kwargs)
    total_steps = len(train_loader) * args.epochs
    warmup_steps = max(50, int(0.08 * total_steps))

    def lr_lambda(step):
        if step < warmup_steps:
            return float(step + 1) / float(warmup_steps)
        prog = float(step - warmup_steps) / float(max(1, total_steps - warmup_steps))
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * prog))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)
    ema = ModelEMA(model, decay=0.996)

    best_val = float("inf")
    history = []
    t0 = time.time()

    for epoch in range(1, args.epochs + 1):
        model.train()
        tr_loss = 0.0
        tr_steps = 0
        for input_ids, tgt, w in train_loader:
            input_ids = input_ids.to(device, non_blocking=True)
            tgt = tgt.to(device, non_blocking=True)
            w = w.to(device, non_blocking=True)

            optimizer.zero_grad(set_to_none=True)
            with autocast_context(device):
                logits = model.forward_logits(input_ids)
                loss = compute_loss(logits, tgt, w, pos_cat_boost=args.pos_cat_boost, entropy_reg=args.entropy_reg)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            scheduler.step()
            ema.update(model)

            tr_loss += float(loss.item())
            tr_steps += 1

        # Evaluate both raw & EMA model on val
        def eval_model(m):
            m.eval()
            vloss, vn = 0.0, 0
            with torch.no_grad():
                for input_ids, tgt, w in val_loader:
                    input_ids = input_ids.to(device, non_blocking=True)
                    tgt = tgt.to(device, non_blocking=True)
                    w = w.to(device, non_blocking=True)
                    with autocast_context(device):
                        logits = m.forward_logits(input_ids)
                        loss = compute_loss(logits, tgt, w, pos_cat_boost=args.pos_cat_boost)
                    vloss += float(loss.item()) * len(w)
                    vn += len(w)
            return vloss / max(1, vn)

        val_raw = eval_model(model)
        val_ema = eval_model(ema.ema)
        use_ema = val_ema <= val_raw
        val_best_ep = min(val_raw, val_ema)
        elapsed = time.time() - t0
        print(
            f"Epoch {epoch}/{args.epochs} ({elapsed:.1f}s) | "
            f"train_loss={tr_loss/max(1,tr_steps):.4f} val_raw={val_raw:.4f} val_ema={val_ema:.4f}"
        )
        history.append({"epoch": epoch, "train_loss": tr_loss / max(1, tr_steps), "val_raw": val_raw, "val_ema": val_ema})

        if val_best_ep < best_val:
            best_val = val_best_ep
            raw_state = ema.ema.state_dict() if use_ema else model.state_dict()
            best_state = {k: v.detach().cpu() for k, v in raw_state.items()}
            torch.save(
                {
                    "arch": args.arch,
                    "d_model": model.d_model,
                    "nhead": model.nhead,
                    "dim_feedforward": model.dim_feedforward,
                    "num_layers": model.num_layers,
                    "val_loss": best_val,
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
