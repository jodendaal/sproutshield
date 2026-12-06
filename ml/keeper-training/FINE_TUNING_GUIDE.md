# SproutShield Keeper v1.0 — Developer & Fine-Tuning Guide

This pack contains the **FP32 weights** (both PyTorch `.pt` and FP32 `.onnx`), the **INT8 drop-in ONNX**, and the **complete training, dataset-building, distillation, hard-negative mining, export, and C# verification pipeline** so you can tune SproutShield Keeper further on your own machine or custom datasets.

---

## 1. Contents of This Pack

```text
sproutshield-keeper-v1.0-dev-pack/
├── weights/
│   ├── sproutshield_keeper_v1_fp32.pt   # PyTorch FP32 checkpoint (4L-256 Soup3, ready for --resume_ckpt)
│   ├── keeper-fp32.onnx                 # FP32 ONNX export (31.9 MB)
│   ├── keeper.onnx                      # Production INT8 ONNX (8.1 MB, max diff 0.0036 vs FP32)
│   ├── keeper.spm                       # Exact SentencePiece tokenizer (20k vocab)
│   ├── keeper.json                      # SproutShield metadata (minRisk: 0.8)
│   └── config.json                      # Model config (13 categories, 4 levels, tie-break order)
├── src/
│   ├── config.py                        # Categories, levels, tie-break order, tokenizer constants
│   ├── model.py                         # Exact PyTorch KeeperModel + from_keeper_onnx() + expand_depth_llama_pro()
│   ├── baselines.py                     # KeeperOnnxRunner & MiniLMToxicRunner (matching Android + Windows rules)
│   ├── eval_suite.py                    # 3-benchmark evaluator (Official 557, SproutShield 500, Civil Comments 2K)
│   └── lan_llm.py                       # Async OpenAI-compatible client (env-configured: Ollama/vLLM/LiteLLM)
├── scripts/
│   ├── build_eval_suite.py              # Builds dual-verified held-out SproutShield 500 + Civil 2K test sets
│   ├── prepare_public_data.py           # Downloads & deduplicates ~92.8k leak-free public rows
│   ├── generate_synthetic_data.py       # Synthetic 13-category + 764 + elder-scam + hard-benign generator
│   ├── generate_r2_boost.py             # Targeted English boost + Nigerian multilingual replay generator
│   ├── generate_r2_missing.py           # Companion multilingual/gambling/OTP generator
│   ├── distill_label.py                 # Round-1 multi-teacher distillation (Keeper-FP32 + MiniLMv2 + LLM judge)
│   ├── build_r2_dataset.py              # Round-2 crisp dual-platform distillation dataset builder
│   ├── mine_hard_negatives.py           # GPU scan over unseen ordinary text + LLM false-positive verifier
│   ├── train.py                         # PyTorch bf16 trainer (EMA, differential LR, conditional-entropy reg)
│   ├── soup_and_export.py               # Multi-checkpoint weight averaging (Model Soup) + ONNX FP32/INT8 export
│   └── export_onnx.py                   # Standalone PyTorch .pt -> FP32 ONNX + dynamic QUInt8 ONNX exporter
├── data/eval/
│   └── sproutshield_eval.jsonl          # 500 dual-LLM-verified held-out SproutShield evaluation cases
├── verify_csharp/
│   ├── VerifySproutShield.csproj        # .NET 8 harness referencing SproutShield.ChildWindows.Core
│   └── Program.cs                       # Runs real C# TextRiskAnalyzer / CompositeTextRiskAnalyzer on JSONL
├── results/
│   ├── baselines.json                   # Original Keeper 0.3, MiniLMv2, and 2-model ensemble baselines
│   └── final_benchmarks.json            # Full v1.0 vs baseline comparison JSON
├── requirements.txt
├── HANDOVER_GUIDE.md                    # Full deployment guide & benchmark tables
└── FINE_TUNING_GUIDE.md                 # This file
```

---

## 2. Quick Setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate  |  Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

### GPU / Accelerator Auto-Selection (NVIDIA, AMD, Apple Silicon, CPU)
All training and scoring scripts auto-select the best accelerator via `src/device.py` (`CUDA / AMD ROCm → Windows DirectML → Apple MPS → CPU`), or you can override with `--device <name>` or `KEEPER_DEVICE=<name>`:

