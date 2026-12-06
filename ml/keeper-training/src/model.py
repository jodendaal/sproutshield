import copy
import math
import onnx
from onnx import numpy_helper
import torch
import torch.nn as nn
import torch.nn.functional as F

from src.config import CATEGORIES, LEVELS, MAX_TOKENS, PAD_ID, VOCAB_SIZE


class KeeperEncoderLayer(nn.Module):
    """Exact pre-LN Transformer encoder layer matching Lighthouse Keeper ONNX export."""

    def __init__(self, d_model: int = 256, nhead: int = 4, dim_feedforward: int = 1024, dropout: float = 0.1):
        super().__init__()
        assert d_model % nhead == 0
        self.d_model = d_model
        self.nhead = nhead
        self.head_dim = d_model // nhead

        self.norm1 = nn.LayerNorm(d_model, eps=1e-5)
        self.in_proj_weight = nn.Parameter(torch.empty(3 * d_model, d_model))
        self.in_proj_bias = nn.Parameter(torch.zeros(3 * d_model))
        self.out_proj = nn.Linear(d_model, d_model)

        self.norm2 = nn.LayerNorm(d_model, eps=1e-5)
        self.linear1 = nn.Linear(d_model, dim_feedforward)
        self.linear2 = nn.Linear(dim_feedforward, d_model)
        self.dropout = nn.Dropout(dropout)

        nn.init.xavier_uniform_(self.in_proj_weight)
        nn.init.xavier_uniform_(self.out_proj.weight)
        nn.init.zeros_(self.out_proj.bias)
        nn.init.xavier_uniform_(self.linear1.weight)
        nn.init.zeros_(self.linear1.bias)
        nn.init.xavier_uniform_(self.linear2.weight)
        nn.init.zeros_(self.linear2.bias)

    def zero_init_residual(self):
        """Initialize residual output projections to zero for function-preserving depth expansion (LLaMA-Pro)."""
        nn.init.zeros_(self.out_proj.weight)
        nn.init.zeros_(self.out_proj.bias)
        nn.init.zeros_(self.linear2.weight)
        nn.init.zeros_(self.linear2.bias)

    def forward(self, x: torch.Tensor, valid_mask: torch.Tensor) -> torch.Tensor:
        # x: [B, T, D], valid_mask: [B, T] bool (True where token != pad)
        B, T, D = x.shape
        h = self.norm1(x)
        qkv = F.linear(h, self.in_proj_weight, self.in_proj_bias)
        qkv = qkv.view(B, T, 3, self.nhead, self.head_dim).permute(2, 0, 3, 1, 4)
        q, k, v = qkv[0], qkv[1], qkv[2]  # each [B, H, T, Hd]

        scores = torch.matmul(q, k.transpose(-2, -1)) / math.sqrt(self.head_dim)
        # Mask out pad keys
        key_mask = valid_mask[:, None, None, :]  # [B, 1, 1, T]
        scores = scores.masked_fill(~key_mask, -1e9)
        attn = F.softmax(scores, dim=-1)
        attn = self.dropout(attn)

        ctx = torch.matmul(attn, v).transpose(1, 2).contiguous().view(B, T, D)
        x = x + self.dropout(self.out_proj(ctx))

        h2 = self.norm2(x)
        ff = self.linear2(self.dropout(F.gelu(self.linear1(h2))))
        x = x + self.dropout(ff)
        return x


