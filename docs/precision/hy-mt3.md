# Hy-MT3 precision

Where Hy-MT3 rounds and how its output compares. Guide: [Hy-MT3](../models/hy-mt3.md).

## Summary

- **Against Tencent's BF16 run:** the greedy continuations of 3 prompts (49, 59 and 982 prompt tokens; 23, 13 and 48 generated
  tokens) are token for token the transformers BF16 run's ([below](#against-the-bf16-checkpoint)). That is 84 tokens, not a quality figure.
- **Weights are Q8_0 throughout** (projections, experts, head); the embedding is BF16. `--experts-type` writes the routed experts in
  Q6_K, Q5_K or Q4_K ([below](#routed-experts-in-a-lower-type)).
- **Not measured:** KLD, top-1 and PPL against the BF16 reference through the quality suite. The lower expert types are measured
  against the Q8_0 pack on wikitext only.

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

## Routed experts in a lower type

`convert.py --experts-type q6_k|q5_k|q4_k` rounds each routed expert's gate, up and down rows once from the BF16 checkpoint (ggml's
reference rounding, `test_q4_k_matches_ggml_reference` for Q4_K); the dense tensors stay Q8_0. The engine reads them with the
grouped expert kernels of the same types.

Scored through the decode path (`tools/ppl_gate.py --architecture hyv3`, windows of 3 tokens) over 20 chunks of wikitext-2 (512
tokens, the second half scored, 5,100 rows) against rows this engine wrote from the Q8_0 pack. That reference is not the BF16
model: the Q8_0 pack scored against its own rows gives a KLD of 0.020 and 96.6 % top-1, so every line below carries that floor.
RTX 5090 at 600 W.

| Experts | Pack | PPL | Mean KLD | Same top-1 |
| --- | ---: | ---: | ---: | ---: |
| Q8_0 (the reference run again) | 30.0 GiB | 13.10 | 0.020 | 96.6 % |
| Q6_K | 23.6 GiB | 13.03 | 0.031 | 95.6 % |
| Q5_K | 20.1 GiB | 13.01 | 0.039 | 94.1 % |
| Q4_K | 16.8 GiB | 13.44 | 0.082 | 92.3 % |

The reference's own PPL is 13.02 (error bar 0.63 over 20 chunks); the Q6_K and Q5_K lines are inside it, Q4_K is 3.2 % above.
`basalt --tokens-file`, 1,000 prompt tokens then 128 tokens, all four packs with the experts on the card: decode 73 to 74 tokens/s for
every type; the prompt read in 1.9 to 2.1 s on the three lower types against 2.8 s on Q8_0.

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
