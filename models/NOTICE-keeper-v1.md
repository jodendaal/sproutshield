# SproutShield Keeper (`keeper-v1.onnx`, v1.3)

Optional on-device text safety classifier (Apache 2.0), bundled alongside the default Lighthouse Keeper v0.3 + MiniLMv2 ensemble so families can opt in via the device policy (`ml_settings.ml_model = "keeper_v1"`).

## Versioning & Notes

- **v1.3** (`4l-256` INT8 ONNX): Surgical feedback fine-tune from v1.2 using anonymized, cluster-deduplicated, de-templated real-world device feedback (`1,456` unique clusters: hard negatives + confirmed positives) mixed with `v1_2_distilled.npz` replay (`--freeze_lower_layers 2 --anchor_reg 0.04`) and monotonic global log-odds head calibration targeting `minRisk = 0.80`. Cuts held-out real-world false alerts by 24–31% while raising SproutShield 500 Windows F1 (`0.8495 -> 0.8598`).
- **v1.2** (`4l-256` INT8 ONNX): Three-way weight soup (`0.40` v1.1-stage4 + `0.35` v1.0 + `0.25` teacher-anchored replay fine-tune) with monotonic global log-odds head calibration targeting `minRisk = 0.80` for drop-in `input_ids -> probs[batch, 13, 4]` compatibility.
- Requires `weights/keeper.spm` SentencePiece tokenizer (`vocab_size = 8000`).

## Attribution & License

Licensed under **Apache 2.0**.

- Built upon [Lighthouse Keeper](https://huggingface.co/Prosperitytech/lighthouse-keeper) by **Prosperity Technologies** (Apache 2.0) — base model architecture, weights, and `keeper.spm` SentencePiece tokenizer.
- Distilled English toxicity supervision from [MiniLMv2-toxic-jigsaw-onnx](https://huggingface.co/minuva/MiniLMv2-toxic-jigsaw-onnx) by **Minuva** (Apache 2.0).
