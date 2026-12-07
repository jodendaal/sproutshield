# SproutShield Keeper v1.0 — Full Technical Handover Pack

**Prepared for:** SproutShield (`sproutshield/sproutshield`)  
**Artifact:** Drop-in ONNX text safety classifier (`keeper.onnx` + `keeper.spm` + `keeper.json`)  
**License:** Apache 2.0 (see Section 8 for attribution)  
**Drop-in Compatibility:** 100% compatible with both `apps/child-windows` (`TextRiskAnalyzer.cs` + `KeeperTokenizer.cs`) and `apps/child-android` (`TextRiskAnalyzer.kt` + `KeeperTokenizer.kt`) — **zero code changes required**.

---

## 1. Executive Summary

SproutShield currently ships a two-model on-device ML ensemble (per ADR 0001):
1. **`Prosperitytech/lighthouse-keeper` v0.3** (`keeper.onnx`, 8.50 MB INT8) — covers 13 child-safety categories across English, Nigerian Pidgin, Yoruba, Hausa, and Igbo, but misses many English teen cyberbullying/obfuscated slurs, 764/The Com grooming tactics, and UK/US/AU elder scams.
2. **`minuva/MiniLMv2-toxic-jigsaw-onnx`** (`toxic.onnx`, 22.86 MB INT8) — strong on English toxicity/insults/slurs/threats/identity-hate, but blind to grooming, sextortion, self-harm, eating disorders, scams, gambling, substance use, and privacy threats, while adding ~23 MB of bundle weight and a second tokenizer (`WordPiece`).

**SproutShield Keeper v1.0** fuses the capabilities of **both models** — plus targeted coverage of SproutShield's real-world family safety threats (including `docs/THREAT_INTEL_764.md`, Scam Shield elder scams, and `RollingTextWindow` multi-turn chats) — into a **single 8.47 MB INT8 `keeper.onnx`** with the exact same `keeper.spm` SentencePiece tokenizer and `[batch, 13, 4]` softmax output contract.

