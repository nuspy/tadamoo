# Qwen3 embedding and reranking (Basalt engine)

What `bin/basalt-embed` computes for the knowledge archives' models (Qwen3-Embedding and Qwen3-Reranker, 0.6B and 4B) and how it compares with the
Python worker that runs the same checkpoints (`transformers`, bf16). Guide: [semantic search](../rag-embeddings.md#the-basalt-engine-as-the-runner).
Pack: [model file](../model-file/qwen3dense.md).

- **Weights:** the checkpoint's BF16 as stored (the norms widened to F32); the head is the tied embedding. Nothing is quantized.
- **Activations:** fp32 values that the code rounds to bf16 where the reference's bf16 tensors are rounded: after the embedding gather, the two-step RMSNorm
  (`bf16(bf16(x * rsqrt(mean(x^2) + eps)) * w)`), every projection's output, the q/k head norms, cos and sin, each product and the sum of the rotation, the
  attention's output, the SwiGLU's two roundings, and the residual add. Every product runs on cuBLAS bf16 with fp32 accumulation.
- **Attention:** causal over each sequence on its own, grouped-query, the softmax and the sums in fp32, one block per (token, head); no padding is
  computed (the reference left-pads, and rotary positions are relative, so the results agree).
- **Pooling:** the embedding is the last token's final-norm state (the tokenizer appends `<|endoftext|>`), L2-normalized, cut to `dim` and normalized again on
  request, returned as float16. The reranker takes the head rows of `no` and `yes` at the last token, rounded to bf16 as the reference's logits are, and
  scores `exp(log_softmax([no, yes])[1])`.
- **Against the reference** (`tests/live/embed_parity.py`, the worker of `tadamoo/rag/embed_worker.py` on the same texts, RTX 5090 at 600 W):

| Model | Passages: cosine to the reference (min / mean) | Questions: cosine min | Reranker: largest score difference |
|---|---|---|---|
| 0.6B | 0.99973 / 0.99981 | 0.99974 | 0.0014 |
| 4B | 0.99967 / 0.99982 | 0.99981 | 0.0039 |

  The best passage of every question is the same; the whole order of the passages differs among near ties.
- **Speed:** 12 passages (one of them 900 tokens) take 0.25 s on the 0.6B and 0.28 s on the 4B in the engine, against 17 s and 8.4 s for the Python worker's
  first call. The attention takes 9.6 ms a layer for eight sequences of 1,000 tokens (`embed_ops_parity`).
