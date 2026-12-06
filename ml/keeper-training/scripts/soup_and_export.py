import argparse
import os
import torch
from scripts.export_onnx import export_checkpoint


def make_soup(ckpt_paths: list[str], out_ckpt: str):
    states = [torch.load(p, map_location="cpu", weights_only=True) for p in ckpt_paths]
    avg_model = {}
    keys = list(states[0]["model"].keys())
    for k in keys:
        t = sum(s["model"][k].float() for s in states) / len(states)
        avg_model[k] = t.to(states[0]["model"][k].dtype)

    os.makedirs(os.path.dirname(os.path.abspath(out_ckpt)), exist_ok=True)
    out = dict(states[0])
    out["model"] = avg_model
    out["soup_sources"] = ckpt_paths
    torch.save(out, out_ckpt)
    print(f"Saved {len(ckpt_paths)}-checkpoint Model Soup -> {out_ckpt}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--ckpts", nargs="+", required=True)
    p.add_argument("--out_ckpt", required=True)
    p.add_argument("--out_fp32", required=True)
    p.add_argument("--out_int8", required=True)
    p.add_argument("--temperature", type=float, default=1.0)
    args = p.parse_args()
    make_soup(args.ckpts, args.out_ckpt)
    export_checkpoint(args.out_ckpt, args.out_fp32, args.out_int8, temperature=args.temperature)
