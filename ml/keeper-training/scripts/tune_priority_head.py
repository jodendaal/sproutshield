"""Fine-tune only the scam, grooming and sextortion output rows on frozen Keeper features."""

import argparse
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

from scripts.train import build_model
from src.config import CAT2ID, PAD_ID
from src.dataset_split import flat_keys


PRIORITY = ["scams", "grooming", "sextortion"]


@torch.no_grad()
def features(model, flat, offsets, indices):
    order = sorted(range(len(indices)), key=lambda j: offsets[indices[j] + 1] - offsets[indices[j]])
    pooled = torch.empty(len(indices), model.d_model)
    for start in range(0, len(order), 32):
        batch = order[start:start + 32]
        seqs = [flat[offsets[indices[j]]:offsets[indices[j] + 1]] for j in batch]
        ids = np.full((len(batch), max(map(len, seqs))), PAD_ID, dtype=np.int64)
        for j, seq in enumerate(seqs):
            ids[j, :len(seq)] = seq
        pooled[batch] = model.encode_pooled(torch.from_numpy(ids))
    return pooled


def balanced_loss(logits, targets):
    ce = -(targets * logits.log_softmax(-1)).sum(-1)
    positive = targets[:, :, 0] < 0.5
    if not positive.any(0).all() or not (~positive).any(0).all():
        raise ValueError("Each priority category needs both active and inactive examples")
    return ((ce * positive).sum(0) / positive.sum(0) +
            (ce * ~positive).sum(0) / (~positive).sum(0)).mean() / 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default="data/processed/v1_1_clean_split.npz")
    parser.add_argument("--checkpoint", default="weights/sproutshield_keeper_v1_1_fp32.pt")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    torch.set_num_threads(2)
    torch.manual_seed(42)
    rng = np.random.default_rng(42)
    cat_ids = [CAT2ID[c] for c in PRIORITY]
    with np.load(args.dataset) as data:
        flat, off = data["flat_ids"], data["offsets"]
        n = int(data["n_val"][0])
        targets = data["targets"][:, cat_ids, :]
    keys = flat_keys(flat, off)
    if len(set(keys[:n])) != n or not set(keys[:n]).isdisjoint(keys[n:]):
        raise ValueError("Use a unique validation set disjoint from training")
    # Repeated replay rows should not dominate a small head-only update.
    unique = np.array(list(dict((keys[i], i) for i in range(n, len(keys))).values()))
    active = (targets[unique, :, 0] < 0.5).any(1)
    negative = unique[~active]
    train = np.r_[unique[active], rng.choice(negative, min(len(negative), 4096), replace=False)]
    model, _ = build_model("4l-256", 0.0, args.checkpoint)
    model.eval()
    indices = np.r_[np.arange(n), train]
    x = features(model, flat, off, indices)
    y = torch.from_numpy(targets[indices])
    rows = [c * 4 + level for c in cat_ids for level in range(4)]
    w0, b0 = model.head.weight.detach()[rows], model.head.bias.detach()[rows]
    w, b = w0.clone().requires_grad_(), b0.clone().requires_grad_()
    optimizer = torch.optim.Adam([w, b], lr=0.0005)
    def logits(inputs):
        return F.linear(inputs, w, b).reshape(-1, len(cat_ids), 4)
    with torch.no_grad():
        original = logits(x)
        best = initial = balanced_loss(original[:n], y[:n]).item()
    best_params = None
    for step in range(1, 81):
        pred = logits(x[n:])
        # Anchor predictions to v1.1 to limit drift on the oversampled fit set.
        loss = balanced_loss(pred, y[n:]) + F.kl_div(
            pred.log_softmax(-1), original[n:].softmax(-1), reduction="batchmean") / len(cat_ids)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        if step % 5 == 0:
            with torch.no_grad():
                dev = balanced_loss(logits(x[:n]), y[:n]).item()
                if dev < best:
                    best = dev
                    best_params = w.clone(), b.clone(), step
    if best_params is None:
        raise SystemExit("No validation improvement; no checkpoint written")
    with torch.no_grad():
        model.head.weight[rows] = best_params[0]
        model.head.bias[rows] = best_params[1]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("xb") as out:
        torch.save(dict(model=model.state_dict(), d_model=model.d_model, nhead=model.nhead,
                        num_layers=model.num_layers, dim_feedforward=model.dim_feedforward,
                        priority_categories=PRIORITY, priority_val_loss=best, steps=best_params[2]), out)
    print(f"Fit on {len(train)} unique inputs; validation={n}, priority loss {initial:.4f} -> {best:.4f}, step={best_params[2]}")


if __name__ == "__main__":
    main()
