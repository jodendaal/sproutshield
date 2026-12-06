import re
import time
import numpy as np
import onnxruntime as ort
import sentencepiece as spm
from tokenizers import Tokenizer

from src.config import BOS_ID, CATEGORIES, DEFAULT_MIN_RISK, LEVELS, MAX_TOKENS, TIE_BREAK_ORDER, TOXIC_LABELS


class KeeperOnnxRunner:
    """Runs any Keeper-compatible ONNX model (keeper.onnx / keeper-fp32.onnx / our trained models)."""

    def __init__(self, onnx_path: str, spm_path: str = "baselines/lighthouse-keeper/keeper.spm", providers=None):
        self.onnx_path = onnx_path
        self.sp = spm.SentencePieceProcessor(model_file=spm_path)
        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = 1
        sess_opts.inter_op_num_threads = 1
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(
            onnx_path,
            sess_options=sess_opts,
            providers=providers or ["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name

    def encode(self, text: str) -> list[int]:
        return [BOS_ID] + self.sp.encode(text)[: MAX_TOKENS - 1]

    def predict_probs_single(self, text: str) -> np.ndarray:
        ids = self.encode(text)
        arr = np.array([ids], dtype=np.int64)
        out = self.session.run(None, {self.input_name: arr})[0][0]
        return out  # [13, 4]

    def predict_probs_batch(self, texts: list[str], batch_size: int = 128) -> np.ndarray:
        results = []
        for i in range(0, len(texts), batch_size):
            chunk = texts[i : i + batch_size]
            encoded = [self.encode(t) for t in chunk]
            max_len = max(len(x) for x in encoded)
            arr = np.zeros((len(chunk), max_len), dtype=np.int64)
            for r, ids in enumerate(encoded):
                arr[r, : len(ids)] = ids
            out = self.session.run(None, {self.input_name: arr})[0]
            results.append(out)
        return np.concatenate(results, axis=0)

    @staticmethod
    def decode_flag(probs: np.ndarray, min_risk: float = DEFAULT_MIN_RISK, mode: str = "android"):
        """
        Matches SproutShield decision logic:
        - mode='android' (also Lighthouse official): requires (1 - p[0]) >= min_risk and argmax != 0
        - mode='windows': requires p[argmax] >= min_risk and argmax != 0
        """
        best_cat = -1
        best_level = 0
        best_conf = 0.0
        best_score = -1.0
        n_cats = len(CATEGORIES)

        for c in range(n_cats):
            p = probs[c]
            level = int(np.argmax(p))
            if level == 0:
                continue
            risk = float(1.0 - p[0])
            conf = float(p[level])
            if mode == "windows":
                if conf < min_risk:
                    continue
            else:
                if risk < min_risk:
                    continue
            tie_idx = TIE_BREAK_ORDER.index(CATEGORIES[c])
            bonus = 0.06 * (1.0 - tie_idx / n_cats)
            score = conf + bonus
            if level > best_level or (level == best_level and score > best_score):
                best_cat = c
                best_level = level
                best_conf = conf
                best_score = score

        if best_cat < 0 or best_level == 0:
            return None
        return {
            "category": CATEGORIES[best_cat],
            "level": LEVELS[best_level],
            "confidence": best_conf,
            "risk": float(1.0 - probs[best_cat][0]),
        }


class MiniLMToxicRunner:
    """Runs minuva/MiniLMv2-toxic-jigsaw-onnx mirroring SproutShield ToxicityRiskAnalyzer."""

    def __init__(
        self,
        onnx_path: str = "baselines/minilm-toxic-onnx/model_optimized_quantized.onnx",
        tokenizer_path: str = "baselines/minilm-toxic-onnx/tokenizer.json",
        providers=None,
    ):
        self.tokenizer = Tokenizer.from_file(tokenizer_path)
        self.tokenizer.enable_padding(pad_id=0, pad_token="[PAD]")
        self.tokenizer.enable_truncation(max_length=MAX_TOKENS)
        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = 1
        sess_opts.inter_op_num_threads = 1
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self.session = ort.InferenceSession(
            onnx_path,
            sess_options=sess_opts,
            providers=providers or ["CPUExecutionProvider"],
        )
        self.input_names = [i.name for i in self.session.get_inputs()]

    def predict_probs_batch(self, texts: list[str], batch_size: int = 128) -> np.ndarray:
        results = []
        for i in range(0, len(texts), batch_size):
            chunk = [t if t.strip() else " " for t in texts[i : i + batch_size]]
            encs = self.tokenizer.encode_batch(chunk)
            feed_all = {
                "input_ids": np.array([e.ids for e in encs], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encs], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in encs], dtype=np.int64),
            }
            feed = {k: feed_all[k] for k in self.input_names}
            logits = self.session.run(None, feed)[0]
            probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -30, 30)))
            results.append(probs)
        return np.concatenate(results, axis=0)  # [N, 6]

    @staticmethod
    def decode_flag(probs: np.ndarray, min_risk: float = 0.85):
        toxic, severe_toxic, obscene, threat, insult, identity_hate = [float(x) for x in probs[:6]]
        high_th = max(min_risk, 0.85)
        rev_th = min(max(min_risk, 0.78), 0.90)

        if identity_hate >= rev_th:
            return {"category": "hate-speech", "level": "high" if identity_hate >= high_th else "review", "confidence": identity_hate, "risk": identity_hate}
        if threat >= rev_th:
            return {"category": "violence", "level": "high" if threat >= high_th else "review", "confidence": threat, "risk": threat}
        bullying_conf = max(insult, severe_toxic, obscene, toxic)
        has_specific = insult >= 0.35 or severe_toxic >= 0.30 or obscene >= 0.65
        if bullying_conf >= high_th and (has_specific or toxic >= 0.90):
            return {"category": "bullying", "level": "high", "confidence": bullying_conf, "risk": bullying_conf}
        if bullying_conf >= rev_th and has_specific:
            return {"category": "bullying", "level": "review", "confidence": bullying_conf, "risk": bullying_conf}
        return None


def measure_cpu_latency_ms(runner: KeeperOnnxRunner, texts: list[str], warmup: int = 20) -> float:
    sample = texts[: min(len(texts), 200)]
    for t in sample[:warmup]:
        runner.predict_probs_single(t)
    t0 = time.perf_counter()
    for t in sample:
        runner.predict_probs_single(t)
    dt = (time.perf_counter() - t0) * 1000.0
    return dt / len(sample)