class KeeperModel(nn.Module):
    """Drop-in compatible PyTorch architecture for SproutShield / Lighthouse Keeper."""

    def __init__(
        self,
        vocab_size: int = VOCAB_SIZE,
        max_tokens: int = MAX_TOKENS,
        d_model: int = 256,
        nhead: int = 4,
        dim_feedforward: int = 1024,
        num_layers: int = 4,
        num_categories: int = len(CATEGORIES),
        num_levels: int = len(LEVELS),
        dropout: float = 0.1,
        pool_type: str = "mean",
    ):
        super().__init__()
        if pool_type not in ("mean", "attn"):
            raise ValueError(f"Unknown pool_type: {pool_type}")
        self.vocab_size = vocab_size
        self.max_tokens = max_tokens
        self.d_model = d_model
        self.nhead = nhead
        self.dim_feedforward = dim_feedforward
        self.num_layers = num_layers
        self.num_categories = num_categories
        self.num_levels = num_levels
        self.pool_type = pool_type

        self.tok = nn.Embedding(vocab_size, d_model, padding_idx=PAD_ID)
        self.pos = nn.Embedding(max_tokens, d_model)
        self.norm = nn.LayerNorm(d_model, eps=1e-5)
        self.layers = nn.ModuleList(
            [KeeperEncoderLayer(d_model, nhead, dim_feedforward, dropout) for _ in range(num_layers)]
        )
        self.out_norm = nn.LayerNorm(d_model, eps=1e-5)
        if pool_type == "attn":
            self.pool_attn = nn.Linear(d_model, 1)
            self.pool_out = nn.Linear(d_model, d_model)
            # Zero-init residual projection so warm-started checkpoints preserve step-0 behavior.
            nn.init.zeros_(self.pool_out.weight)
            nn.init.zeros_(self.pool_out.bias)
        self.head = nn.Linear(d_model, num_categories * num_levels)
        self.dropout = nn.Dropout(dropout)

    def encode_pooled(self, input_ids: torch.Tensor) -> torch.Tensor:
        B, T = input_ids.shape
        valid_mask = input_ids != PAD_ID  # [B, T]
        positions = torch.arange(T, device=input_ids.device, dtype=torch.long)
        x = self.norm(self.tok(input_ids) + self.pos(positions))
        x = self.dropout(x)
        for layer in self.layers:
            x = layer(x, valid_mask)
        mask_f = valid_mask.unsqueeze(-1).to(x.dtype)
        mean_pooled = (x * mask_f).sum(dim=1) / mask_f.sum(dim=1).clamp(min=1.0)
        if self.pool_type == "attn":
            scores = self.pool_attn(x).squeeze(-1)
            scores = scores.masked_fill(~valid_mask, -1e4)
            attn_w = torch.softmax(scores, dim=1).unsqueeze(-1)
            attn_pooled = (x * attn_w).sum(dim=1)
            pooled = mean_pooled + self.pool_out(attn_pooled)
            return self.out_norm(pooled)
        return self.out_norm(mean_pooled)

    def forward_logits(self, input_ids: torch.Tensor) -> torch.Tensor:
        pooled = self.encode_pooled(input_ids)
        logits = self.head(pooled)
        return logits.view(input_ids.size(0), self.num_categories, self.num_levels)

    def forward(self, input_ids: torch.Tensor) -> torch.Tensor:
        logits = self.forward_logits(input_ids)
        return F.softmax(logits, dim=-1)

    @classmethod
    def from_keeper_onnx(cls, onnx_path: str, dropout: float = 0.1, pool_type: str = "mean") -> "KeeperModel":
        """Load exact FP32 weights from Prosperitytech/lighthouse-keeper keeper-fp32.onnx."""
        m = onnx.load(onnx_path)
        inits = {i.name: numpy_helper.to_array(i).copy() for i in m.graph.initializer}

        # Map each MatMul node output prefix -> its weight initializer name
        matmul_weights = {}
        for node in m.graph.node:
            if node.op_type == "MatMul":
                for inp in node.input:
                    if inp in inits:
                        matmul_weights[node.output[0]] = inits[inp]

        model = cls(
            vocab_size=inits["m.tok.weight"].shape[0],
            max_tokens=inits["m.pos.weight"].shape[0],
            d_model=inits["m.tok.weight"].shape[1],
            nhead=4,
            dim_feedforward=inits["m.enc.layers.0.linear1.bias"].shape[0],
            num_layers=4,
            dropout=dropout,
            pool_type=pool_type,
        )

        with torch.no_grad():
            model.tok.weight.copy_(torch.from_numpy(inits["m.tok.weight"]))
            model.pos.weight.copy_(torch.from_numpy(inits["m.pos.weight"]))
            model.norm.weight.copy_(torch.from_numpy(inits["m.norm.weight"]))
            model.norm.bias.copy_(torch.from_numpy(inits["m.norm.bias"]))
            model.out_norm.weight.copy_(torch.from_numpy(inits["m.out_norm.weight"]))
            model.out_norm.bias.copy_(torch.from_numpy(inits["m.out_norm.bias"]))
            model.head.weight.copy_(torch.from_numpy(inits["m.head.weight"]))
            model.head.bias.copy_(torch.from_numpy(inits["m.head.bias"]))

            for idx in range(4):
                layer = model.layers[idx]
                p = f"m.enc.layers.{idx}"
                layer.norm1.weight.copy_(torch.from_numpy(inits[f"{p}.norm1.weight"]))
                layer.norm1.bias.copy_(torch.from_numpy(inits[f"{p}.norm1.bias"]))
                layer.norm2.weight.copy_(torch.from_numpy(inits[f"{p}.norm2.weight"]))
                layer.norm2.bias.copy_(torch.from_numpy(inits[f"{p}.norm2.bias"]))
                layer.in_proj_bias.copy_(torch.from_numpy(inits[f"{p}.self_attn.in_proj_bias"]))
                layer.out_proj.bias.copy_(torch.from_numpy(inits[f"{p}.self_attn.out_proj.bias"]))
                layer.linear1.bias.copy_(torch.from_numpy(inits[f"{p}.linear1.bias"]))
                layer.linear2.bias.copy_(torch.from_numpy(inits[f"{p}.linear2.bias"]))

                # Find matching MatMul weights (ONNX MatMul is x @ W, PyTorch Linear is x @ W.T)
                in_proj_w = matmul_weights[f"/m/enc/layers.{idx}/self_attn/MatMul_output_0"]
                out_proj_w = matmul_weights[f"/m/enc/layers.{idx}/self_attn/out_proj/MatMul_output_0"]
                lin1_w = matmul_weights[f"/m/enc/layers.{idx}/linear1/MatMul_output_0"]
                lin2_w = matmul_weights[f"/m/enc/layers.{idx}/linear2/MatMul_output_0"]

                layer.in_proj_weight.copy_(torch.from_numpy(in_proj_w.T))
                layer.out_proj.weight.copy_(torch.from_numpy(out_proj_w.T))
                layer.linear1.weight.copy_(torch.from_numpy(lin1_w.T))
                layer.linear2.weight.copy_(torch.from_numpy(lin2_w.T))

        return model

    def expand_depth_llama_pro(self, new_num_layers: int = 6, pool_type: str | None = None) -> "KeeperModel":
        """Function-preserving depth expansion (LLaMA-Pro style): interleaves zero-init residual layers."""
        assert new_num_layers >= self.num_layers
        target_pool = pool_type or self.pool_type
        expanded = KeeperModel(
            vocab_size=self.vocab_size,
            max_tokens=self.max_tokens,
            d_model=self.d_model,
            nhead=self.nhead,
            dim_feedforward=self.dim_feedforward,
            num_layers=new_num_layers,
            num_categories=self.num_categories,
            num_levels=self.num_levels,
            dropout=self.dropout.p,
            pool_type=target_pool,
        )
        with torch.no_grad():
            expanded.tok.weight.copy_(self.tok.weight)
            expanded.pos.weight.copy_(self.pos.weight)
            expanded.norm.load_state_dict(self.norm.state_dict())
            expanded.out_norm.load_state_dict(self.out_norm.state_dict())
            expanded.head.load_state_dict(self.head.state_dict())
            if self.pool_type == "attn" and target_pool == "attn":
                expanded.pool_attn.load_state_dict(self.pool_attn.state_dict())
                expanded.pool_out.load_state_dict(self.pool_out.state_dict())

            # Place original 4 layers + zero-init copies at the top (or interleaved)
            # For 4 -> 6: [L0, L1, L2, L2_copy_zero, L3, L3_copy_zero]
            # Copying upper layers' norm/in_proj/linear1 gives instant feature alignment while zeroing residual out_proj/linear2 guarantees exact identity at step 0!
            extra = new_num_layers - self.num_layers
            if extra == 2 and self.num_layers == 4:
                plan = [(0, False), (1, False), (2, False), (2, True), (3, False), (3, True)]
            elif extra == 4 and self.num_layers == 4:
                plan = [(0, False), (0, True), (1, False), (1, True), (2, False), (2, True), (3, False), (3, True)]
            else:
                plan = [(i, False) for i in range(self.num_layers)] + [(self.num_layers - 1, True)] * extra

            for dst_idx, (src_idx, is_zero_copy) in enumerate(plan):
                expanded.layers[dst_idx].load_state_dict(copy.deepcopy(self.layers[src_idx].state_dict()))
                if is_zero_copy:
                    expanded.layers[dst_idx].zero_init_residual()

        return expanded
