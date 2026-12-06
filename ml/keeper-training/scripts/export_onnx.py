import argparse
import inspect
import os
import numpy as np
import onnx
import onnxruntime as ort
from onnxruntime.quantization import QuantType, quantize_dynamic
import torch

from src.model import KeeperModel


def export_checkpoint(ckpt_path: str, out_fp32: str, out_int8: str, temperature: float = 1.0):
    os.makedirs(os.path.dirname(os.path.abspath(out_fp32)), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(out_int8)), exist_ok=True)

    state = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    model = KeeperModel(
        d_model=state["d_model"],
        nhead=state["nhead"],
        dim_feedforward=state["dim_feedforward"],
        num_layers=state["num_layers"],
        dropout=0.0,
        pool_type=state.get("pool_type", "mean"),
    )
    model.load_state_dict(state["model"])
    if temperature != 1.0:
        with torch.no_grad():
            model.head.weight.div_(temperature)
            model.head.bias.div_(temperature)
    model.eval()

    dummy = torch.tensor([[2, 42, 100, 500, 12, 0]], dtype=torch.long)
    # Use legacy TorchScript ONNX exporter for opset 17 clean graph identical to Lighthouse Keeper
    export_kwargs = dict(
        input_names=["input_ids"],
        output_names=["probs"],
        dynamic_axes={
            "input_ids": {0: "batch", 1: "seq"},
            "probs": {0: "batch"},
        },
        opset_version=17,
        do_constant_folding=True,
    )
    if "dynamo" in inspect.signature(torch.onnx.export).parameters:
        export_kwargs["dynamo"] = False

    torch.onnx.export(model, (dummy,), out_fp32, **export_kwargs)

    # Verify ONNX graph
    m = onnx.load(out_fp32)
    onnx.checker.check_model(m)

    # Dynamic INT8 quantization matching Lighthouse Keeper (Gather + MatMul + Gemm -> QUInt8)
    quantize_dynamic(
        model_input=out_fp32,
        model_output=out_int8,
        weight_type=QuantType.QUInt8,
    )

    # Numerical sanity check FP32 PyTorch vs FP32 ONNX vs INT8 ONNX
    test_ids = np.array([[2, 15, 200, 3000, 77, 19]], dtype=np.int64)
    with torch.no_grad():
        pt_out = model(torch.from_numpy(test_ids)).numpy()
    s32 = ort.InferenceSession(out_fp32, providers=["CPUExecutionProvider"])
    s8 = ort.InferenceSession(out_int8, providers=["CPUExecutionProvider"])
    o32 = s32.run(None, {"input_ids": test_ids})[0]
    o8 = s8.run(None, {"input_ids": test_ids})[0]

    print(
        f"Exported {ckpt_path}:\n"
        f"  FP32: {out_fp32} ({os.path.getsize(out_fp32)/1e6:.2f} MB) max_diff_vs_pt={np.max(np.abs(pt_out - o32)):.2e}\n"
        f"  INT8: {out_int8} ({os.path.getsize(out_int8)/1e6:.2f} MB) max_diff_vs_fp32={np.max(np.abs(o32 - o8)):.4f}\n"
        f"  output shape={o8.shape}, row_sums min/max={o8.sum(-1).min():.5f}/{o8.sum(-1).max():.5f}"
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--ckpt", required=True)
    p.add_argument("--out_fp32", required=True)
    p.add_argument("--out_int8", required=True)
    p.add_argument("--temperature", type=float, default=1.0)
    args = p.parse_args()
    export_checkpoint(args.ckpt, args.out_fp32, args.out_int8, temperature=args.temperature)