- **AMD GPU on Windows:** `pip install torch-directml` (auto-detected as `directml`).
- **AMD GPU on Linux / WSL2 Ubuntu:** Install PyTorch with ROCm (`pip install torch --index-url https://download.pytorch.org/whl/rocm6.2`; auto-detected as `rocm`).
- **NVIDIA GPU (Windows / Linux / WSL2):** Install PyTorch with CUDA (`pip install torch --index-url https://download.pytorch.org/whl/cu124`; auto-detected as `cuda`).
- **Apple Silicon Mac:** Standard PyTorch (`mps` auto-detected).
- **CPU only:** Works out of the box for small fine-tunes and ONNX export.

If you want to run the baseline teachers (`Keeper-FP32` and `MiniLMv2-toxic-jigsaw-onnx`) for distillation or benchmarking, download them once into `baselines/`:
```bash
python -c "
from huggingface_hub import snapshot_download
snapshot_download('Prosperitytech/lighthouse-keeper', local_dir='baselines/lighthouse-keeper')
snapshot_download('minuva/MiniLMv2-toxic-jigsaw-onnx', local_dir='baselines/minilm-toxic-onnx')
"
```

### Configuring Your OpenAI-Compatible LLM (for synthetic data / LLM judging)
`src/lan_llm.py` reads standard environment variables so you can point it at **Ollama**, **LiteLLM**, **vLLM**, or any OpenAI-compatible server:
```bash
export LLM_BASE_URL="http://localhost:11434/v1"
export LLM_PRIMARY_MODEL="your-generator-model"
export LLM_JUDGE_MODEL="your-judge-model"
export LLM_SECONDARY_BASE_URL="http://localhost:11434/v1"
export LLM_SECONDARY_MODEL="your-second-model"
export LLM_API_KEY="optional-bearer-token"
```

---

## 3. Fast Recipe: Fine-Tuning Directly from `sproutshield_keeper_v1_fp32.pt`

If you want to fix specific casual-chat false positives (e.g., short SMS texts like `"U guys never invite me anywhere :("` misfiring as `sexual-content`) or add your own custom examples **without rebuilding the whole 116k dataset from scratch**:

