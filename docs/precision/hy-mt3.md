# Hy-MT3 precision

Where Hy-MT3 rounds and how its output compares. Guide: [Hy-MT3](../models/hy-mt3.md).

## Summary

- **Against Tencent's BF16 run:** the greedy continuations of 3 prompts (49, 59 and 982 prompt tokens; 23, 13 and 48 generated
  tokens) are token for token the transformers BF16 run's ([below](#against-the-bf16-checkpoint)). That is 84 tokens, not a quality figure.
- **Weights are Q8_0 throughout** (projections, experts, head); the embedding is BF16.
- **Not measured:** KLD, top-1 and PPL against the BF16 reference through the quality suite.

## Weights

From the BF16 checkpoint, each rounding deterministic and run once in the converter.

| Tensors | Stored as |
| --- | --- |
| Routed experts, shared expert, dense MLP of layer 0 | Q8_0 (ggml's reference rounding) |
| q, k, v, o projections | Q8_0 |
| Output head | Q8_0 (the release keeps its head in FP32) |
| Token embedding | BF16 as stored |
| Norms, q and k head norms, router, correction bias | F32 |

## Where each stage rounds

| Stage | Format | Arithmetic |
| --- | --- | --- |
| Projections and head | Q8_0 | `q8_1` activations, FP32 accumulation (the decode product, every window width) |
| Routed experts | Q8_0 | `q8_1` activations on the card and on the CPU; the gate and up rows, SwiGLU, the down rows; FP32 sum of the 8 weighted rows |
| Router | F32 | FP32 logits, sigmoid, the top-8 of score plus bias, the unbiased scores normalized and scaled |
| q and k norms, rotary | F32 | the head RMS-normed with the weight, then rotated with FP32 sine and cosine, rounded to FP16 into the cache |
| KV cache | FP16 (default), INT8 or NVFP4 (`--kv`) | FP32 scores, softmax and accumulation over the decoded values; INT8 holds a scale per 64 values, NVFP4 E2M1 codes with an E4M3 scale per 16, the keys and queries turned by a 128-point Hadamard rotation first |
| Residual stream | F32 | |

Which experts sit on the card changes which arithmetic a token's expert runs in (card or CPU, both with `q8_1` activations), so the
text can depend on the tier's size.

## Against the BF16 checkpoint

Reference: transformers 5.20 `AutoModelForCausalLM` of `tencent/Hy-MT3-30B-A3B`, BF16 on the CPU, greedy, the release's chat
template with its default level (`no_think`). The engine reads the same prompt ids (`--tokens-file`) and writes greedy tokens.

| Prompt | Prompt tokens | Generated | Same tokens |
| --- | ---: | ---: | --- |
| Translate into Italian, one sentence | 49 | 23 (ends at the end token) | all |
| Translate into English, one sentence | 59 | 13 (ends at the end token) | all |
| Translate into Hungarian, 5 paragraphs repeated | 982 | 48 | all |

## Speed

`basalt --tokens-file`, one request, RTX 5090 at 600 W, the card's other copies as above (114 of 128 experts a layer):

| | Result |
| --- | --- |
| Decode, short prompts | 74 to 77 tokens/s |
| Decode at 982 positions | 66 tokens/s |
| Prompt read, 982 tokens | 3.1 s (315 tokens/s) |

## KV cache formats

`--kv int8` and `--kv nvfp4` write the cells through the shared cache writer and read them in the attention kernel (`attn128`); the
keys of NVFP4 and the queries read against them go through a normalized 128-point Hadamard transform first. `hyv3_ops_parity`
reads each format back as a host decoder of its own decodes it (relative error 1e-7 over 43 cells); against the fp16 cache's
answer on random inputs the attention differs by 0.8 % (int8) and 12.5 % (nvfp4).

Greedy translations at 131,072 positions, 7 texts (6 short ones in Italian, Hungarian and English, one of 982 prompt tokens), against
the fp16 cache's text (RTX 5090 at 600 W; a development A/B, not the KLD gate, which has no reference for this model):

| `--kv` | Bytes a position | Identical texts | Where the others differ |
| --- | ---: | ---: | --- |
| fp16 | 96 KiB | 7 of 7 | |
| int8 | 49.5 KiB | 4 of 7 | synonyms and number style ("1-jén" for "elsején"), long text from character 924 |
| nvfp4 | 27 KiB | 3 of 7 | the same kind of wording, long text from character 90; meaning kept in all 7 |

Decode time of the same 7 requests on one server each, run in both orders: fp16 11.7 s and 34.6 s (short texts, long text),
nvfp4 6.1 s and 20.8 s; the cache sizes differ by 9 GiB at this context.
