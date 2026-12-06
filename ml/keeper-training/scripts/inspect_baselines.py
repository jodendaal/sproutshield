import os
import onnx
from collections import Counter

for label, path in [
    ("keeper-fp32", "baselines/lighthouse-keeper/keeper-fp32.onnx"),
    ("keeper-int8", "baselines/lighthouse-keeper/keeper.onnx"),
    ("minilm-toxic-int8", "baselines/minilm-toxic-onnx/model_optimized_quantized.onnx"),
]:
    if not os.path.exists(path):
        print(f"MISSING: {path}")
        continue
    print("=" * 60)
    print(f"{label}: {path} ({os.path.getsize(path)/1e6:.2f} MB)")
    m = onnx.load(path)
    print("  ir_version:", m.ir_version, "opsets:", [(o.domain, o.version) for o in m.opset_import])
    print("  inputs:", [(i.name, i.type.tensor_type.elem_type, [d.dim_param or d.dim_value for d in i.type.tensor_type.shape.dim]) for i in m.graph.input])
    print("  outputs:", [(o.name, o.type.tensor_type.elem_type, [d.dim_param or d.dim_value for d in o.type.tensor_type.shape.dim]) for o in m.graph.output])
    ops = Counter(n.op_type for n in m.graph.node)
    print("  num_nodes:", len(m.graph.node), "top_ops:", ops.most_common(20))
    print("  num_initializers:", len(m.graph.initializer))
    if label == "keeper-fp32":
        print("  --- keeper-fp32 initializers ---")
        total_params = 0
        for init in m.graph.initializer:
            dims = list(init.dims)
            n = 1
            for d in dims:
                n *= d
            total_params += n
            print(f"    {init.name}: {dims} dtype={init.data_type}")
        print(f"  total_params: {total_params:,}")
        print("  --- keeper-fp32 first 40 nodes ---")
        for i, node in enumerate(m.graph.node[:40]):
            print(f"    [{i:02d}] {node.op_type:20s} in={list(node.input)} out={list(node.output)}")
        print("  --- keeper-fp32 last 25 nodes ---")
        for i, node in enumerate(m.graph.node[-25:], start=max(0, len(m.graph.node)-25)):
            print(f"    [{i:02d}] {node.op_type:20s} in={list(node.input)} out={list(node.output)}")
