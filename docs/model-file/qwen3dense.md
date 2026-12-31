# Qwen3 pack (qwen3dense)

A Qwen3 decoder with no experts, the knowledge archives' embedding and reranking models (Qwen3-Embedding and Qwen3-Reranker). `convert.py --checkpoint
DIR` (a `model_type: qwen3` folder) writes it (tools/convert/checkpoint_qwen3dense.py); `convert.py --verify PACK --checkpoint DIR` reads it back
byte for byte. `bin/basalt-embed` runs it ([precision](../precision/qwen3-embed.md)); `basalt serve` does not take it.

- **Tensors** (section `gguf`, llama.cpp's names, `ne` `[K, rows]`): `token_embd.weight` (also the head: the models tie it) and per layer `attn_q`, `attn_k`,
  `attn_v`, `attn_output`, `ffn_gate`, `ffn_up`, `ffn_down` as BF16 as stored; `attn_norm`, `ffn_norm`, `attn_q_norm`, `attn_k_norm` and `output_norm` as F32
  (the BF16 values widened). An embedding checkpoint names its tensors without the leading `model.`, a reranker with it; the pack drops it.
- **Refused:** rope scaling, sliding windows, an attention bias, an untied head, heads other than 128 wide.
- **Meta:** `geometry` (the shape: layers, widths, heads, rope theta, norm epsilon, vocabulary), `append_token_id` (the token the tokenizer's template adds
  to a text: `<|endoftext|>` for an embedding checkpoint, none for a reranker), `gguf_kv` with the tokenizer (`gpt2` byte-level BPE, pre-tokenizer `qwen2`) and
  `checkpoint.text`: the tokenizer's normalizer is NFC, which the engine's tokenizer does not do, so the caller normalizes.
- **Tokenizer sections:** `tokenizer/vocab.json`, `merges.txt` and `token_type.json`, as the other packs'.