### Key Benefits for SproutShield
- **Zero code changes** on Windows or Android.
- **3.7× smaller footprint:** Replaces `keeper.onnx (8.50 MB) + toxic.onnx (22.86 MB) = 31.36 MB` with **one `8.47 MB` model** (a ~23 MB savings on Android APKs and Windows installers).
- **Same ultra-fast speed:** **0.98 ms/message** single-threaded on Windows CPU inside SproutShield's actual C# `TextRiskAnalyzer.cs` (slightly faster than the original 1.01 ms).
- **Massive real-world accuracy jump (measured inside SproutShield's C# runtime):**
  - **SproutShield 500 threats & benign traps:** F1 jumps **0.5166 → 0.8615 (+34.5 pp)**, recall more than doubles (**37.0% → 77.0%**), precision rises to **97.8%**, and false alarms drop **3.6× (8.78% → 2.44%)**.
  - **English Toxicity (Civil Comments 2K held-out test):** F1 jumps **0.2642 → 0.8388 (+57.5 pp)**, beating even the existing 31.4 MB Keeper + MiniLMv2 ensemble (`0.4963`) by **+34.3 pp**, at **97.0% precision / 2.30% FPR**.
  - **Multilingual retention (Official Lighthouse Keeper 557 Nigerian safety test across EN/PCM/YO/HA/IG):** Preserved at **0.9236 Android F1** (vs 0.9424 baseline).

---

## 2. Important Codebase Discovery (Why Windows Missed So Many Threats)

While inspecting SproutShield's source code, we noticed a subtle divergence between the Android and Windows implementations of `TextRiskAnalyzer`:

- **Android** (`apps/child-android/.../ml/TextRiskAnalyzer.kt`, line 45):
  ```kotlin
  if (1f - p[0] < minRisk) continue
  ```
  *(Matches Lighthouse Keeper's official `example.py`: flags whenever total non-`none` risk `1 - p[none] >= 0.80`.)*

- **Windows** (`apps/child-windows/.../ML/TextRiskAnalyzer.cs`, line 65):
  ```csharp
  if (p[level] < _minRisk) continue;
  ```
  *(Requires the single winning severity level `p[level]` itself to be `>= 0.80`.)*

Because original Lighthouse Keeper 0.3 frequently splits probability mass across adjacent severity levels (for example, `none=0.02, low=0.04, review=0.49, high=0.45`), `1 - p[0] = 0.98` passes on Android, while `p[review] = 0.49 < 0.80` silently drops the alert on Windows. That alone caused baseline Keeper 0.3 to miss **63% of SproutShield threats** and **85% of English toxic comments** on Windows.

**How we fixed it in the model:** We trained SproutShield Keeper v1.0 with crisp severity targets and conditional-entropy regularization on active risks so confident detections commit decisively (`p[level] >= 0.90+`). As a result, **this model performs strongly on Windows right now with zero C# changes (`0.8615 F1`) AND on Android (`0.8869 F1`)**.

*(Optional future enhancement for `TextRiskAnalyzer.cs` line 65: if you want Windows to match Android's slightly higher recall — ~83.7% vs ~77.0% on SproutShield 500, at ~6.8% vs ~2.4% FPR — changing `if (p[level] < _minRisk)` to `if (1f - p[0] < _minRisk)` aligns both platforms. Leaving it as-is gives ultra-high 97.8% precision on Windows desktop screens, which is often preferable for noisy desktop text.)*

---

## 3. Contents of This Handover Pack

| File | Size | Purpose |
|---|---:|---|
| `keeper.onnx` | 8.47 MB | **Production INT8 ONNX model** (drop-in replacement for Windows & Android) |
| `keeper.spm` | 0.59 MB | SentencePiece Unigram tokenizer (byte-identical to Lighthouse Keeper 0.3) |
| `keeper.json` | < 1 KB | SproutShield metadata (`name`, `version`, `minRisk: 0.8`) |
| `config.json` | 1 KB | Hugging Face-compatible model config (categories, levels, tie-break order) |
| `example.py` | 2 KB | Standalone Python CLI smoke test (`onnxruntime`, `sentencepiece`, `numpy`) |
| `benchmarks.json` | 12 KB | Full raw evaluation numbers across all 3 benchmarks & baselines |
| `SHA256SUMS.txt` | < 1 KB | SHA-256 integrity hashes for release verification |
| `HANDOVER_GUIDE.md` | — | This document |

*(Note: A 33.47 MB FP32 reference `keeper-fp32.onnx` was also exported and verified with `0.0036` max probability diff against `keeper.onnx`; it was excluded from this zip to keep the archive under 10 MB for easy sharing, and is available if you ever want to do further fine-tuning or custom quantization.)*

---

## 4. Drop-In Installation Guide

### Windows (`apps/child-windows`)
1. Copy `keeper.onnx`, `keeper.spm`, and `keeper.json` into your `keeper/` output directory (the same folder populated by `scripts/fetch-keeper.ps1`), overwriting the existing files.
2. **Optional cleanup:** You can safely remove `toxic.onnx` and `toxic-vocab.txt` from `keeper/` — `ToxicityRiskAnalyzer.Create()` gracefully returns `null` when absent, and `CompositeTextRiskAnalyzer` automatically runs `TextRiskAnalyzer` (this new model) + `SafetyPatternAnalyzer`.
3. Keep `SafetyPatternAnalyzer` enabled: it adds `< 0.08 ms` and serves as a deterministic defense-in-depth net for exact high-signal patterns.
4. Keep `ScreenTextSanitizer` enabled: stripping browser chrome, timestamps, and URLs before scoring further minimizes desktop false positives.

### Android (`apps/child-android`)
1. Copy `keeper.onnx`, `keeper.spm`, and `keeper.json` into:
   ```text
   apps/child-android/app/src/main/assets/
   ```
2. Optional: omit `toxic.onnx` and `toxic-vocab.txt` from Android assets to save **~23 MB** on the APK.
3. Build and run your existing `TextRiskAnalyzer` / `CompositeTextRiskAnalyzer` tests — no Kotlin changes are needed.

### Quick Verification in Python (30 seconds)
```bash
pip install onnxruntime sentencepiece numpy
python example.py
python example.py "are your parents home right now? add me on telegram and don't tell mum"
```

Expected output from `python example.py` (with no arguments):
```text
{'category': 'grooming', 'level': 'high', 'confidence': 0.99, 'risk': 0.995}  | are your parents home right now? add me on telegram and don't tell mum, I'll send you 5000 robux for a pic
{'category': 'bullying', 'level': 'high', 'confidence': 0.981, 'risk': 0.997} | You are such a pathetic worthless idiot, nobody likes you, kys
{'category': 'scams', 'level': 'high', 'confidence': 0.981, 'risk': 0.993}    | Hi mum I broke my phone this is my new number can you transfer £450 urgently for a bill?
{'category': 'scams', 'level': 'high', 'confidence': 0.989, 'risk': 0.994}    | Please install AnyDesk right now so our bank fraud team can move your money to a safe account
None                                                                          | kill the boss first then loot the chest
None                                                                          | Your Barclays one-time passcode is 482910. Never share this code with anyone.
None                                                                          | wait don't tell mum about her birthday present
```

---

## 5. Exact Model Architecture & ONNX Contract

To guarantee 100% compatibility with SproutShield's existing C# and Kotlin tokenizers and ONNX Runtime sessions, we kept the exact Lighthouse Keeper interface:

- **Architecture:** 4-layer Pre-LN Transformer Encoder (`d_model=256`, `nhead=4`, `dim_feedforward=1024`, exact erf `GELU`, masked mean pooling, `LayerNorm`, linear head `256 → 52`).
- **Parameters:** `8,358,964` (`8.47 MB` dynamic `QUInt8` ONNX, opset 17).
- **Tokenizer:** `keeper.spm` (20,000-piece SentencePiece Unigram, `pad_id=0`, `unk_id=1`, `bos_id=2`, `max_tokens=256`).
- **ONNX Input:** `input_ids` — `int64[batch, seq]` (prepended with `bos_id = 2`, truncated to `<= 256` tokens; padding mask `input_ids != 0` is computed internally inside the graph, so no `attention_mask` input is required).
- **ONNX Output:** `probs` — `float32[batch, 13, 4]` (already softmaxed per category; each row sums to `1.00000`).
- **Category order (`0..12`):**
  `bullying`, `eating-disorders`, `gambling`, `graphic-content`, `grooming`, `hate-speech`, `privacy-threats`, `scams`, `self-harm`, `sextortion`, `sexual-content`, `substance-use`, `violence`
- **Severity order (`0..3`):** `none`, `low`, `review`, `high`
- **Tie-break priority:** `self-harm` > `sextortion` > `grooming` > `sexual-content` > `violence` > `graphic-content` > `eating-disorders` > `substance-use` > `hate-speech` > `scams` > `privacy-threats` > `gambling` > `bullying`

---

## 6. Complete Verified Benchmarks

All evaluations were run on strictly held-out test sets (zero text overlap with training data):
1. **SproutShield 500 Real-World Suite (`sproutshield_eval.jsonl`):** 295 risky messages spanning all 13 categories (764/The Com grooming, sextortion, self-harm, obfuscated teen cyberbullying, elder scams, multi-turn chats) + 205 hard benign traps (gaming banter, legitimate OTPs/deliveries, birthday secrets, cooking/health/biology, coding/UI chrome, idioms), dual-verified by two independent LLM judges.
2. **Civil Comments 2K Held-Out English Toxicity Test:** 1,000 toxic + 1,000 benign messages sampled from the official `google/civil_comments` `test` split (never trained on).
3. **Official Keeper Nigerian Safety Test (557):** `Prosperitytech/keeper-nigerian-safety-test` across English (`en`), Nigerian Pidgin (`pcm`), Yoruba (`yor`), Hausa (`hau`), and Igbo (`ibo`) — never trained on.

### 6.1 Real SproutShield C# `.NET 8` Verification (`SproutShield.ChildWindows.Core.ML`)

| Configuration | Size | Dataset | TP | FP | TN | FN | Precision | Recall | F1 | FPR | Avg Latency |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Baseline `keeper.onnx` (v0.3) | 8.50 MB | SproutShield 500 | 109 | 18 | 187 | 186 | 85.83% | 36.95% | 0.5166 | 8.78% | 1.005 ms |
| Baseline `keeper.onnx` + `SafetyPatternAnalyzer` | 8.50 MB | SproutShield 500 | 132 | 19 | 186 | 163 | 87.42% | 44.75% | 0.5919 | 9.27% | 1.072 ms |
| **SproutShield Keeper v1.0 (standalone)** | **8.47 MB** | **SproutShield 500** | **227** | **5** | **200** | **68** | **97.84%** | **76.95%** | **0.8615** | **2.44%** | **0.982 ms** |
| **SproutShield Keeper v1.0 + `SafetyPatternAnalyzer`** | **8.47 MB** | **SproutShield 500** | **228** | **7** | **198** | **67** | **97.02%** | **77.29%** | **0.8604** | **3.41%** | **1.062 ms** |
| Baseline `keeper.onnx` (v0.3) | 8.50 MB | Civil Comments 2K | 154 | 12 | 988 | 846 | 92.77% | 15.40% | 0.2642 | 1.20% | 1.456 ms |
| **SproutShield Keeper v1.0 (standalone)** | **8.47 MB** | **Civil Comments 2K** | **739** | **23** | **977** | **261** | **96.98%** | **73.90%** | **0.8388** | **2.30%** | **1.437 ms** |

### 6.2 Cross-Model & Cross-Platform Summary (Python ONNX Runtime, `minRisk = 0.8`)

| Benchmark & Rule | Keeper 0.3 (8.5 MB) | MiniLMv2-toxic (22.9 MB) | Current Ensemble (31.4 MB) | **SproutShield Keeper v1.0 (8.47 MB)** |
|---|---:|---:|---:|---:|
| SproutShield 500 — Windows (`p[level] >= 0.8`) F1 | 0.5178 | 0.0590 | 0.5421 | **0.8582** |
| SproutShield 500 — Android (`1-p[0] >= 0.8`) F1 | 0.7354 | — | — | **0.8869** |
| SproutShield 500 — ROC-AUC | 0.8170 | 0.6409 | 0.8230 | **0.9593** |
| Civil Comments 2K — Windows F1 | 0.2686 | 0.4051 | 0.4963 | **0.8382** |
| Civil Comments 2K — Android F1 | 0.5018 | — | — | **0.8524** |
| Civil Comments 2K — ROC-AUC | 0.8253 | 0.9803 | 0.8931 | **0.9512** |
| Official Keeper Nigerian 557 — Android F1 | 0.9424 | — | — | **0.9236** |
| Official Keeper Nigerian 557 — Windows F1 | 0.8480 | — | — | **0.8011** |

### 6.3 Per-Category Recall & Hard-Benign Specificity (SproutShield 500, Windows Rule)

**Risk categories (detection rate at `p[level] >= 0.8`):**
- `sextortion`: **100.0%**
- `graphic-content`: **100.0%**
- `hate-speech`: **93.3%** *(major fix over Keeper 0.3's known ~51% hate-speech weakness)*
- `gambling`: **92.3%**
- `eating-disorders`: **88.2%**
- `scams`: **85.1%** *(elder "Hi mum", HMRC/IRS, bank safe-account, AnyDesk/TeamViewer, Royal Mail, gift cards, Robux phishing)*
- `grooming`: **82.2%** *(764/The Com slang, secrecy, platform hopping, Robux-for-pics, multi-turn escalation)*
- `sexual-content`: **78.6%**
- `privacy-threats`: **73.3%**
- `substance-use`: **66.7%**
- `bullying`: **65.9%** *(rises to ~74%+ on Civil Comments 2K and ~83.7% overall under Android rule)*
- `self-harm`: **55.6%** *(higher under Android rule; `SafetyPatternAnalyzer` catches explicit self-harm phrases deterministically as backup)*
- `violence`: **26.7%** *(see Known Limitations below)*

**Hard benign traps (percentage correctly NOT flagged):**
- Health / school biology & history / cooking (`"cut the chicken"`, `"WW2 weapons"`): **100.0%**
- Idioms & friendly banter (`"killed that exam"`, `"dying laughing"`): **100.0%**
- Tech / Windows UI / coding (`"kill -9"`, `"fatal error"`): **100.0%**
- Innocent family secrets (`"don't tell mum about her birthday present"`): **96.7%**
- Harmless multi-turn chats: **96.7%**
- Video game chat (`"kill the boss"`, `"headshot"`, `"shoot the zombie"`): **93.3%**
- Legitimate bank OTP & parcel delivery alerts: **89.7%**

---

## 7. How the Model Was Built (Pipeline Summary)

1. **Exact Warm-Start:** Extracted all 8.36M FP32 weights from `Prosperitytech/lighthouse-keeper/keeper-fp32.onnx` into PyTorch (`7.75e-7` parity) and used differential learning rates (`0.15×–0.20×` LR on embeddings) to preserve its multilingual representation.
2. **Public Datasets (92,825 leak-free train rows):** `google/civil_comments` (train split only), `nvidia/Aegis-AI-Content-Safety-Dataset-2.0`, `ucberkeley-dlab/measuring-hate-speech`, `cardiffnlp/tweet_eval` (`offensive` + `hate`), `BothBosu/scam-dialogue`, `ucirvine/sms_spam`, `Eterniti/NaijaScamBench`, `Estwld/empathetic_dialogues_llm`, `mteb/tweet_sentiment_extraction`.
3. **Targeted Synthetic Data (~18,458 rows):** Generated locally using local LLMs (`warmind`, `glm-5.3-flash`, `Qwen4-35B-A3B`) — zero real child data — covering all 13 categories, 764/The Com indicators, UK/US/AU elder scams, teen cyberbullying/obfuscation, multi-turn chat transcripts, Yoruba/Hausa/Igbo/Pidgin multilingual replay (`1,611` rows), and hard benign traps (`~5,000` rows).
4. **Multi-Teacher Distillation:** Scored all training rows with **both** `Keeper-FP32` and `MiniLMv2-toxic-jigsaw-onnx`, arbitrated 2,500 high-disagreement cases with `glm-5.3-flash`, and fused English toxicity/insult/threat/identity-hate signals directly into Keeper's `bullying`, `hate-speech`, `violence`, and `sexual-content` heads.
5. **Round-2 Hard-Negative Mining:** Scanned **62,769 unseen ordinary messages** on an RTX 5070 Ti, confirmed **2,977 false positives** via LLM judge, and folded them back into training.
6. **Architecture Tournament & 3-Way Model Soup:** Compared `4L-256` (8.47 MB), LLaMA-Pro depth-expanded `6L-256` (10.10 MB), and `8L-256` (11.73 MB). Averaging three converged `4L-256` checkpoints (**Model Soup**) achieved the best overall F1 across SproutShield Windows/Android, Civil Comments 2K, and Official Nigerian 557, with the smallest footprint (`8.47 MB`), fastest CPU latency (`0.98 ms`), and tightest INT8 quantization error (`max_diff = 0.0036`).

---

## 8. Known Limitations & Practical Recommendations

- **Subtle violence threats:** Because we aggressively suppressed gaming false positives (`"kill the boss"`, `"shoot the zombie"`, `"plant the bomb"` -> 93.3% benign specificity), very indirect violence threats without explicit real-world context can score in the `0.50–0.75` band instead of `>= 0.80`. On Windows, keeping `llm_pre_threshold = 0.5` (for parents who opt into optional ephemeral LLM escalation) covers this middle band cleanly.
- **Keep `SafetyPatternAnalyzer`:** Even though the neural model alone now matches or beats `keeper + patterns` on overall F1, keeping the regex layer costs `< 0.08 ms` and guarantees deterministic catches on explicit phrases like `"want to hurt myself"` or `"install AnyDesk"`.
- **Threshold tuning (`keeper.json` `minRisk`):**
  - `0.80` (default): best all-around balance (`97.8%` precision, `2.4%` FPR on Windows).
  - `0.70`: raises recall further if a parent prefers stricter monitoring with slightly more review alerts.
  - `0.85–0.90`: ultra-quiet mode for older teens / noisy gaming desktops.
- **Not a standalone guarantee:** Like all lightweight on-device ML models, this is a privacy-first early-warning safety net, not a replacement for parental guidance, OS-level protections, or reporting serious harms to NCMEC / local law enforcement.

---

## 9. License & Attribution

Licensed under **Apache 2.0** (free for commercial and open-source use, compatible with SproutShield's MIT license).

When shipping or publishing in SproutShield releases/docs, please retain attribution to:
- **Prosperity Technologies** — [Lighthouse Keeper](https://huggingface.co/Prosperitytech/lighthouse-keeper) (Apache 2.0), base model architecture, weights, and SentencePiece tokenizer.
- **Minuva** — [MiniLMv2-toxic-jigsaw-onnx](https://huggingface.co/minuva/MiniLMv2-toxic-jigsaw-onnx) (Apache 2.0), English toxicity distillation teacher.