### Option A: Quick Fine-Tune on Your Own Casual-Chat / Hard-Negative Set
1. Build a small `.npz` with your extra benign casual SMS/chat rows (and a replay slice of risky rows so recall doesn't drift), using the exact schema expected by `scripts/train.py`:
   - `flat_ids`: `int32` 1D array of concatenated `[2] + sp.encode(text)[:255]` sequences
   - `offsets`: `int64` 1D array of length `N + 1` (`offsets[0] = 0`, `offsets[i+1] = offsets[i] + len(seq_i)`)
   - `targets`: `float32` array `[N, 13, 4]` (each row sums to `1.0`; benign = `[0.985, 0.010, 0.003, 0.002]` for all 13 categories)
   - `weights`: `float32` array `[N]` (e.g., `2.5`–`4.0` for confirmed casual-chat false positives)
   - `n_val`: `int64` `[1]` (number of leading rows reserved for validation)
2. Resume from `weights/sproutshield_keeper_v1_fp32.pt` with a gentle LR (`5e-5` to `1e-4`, `2–4` epochs):
   ```bash
   PYTHONPATH=. python scripts/train.py \
     --arch 4l-256 \
     --resume_ckpt weights/sproutshield_keeper_v1_fp32.pt \
     --dataset data/processed/distill_r2.npz \
     --extra_npz data/processed/my_casual_sms_negatives.npz \
     --extra_repeat 4 \
     --out_dir checkpoints/v1_1_tuned \
     --epochs 3 \
     --lr 8e-5 \
     --emb_lr_mult 0.15 \
     --pos_cat_boost 3.0 \
     --entropy_reg 0.03
   ```
   *Tip for cutting casual-chat false alarms:* Lowering `--pos_cat_boost` from `4.5` to `2.5–3.0` and adding ~5,000–15,000 short casual SMS / teen chat benign examples (including emotional/sad/friendly texts like `"U guys never invite me anywhere :("`, `"miss u"`, `"u up?"`, `"come over"`, SMS ham, DailyDialog turns) specifically suppresses `sexual-content` and `grooming` false positives while keeping high threat recall.

3. Export to FP32 + INT8 ONNX:
   ```bash
   PYTHONPATH=. python scripts/export_onnx.py \
     --ckpt checkpoints/v1_1_tuned/best.pt \
     --out_fp32 exports/keeper_v1_1_fp32.onnx \
     --out_int8 exports/keeper_v1_1_int8.onnx
   ```
   *(Optional: pass `--temperature 1.1` to slightly soften over-confident edge predictions, or `--temperature 0.9` to sharpen. Temperature is folded straight into `head.weight` and `head.bias` with zero extra ONNX ops.)*

4. Benchmark immediately:
   ```bash
   PYTHONPATH=. python src/eval_suite.py exports/keeper_v1_1_int8.onnx "Keeper v1.1 (INT8)"
   ```

---

## 4. Full From-Scratch Reproduction Pipeline

### Validation and model selection

Run these commands from the training directory using its Python environment:

```text
python -m scripts.repair_split data/processed/v1_1_dataset.npz data/processed/v1_1_clean_split.npz
python -m scripts.matched_benchmark --budget 0.01 --out results/matched_sms_budget.json
python -m scripts.matched_benchmark --match-baseline --out results/matched_baseline_budget.json
python -m unittest discover -s tests
```

Use the repaired NPZ as `--dataset` for a legacy fine-tune. Repair preserves the original training rows; it removes validation inputs seen in training and repeated validation inputs. It cannot recover conversation IDs that an old NPZ never stored. For new runs, rebuild with `build_v1_1_dataset.py`: grouped dialogue windows and curated template families stay on one side, validation is unique after model tokenization/truncation, and multilingual replay is repeated only in training. `train.py` checks the final validation boundary, including extra training examples.

The matched benchmark uses unique SMS ham inputs from the local `.ml-benchmark/cases.jsonl` fixture as a benign **proxy**, excluding inputs from the supplied development NPZ and test suite. Each model/platform independently gets the lowest float32 threshold meeting the chosen empirical budget (ties may yield fewer alerts). The threshold is then frozen for the separate 500-case test. The budget is per message, not per family or conversation. It is not a release target. Historical exposure to these sources by teacher or baseline models is not ruled out.

Use `--match-baseline` instead of `--budget` to hold v1.0 at 0.80 and give the candidate the same calibration alert allowance on each platform. Test false-alert counts can still differ: benign SMS and benign on-screen text are different populations.

For conversation evaluation, pass `--conversations <local-reviewed.jsonl>`. Use consented, de-identified or independently authored and human-reviewed scenarios; do not export private chats to a remote judge. One JSON object per independent conversation: `windows` contains the ordered text inputs as seen by the device classifier; `category` is the expected risk; `first_actionable_turn` is the 1-based first window warranting an alert. For benign conversations use `"category":"none","first_actionable_turn":null`. Include benign near-misses and disclosures as well as direct approaches. The report counts false alerts once per benign conversation, distinguishes early alerts from detection after onset, and reports misses alongside delay. This replays model inputs, not the app's capture, notification, or latency behavior. Keep a final reviewed set separate from development; choose recall floors and alert budgets **before** inspecting it.

Store local conversation and feedback JSONL files under `data/private/`, not alongside the tracked evaluation fixtures. Git ignores this directory; it is not encryption or access control.

### Manual-test candidates

**To reproduce the manual-test candidates without rebuilding the datasets**, run these independent experiments from the training directory (the priority-head run needs the repaired NPZ described above):

```text
python -m scripts.soup_and_export --ckpts weights/sproutshield_keeper_v1_fp32.pt weights/sproutshield_keeper_v1_1_fp32.pt --out_ckpt checkpoints/v1_manual_blend/best.pt --out_fp32 exports/manual_blend_fp32.onnx --out_int8 exports/manual_blend_int8.onnx
python -m scripts.tune_priority_head --out checkpoints/v1_manual_priority/best.pt
python -m scripts.export_onnx --ckpt checkpoints/v1_manual_priority/best.pt --out_fp32 exports/manual_priority_fp32.onnx --out_int8 exports/manual_priority_int8.onnx
```

The blend averages the two related checkpoints before quantization. The head experiment freezes the encoder and all other output rows, fits on unique training inputs, and selects a step on validation category-balanced loss, not the benchmark. The tuner refuses to overwrite its checkpoint. Neither experiment modifies the bundled model. Evaluate each INT8 export with `scripts.ab_benchmark --offline` and `scripts.matched_benchmark --match-baseline` (invoke with `python -m`, passing `--candidate`, `--baseline ../../models/keeper-v1.onnx`, and a distinct `--out` report path).

For a manual A/B, keep the installed tokenizer, preprocessing and threshold unchanged; substitute only the ONNX in an isolated test build. Record the predicted category and level, not just whether anything fired. Check benign messaging and gameplay alongside scams, grooming, and sextortion. At 0.80 the blend improved scam/grooming category counts without improving sextortion; the priority-head experiment caught more risky cases but confused more sextortion with grooming. Neither is a production upgrade established by this benchmark.

### Rebuild from source data

```bash
# 1. Prepare ~92.8k leak-free public rows
PYTHONPATH=. python scripts/prepare_public_data.py

# 2. Generate synthetic safety, 764, elder-scam, multilingual replay, and hard benign rows
PYTHONPATH=. python scripts/generate_synthetic_data.py
PYTHONPATH=. python scripts/generate_r2_boost.py
PYTHONPATH=. python scripts/generate_r2_missing.py

# 3. Build multi-teacher distilled dataset (Keeper-FP32 + MiniLMv2 + crisp calibration)
PYTHONPATH=. python scripts/build_r2_dataset.py

# 4. (Optional) Mine hard negatives on unseen ordinary text & casual SMS
PYTHONPATH=. python scripts/mine_hard_negatives.py \
  --ckpt weights/sproutshield_keeper_v1_fp32.pt \
  --out_npz data/processed/hard_negatives.npz \
  --scan_count 60000

# 5. Train 2+ seeds and weight-average (Model Soup) for better generalization & lower INT8 quant error
PYTHONPATH=. python scripts/train.py --arch 4l-256 --dataset data/processed/distill_r2.npz --extra_npz data/processed/hard_negatives.npz --out_dir checkpoints/s1 --seed 42
PYTHONPATH=. python scripts/train.py --arch 4l-256 --dataset data/processed/distill_r2.npz --extra_npz data/processed/hard_negatives.npz --out_dir checkpoints/s2 --seed 1337
PYTHONPATH=. python scripts/soup_and_export.py \
  --ckpts checkpoints/s1/best.pt checkpoints/s2/best.pt \
  --out_ckpt checkpoints/soup/best.pt \
  --out_fp32 exports/keeper-fp32.onnx \
  --out_int8 exports/keeper.onnx
```

## 5. Loading Directly from `keeper-fp32.onnx` (No `.pt` Required)

`src/model.py` includes `KeeperModel.from_keeper_onnx(path)`, which reconstructs the exact PyTorch module from any 4-layer `keeper-fp32.onnx` (to `~2e-7` parity):
```python
from src.model import KeeperModel
model = KeeperModel.from_keeper_onnx("weights/keeper-fp32.onnx")
```
You can also experiment with function-preserving depth expansion (`model.expand_depth_llama_pro(6)`) if you want a 6-layer (~10.1 MB INT8) variant.

---

## 6. Reproducing Keeper v1.1 & Iterating with Debug Log Feedback

1. **Build the v1.1 leak-free dataset (53.4k rows, PAN12 + SuicideWatch + DailyDialog/EmpatheticDialogues/PersonaChat hard negatives + 764/Com & bank-PIN slices):**
   ```bash
   PYTHONPATH=. python scripts/build_v1_1_dataset.py
   ```
2. **Convert exported Windows Debug Log feedback (`feedback.jsonl`) into `--extra_npz`:**
   ```bash
   PYTHONPATH=. python scripts/feedback_to_npz.py \
     --input "$LOCALAPPDATA/SproutShield/child-windows/feedback.jsonl" \
     --out data/processed/user_feedback.npz
   ```
3. **Fine-tune from v1.1 FP32 (`weights/sproutshield_keeper_v1_1_fp32.pt`) and export:**
   > **Windows DirectML note:** Pass `--dropout 0.0` when training on `torch-directml` to avoid a known DirectML dropout-backward divergence bug.
   ```bash
   PYTHONPATH=. python scripts/train.py \
     --arch 4l-256 \
     --resume_ckpt weights/sproutshield_keeper_v1_1_fp32.pt \
     --dataset data/processed/v1_1_dataset.npz \
     --extra_npz data/processed/user_feedback.npz \
     --extra_repeat 4 \
     --out_dir checkpoints/v1_2 \
     --epochs 3 --lr 3e-5 --emb_lr_mult 0.06 --pos_cat_boost 3.4 --dropout 0.0

   PYTHONPATH=. python scripts/export_onnx.py \
     --ckpt checkpoints/v1_2/best.pt \
     --out_fp32 exports/keeper_v1_2_fp32.onnx \
     --out_int8 exports/keeper_v1_2_int8.onnx
   ```
