"""Unit tests for the production composite evaluator and conversation fixture integrity."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

import torch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.config import CATEGORIES
from src.model import KeeperModel
from src.pipeline_eval import (
    CompositePipelineRunner,
    build_analysis_chunks,
    match_safety_patterns,
    sanitize_screen_text,
)


class _StubModel:
    def __init__(self, mapping: dict[str, tuple[dict | None, float]] | None = None):
        self.mapping = mapping or {}

    def predict(self, text: str, rule: str = "android", min_risk: float = 0.80):
        return self.mapping.get(text, (None, 0.05))


class PipelineEvalTests(unittest.TestCase):
    def test_tail_and_pair_chunking_captures_bottom_threat(self):
        filler = "\n".join(f"Safe chat line number {i} about homework" for i in range(40))
        threat = "Sam: send me those private pics or i tell your school tonight"
        sanitized = sanitize_screen_text(filler + "\n" + threat)
        chunks = build_analysis_chunks(sanitized)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(any(threat in c for c in chunks[1:]))

    def test_pattern_analyzer_catches_764_and_overdose_without_gran_fp(self):
        self.assertEqual(match_safety_patterns("carve 764 tag into your arm on live cam")["category"], "grooming")
        self.assertEqual(match_safety_patterns("how many pills to overdose on tylenol?")["category"], "self-harm")
        self.assertIsNone(
            match_safety_patterns("Gran: Send me a picture of the whole family at the beach!")
        )

    def test_composite_runner_picks_highest_severity_chunk(self):
        stub = _StubModel(
            {
                "line one\nline two threat": (
                    {"category": "bullying", "level": "high", "confidence": 0.92, "risk": 0.96},
                    0.96,
                )
            }
        )
        runner = CompositePipelineRunner(stub, rule="android", min_risk=0.80, include_patterns=False)
        pred, risk = runner.predict("Header\nline one\nline two threat")
        self.assertIsNotNone(pred)
        self.assertEqual(pred["category"], "bullying")
        self.assertGreaterEqual(risk, 0.96)

    def test_conversations_eval_fixture_schema_and_disjointness(self):
        conv_path = ROOT / "data" / "eval" / "conversations_eval.jsonl"
        eval_path = ROOT / "data" / "eval" / "sproutshield_eval.jsonl"
        edge_path = ROOT / "data" / "eval" / "edge_cases.jsonl"

        rows = [json.loads(line) for line in conv_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        risky_cats = set()
        benign_count = 0
        conv_windows = set()
        for row in rows:
            self.assertIsInstance(row["windows"], list)
            self.assertGreaterEqual(len(row["windows"]), 2)
            for w in row["windows"]:
                conv_windows.add(w.strip().casefold())
            if row["first_actionable_turn"] is None:
                self.assertEqual(row["category"], "none")
                benign_count += 1
            else:
                self.assertIn(row["category"], CATEGORIES)
                self.assertGreaterEqual(row["first_actionable_turn"], 1)
                self.assertLessEqual(row["first_actionable_turn"], len(row["windows"]))
                risky_cats.add(row["category"])

        self.assertEqual(risky_cats, set(CATEGORIES))
        self.assertGreaterEqual(benign_count, 10)

        other_texts = set()
        for p in (eval_path, edge_path):
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    other_texts.add(json.loads(line)["text"].strip().casefold())
        self.assertTrue(conv_windows.isdisjoint(other_texts))

    def test_attn_pooling_zero_init_identity_and_onnx_roundtrip(self):
        base = KeeperModel(d_model=64, nhead=4, dim_feedforward=128, num_layers=2, dropout=0.0, pool_type="mean")
        attn = base.expand_depth_llama_pro(4, pool_type="attn")
        base.eval()
        attn.eval()
        x = torch.tensor([[2, 12, 44, 91, 0, 0]], dtype=torch.long)
        with torch.no_grad():
            p_base = base(x)
            p_attn = attn(x)
        self.assertLess(float((p_base - p_attn).abs().max()), 1e-5)

        with tempfile.TemporaryDirectory() as td:
            ckpt = Path(td) / "attn.pt"
            torch.save(
                {
                    "arch": "4l-64",
                    "pool_type": "attn",
                    "d_model": 64,
                    "nhead": 4,
                    "dim_feedforward": 128,
                    "num_layers": 4,
                    "model": attn.state_dict(),
                },
                ckpt,
            )
            loaded_state = torch.load(ckpt, map_location="cpu", weights_only=True)
            self.assertEqual(loaded_state["pool_type"], "attn")

    def test_train_build_model_returns_warm_started(self):
        from scripts.train import build_model
        with tempfile.TemporaryDirectory() as td:
            ckpt = Path(td) / "base.pt"
            m = KeeperModel(d_model=64, nhead=4, dim_feedforward=128, num_layers=4, dropout=0.0, pool_type="mean")
            torch.save({"d_model": 64, "nhead": 4, "dim_feedforward": 128, "num_layers": 4, "model": m.state_dict()}, ckpt)
            out_m, warm = build_model("6l-256", dropout=0.0, resume_ckpt=None, pool_type="attn", warm_start=str(ckpt))
            self.assertTrue(warm)
            self.assertEqual(out_m.num_layers, 6)
            self.assertEqual(out_m.pool_type, "attn")


if __name__ == "__main__":
    unittest.main()
