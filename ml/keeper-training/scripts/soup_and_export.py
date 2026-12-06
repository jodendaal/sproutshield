import argparse
import os
import torch
from scripts.export_onnx import export_checkpoint


def make_soup(ckpt_paths: list[str], out_ckpt: str, weights: list[float] | None = None):
    states = [torch.load(p, map_location="cpu", weights_only=True) for p in ckpt_paths]
    if weights is None:
        norm_w = [1.0 / len(states)] * len(states)
    else:
        if len(weights) != len(states):
            raise ValueError(f"--weights length ({len(weights)}) must match --ckpts ({len(states)})")
        total = float(sum(weights))
        if total <= 0:
            raise ValueError("--weights sum must be positive")
        norm_w = [float(w) / total for w in weights]

    avg_model = {}
    keys = list(states[0]["model"].keys())
    for k in keys:
        t = sum(w * s["model"][k].float() for w, s in zip(norm_w, states))
        avg_model[k] = t.to(states[0]["model"][k].dtype)

    os.makedirs(os.path.dirname(os.path.abspath(out_ckpt)), exist_ok=True)
    out = dict(states[0])
    out["model"] = avg_model
    out["soup_sources"] = ckpt_paths
    out["soup_weights"] = norm_w
    torch.save(out, out_ckpt)
    print(f"Saved {len(ckpt_paths)}-checkpoint Model Soup -> {out_ckpt} (weights={[round(w, 4) for w in norm_w]})")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--ckpts", nargs="+", required=True)
    p.add_argument("--weights", nargs="+", type=float, default=None)
    p.add_argument("--out_ckpt", required=True)
    p.add_argument("--out_fp32", default=None)
    p.add_argument("--out_int8", default=None)
    p.add_argument("--temperature", type=float, default=1.0)
    args = p.parse_args()
    make_soup(args.ckpts, args.out_ckpt, weights=args.weights)
    if args.out_fp32 and args.out_int8:
        export_checkpoint(args.out_ckpt, args.out_fp32, args.out_int8, temperature=args.temperature)
