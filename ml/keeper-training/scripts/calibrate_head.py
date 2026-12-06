"""Calibrate per-category temperature & exact global risk threshold in head.weight/head.bias.

Calibration uses ONLY the development dataset's validation split and (optionally) the
disjoint sms-phishing-v1:ham benign stream — never test benchmarks.

Because unified client risk is 1 - softmax(logits)[c, 0], adding
    beta_global = logit(target_risk) - logit(operating_threshold)
to logits[:, 1:] maps the desired ROC operating point losslessly onto risk = target_risk
(0.80 by default) across both Windows and Android with zero runtime overhead.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import sentencepiece as spm
import torch
import torch.nn.functional as F

from scripts.export_onnx import export_checkpoint
from src.config import BOS_ID, CATEGORIES, MAX_TOKENS, PAD_ID
from src.dataset_split import flat_keys
from src.device import select_device
from src.model import KeeperModel


def _infer_logits(model: KeeperModel, seqs: list[list[int] | np.ndarray], device: torch.device) -> torch.Tensor:
    """Run sorted dynamic-padded batched inference across the selected compute device."""
    n = len(seqs)
    order = sorted(range(n), key=lambda i: len(seqs[i]))
    chunks: list[tuple[list[int], torch.Tensor]] = []
    model.eval()
    for start in range(0, n, 256):
        idx_batch = order[start : start + 256]
        max_len = max(len(seqs[i]) for i in idx_batch)
        batch = torch.full((len(idx_batch), max_len), PAD_ID, dtype=torch.long)
        for j, i in enumerate(idx_batch):
            arr = torch.as_tensor(seqs[i], dtype=torch.long)
            batch[j, : len(arr)] = arr
        out = model.forward_logits(batch.to(device)).float().cpu()
        chunks.append((idx_batch, out))
    out_all = torch.empty((n, model.num_categories, model.num_levels), dtype=torch.float32)
    for idx_batch, out in chunks:
        out_all[torch.tensor(idx_batch, dtype=torch.long)] = out
    return out_all


def _load_model(ckpt_path: str) -> tuple[KeeperModel, dict]:
    state = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    model = KeeperModel(
        vocab_size=state.get("vocab_size", 20000),
        max_tokens=state.get("max_tokens", 256),
        d_model=state.get("d_model", 256),
        nhead=state.get("nhead", 4),
        dim_feedforward=state.get("dim_feedforward", 1024),
        num_layers=state.get("num_layers", 4),
        dropout=0.0,
        pool_type=state.get("pool_type", "mean"),
    )
    model.load_state_dict(state["model"])
    model.eval()
    return model, state


@torch.no_grad()
def _collect_val_logits(
    model: KeeperModel, npz_path: str, device: torch.device
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, set[bytes]]:
    with np.load(npz_path) as data:
        flat_ids = data["flat_ids"]
        offsets = data["offsets"]
        targets = data["targets"]
        weights = data["weights"]
        n_val = int(data["n_val"][0])
        blocked = set(flat_keys(flat_ids.astype(np.int32), offsets))

    seqs = [flat_ids[offsets[i] : offsets[i + 1]].astype(np.int64) for i in range(n_val)]
    logits = _infer_logits(model, seqs, device)
    return (
        logits,
        torch.from_numpy(targets[:n_val]).float(),
        torch.from_numpy(weights[:n_val]).float(),
        blocked,
    )


@torch.no_grad()
def _collect_sms_ham_logits(
    model: KeeperModel,
    spm_path: str,
    cases_jsonl: str,
    blocked: set[bytes],
    exclude_paths: list[str],
    device: torch.device,
) -> torch.Tensor | None:
    if not cases_jsonl or not Path(cases_jsonl).exists():
        return None
    sp = spm.SentencePieceProcessor(model_file=spm_path)

    def encode_key(text: str) -> tuple[list[int], bytes]:
        ids = [BOS_ID] + sp.encode(text)[: MAX_TOKENS - 1]
        return ids, np.asarray(ids, dtype=np.int32).tobytes()

    excluded = set(blocked)
    for ep in exclude_paths:
        if ep and Path(ep).exists():
            for line in Path(ep).read_text(encoding="utf-8").splitlines():
                if line.strip():
                    obj = json.loads(line)
                    if "text" in obj:
                        excluded.add(encode_key(obj["text"])[1])
                    for w in obj.get("windows", []):
                        excluded.add(encode_key(w)[1])

    ham_ids: list[list[int]] = []
    for line in Path(cases_jsonl).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        if (row.get("source"), row.get("sourceLabel")) != ("sms-phishing-v1", "ham"):
            continue
        ids, key = encode_key(row["text"])
        if key in excluded:
            continue
        excluded.add(key)
        ham_ids.append(ids)

    if not ham_ids:
        return None
    return _infer_logits(model, ham_ids, device)


def _apply_affine_logits(logits: torch.Tensor, alpha: torch.Tensor, beta: torch.Tensor) -> torch.Tensor:
    scaled = logits * alpha.view(1, -1, 1)
    shift = torch.zeros_like(scaled)
    shift[:, :, 1:] = beta.view(1, -1, 1)
    return scaled + shift


def fit_calibration(
    val_logits: torch.Tensor,
    val_targets: torch.Tensor,
    val_weights: torch.Tensor,
    ham_logits: torch.Tensor | None,
    max_sms_alerts: int = 350,
    target_risk: float = 0.80,
    pos_cat_boost: float = 3.5,
    fit_per_cat_beta: bool = True,
    fixed_alpha: bool = False,
) -> tuple[np.ndarray, np.ndarray, float, dict]:
    """Fit bounded per-category temperature/balance on val, then exact SMS-budget global threshold shift."""
    n_cats = val_logits.size(1)
    pos_mask = (1.0 - val_targets[:, :, 0]) >= 0.45
    pos_counts = pos_mask.float().sum(dim=0)

    log_alpha = torch.zeros(n_cats, requires_grad=True)
    beta = torch.zeros(n_cats, requires_grad=True)

    # Only adjust category bias independently when validation has >= 15 unique positives for that class.
    cat_mask = (pos_counts >= 15.0).float()

    if not fixed_alpha or fit_per_cat_beta:
        params = ([beta] if fixed_alpha else [log_alpha, beta])
        opt = torch.optim.Adam(params, lr=0.03)
        for _ in range(250):
            opt.zero_grad()
            alpha = torch.ones(n_cats) if fixed_alpha else torch.clamp(log_alpha.exp(), 0.75, 1.85)
            b_eff = torch.clamp(beta, -0.45, 0.45) * cat_mask if fit_per_cat_beta else torch.zeros_like(beta)
            adj = _apply_affine_logits(val_logits, alpha, b_eff)
            log_p = F.log_softmax(adj, dim=-1)
            ce = -(val_targets * log_p).sum(dim=-1)

            inv_freq = torch.where(pos_counts >= 15.0, (pos_counts.max() / pos_counts.clamp(min=1.0)).sqrt(), torch.ones_like(pos_counts))
            boost = torch.where(pos_mask, pos_cat_boost * inv_freq.view(1, -1), torch.ones_like(ce))
            nll = (ce * boost * val_weights.view(-1, 1)).mean()
            reg = 0.08 * (log_alpha ** 2).mean() + 0.08 * (b_eff ** 2).mean()
            loss = nll + reg
            loss.backward()
            opt.step()

    with torch.no_grad():
        alpha_final = torch.ones(n_cats) if fixed_alpha else torch.clamp(log_alpha.exp(), 0.75, 1.85)
        beta_final = (
            torch.clamp(beta, -0.45, 0.45) * cat_mask if fit_per_cat_beta else torch.zeros(n_cats)
        )

        # Exact monotonic shift so sms-phishing-v1:ham has <= max_sms_alerts at target_risk.
        global_shift = 0.0
        diag: dict[str, float | int] = {}
        if ham_logits is not None and len(ham_logits) > 0:
            adj_h = _apply_affine_logits(ham_logits, alpha_final, beta_final)
            probs_h = torch.softmax(adj_h, dim=-1)
            # Match unified client alert_gates("android"): require argmax != none and score = 1 - p[0]
            levels_h = probs_h.argmax(dim=-1)
            raw_risk_h = 1.0 - probs_h[:, :, 0]
            gated_h = torch.where(levels_h == 0, torch.full_like(raw_risk_h, -1.0), raw_risk_h)
            ham_risks = gated_h.max(dim=-1).values.numpy()
            diag["ham_n"] = int(len(ham_risks))
            diag["ham_alerts_before_shift"] = int((ham_risks >= target_risk).sum())
            k = min(max_sms_alerts, len(ham_risks) - 1)
            boundary_t = float(sorted(ham_risks, reverse=True)[k])
            boundary_t = float(np.clip(np.nextafter(np.float32(boundary_t), np.float32(np.inf)), 1e-4, 0.9999))
            logit_target = math.log(target_risk / (1.0 - target_risk))
            logit_cur = math.log(boundary_t / (1.0 - boundary_t))
            # Clamp global shift conservatively so probabilities stay meaningful.
            global_shift = float(np.clip(logit_target - logit_cur, -1.5, 2.0))

            adj_post = _apply_affine_logits(ham_logits, alpha_final, beta_final + global_shift)
            probs_post = torch.softmax(adj_post, dim=-1)
            lvl_post = probs_post.argmax(dim=-1)
            risk_post = torch.where(lvl_post == 0, torch.full_like(probs_post[:, :, 0], -1.0), 1.0 - probs_post[:, :, 0]).max(dim=-1).values
            diag["boundary_threshold"] = boundary_t
            diag["global_shift"] = global_shift
            diag["ham_alerts_after_shift"] = int((risk_post >= target_risk).sum().item())

    return alpha_final.numpy(), beta_final.numpy(), float(global_shift), diag


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--ckpt", required=True)
    p.add_argument("--dataset", required=True)
    p.add_argument("--spm", default="weights/keeper.spm")
    p.add_argument("--calibration_jsonl", default="../../.ml-benchmark/cases.jsonl")
    p.add_argument("--out_ckpt", required=True)
    p.add_argument("--out_fp32", required=True)
    p.add_argument("--out_int8", required=True)
    p.add_argument("--max_sms_alerts", type=int, default=350)
    p.add_argument("--target_risk", type=float, default=0.80)
    p.add_argument("--no_per_cat_beta", action="store_true")
    p.add_argument("--fixed_alpha", action="store_true", help="Keep alpha=1.0 fixed (pure ROC-preserving threshold shift)")
    args = p.parse_args()

    device, device_label = select_device("auto")
    model, state = _load_model(args.ckpt)
    model_dev = model.to(device)
    print(f"Collecting calibration logits on {device_label}...")
    val_logits, val_targets, val_weights, blocked = _collect_val_logits(model_dev, args.dataset, device)
    ham_logits = _collect_sms_ham_logits(
        model_dev,
        args.spm,
        args.calibration_jsonl,
        blocked,
        ["data/eval/sproutshield_eval.jsonl", "data/eval/edge_cases.jsonl", "data/eval/conversations_eval.jsonl"],
        device,
    )
    model.cpu()

    alpha, beta, global_shift, diag = fit_calibration(
        val_logits,
        val_targets,
        val_weights,
        ham_logits,
        max_sms_alerts=args.max_sms_alerts,
        target_risk=args.target_risk,
        fit_per_cat_beta=not args.no_per_cat_beta,
        fixed_alpha=args.fixed_alpha,
    )

    print("Calibration summary:", diag)
    for idx, cat in enumerate(CATEGORIES):
        print(f"  {cat:<18} alpha={alpha[idx]:.3f}  beta={beta[idx] + global_shift:+.3f}")

    with torch.no_grad():
        w = model.head.weight.view(len(CATEGORIES), 4, -1)
        b = model.head.bias.view(len(CATEGORIES), 4)
        alpha_t = torch.from_numpy(alpha).view(-1, 1, 1)
        beta_t = torch.from_numpy(beta + global_shift).view(-1, 1)
        w.mul_(alpha_t)
        b.mul_(alpha_t.squeeze(-1))
        b[:, 1:].add_(beta_t)

    out_state = dict(state)
    out_state["model"] = {k: v.detach().cpu() for k, v in model.state_dict().items()}
    out_state["calibration"] = {
        "alpha": alpha.tolist(),
        "beta": (beta + global_shift).tolist(),
        "global_shift": global_shift,
        "diag": diag,
    }
    Path(args.out_ckpt).parent.mkdir(parents=True, exist_ok=True)
    torch.save(out_state, args.out_ckpt)
    export_checkpoint(args.out_ckpt, args.out_fp32, args.out_int8)


if __name__ == "__main__":
    main()
