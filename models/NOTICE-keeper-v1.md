# SproutShield Keeper v1.0 (`keeper-v1.onnx`)

Optional experimental on-device text safety classifier (Apache 2.0), bundled alongside the default Lighthouse Keeper v0.3 + MiniLMv2 ensemble so families can opt in via the device policy (`ml_settings.ml_model = "keeper_v1"`).

## Attribution & License

Licensed under **Apache 2.0**.

- Built upon [Lighthouse Keeper](https://huggingface.co/Prosperitytech/lighthouse-keeper) by **Prosperity Technologies** (Apache 2.0) — base model architecture, weights, and `keeper.spm` SentencePiece tokenizer.
- Distilled English toxicity supervision from [MiniLMv2-toxic-jigsaw-onnx](https://huggingface.co/minuva/MiniLMv2-toxic-jigsaw-onnx) by **Minuva** (Apache 2.0).
