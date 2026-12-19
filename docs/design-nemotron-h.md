# Design: Nemotron-H in Basalt (Nemotron 3 Super)

Not built. This is the plan for a new architecture `nemotronh` (Hugging Face `model_type: nemotron_h`), first target
NVIDIA-Nemotron-3-Super-120B-A12B, staged through Nemotron-3-Nano-30B-A3B. It follows
[adding a model](architecture/adding-a-model.md); nothing in shared code names the model.

## The model, as its release states it

Read from `config.json` of the BF16 release and from the reference code (`transformers/models/nemotron_h/modeling_nemotron_h.py`).

| | Nemotron-3-Super-120B-A12B | Nemotron-3-Nano-30B-A3B |
| --- | --- | --- |
| Layers (`hybrid_override_pattern`) | 88: 40 Mamba-2 (`M`), 40 MoE (`E`), 8 attention (`*`) | 52: 23 M, 23 E, 6 attention |
| Width, vocab | 4096, 131,072 | 2688, 131,072 |
| Mamba-2 | 128 heads x 64, state 128, 8 groups, conv kernel 4, chunk 128, FP32 state | 64 heads, same form |
| Attention | 32 query heads, 2 KV heads, head 128, no positional encoding (NoPE) | same form |
| MoE | 512 experts, top-22, one shared expert (5376), **latent**: experts work at 1024 | 128 experts, top-6, no latent |
| Experts | not gated: `down(relu2(up(x)))` | same |
| Router | sigmoid + correction bias, top-k, normalised, x5.0 (`n_group` 1) | same form |
| Drafter | one MTP layer (`*E`: attention + MoE) | none |
| Context | 262,144 | 262,144 |
| NVIDIA quantised release | mixed: experts NVFP4 (group 16), Mamba in/out FP8, 74.8 GiB | - |
| Licence | NVIDIA Open Model License | same |

One layer is one mixer with its own pre-norm: `x + mixer(norm(x))`. The Mamba-2 mixer: `in_proj` gives z, xBC and dt; xBC
goes through the causal conv (kernel 4) and SiLU; the SSD recurrence per head is `h = exp(dt A) h + dt B x^T`,
`y = C h + D x` with `dt = softplus(dt + dt_bias)`, `A = -exp(A_log)`; then a gated RMS norm in 8 groups
(`norm(y * silu(z))`, gate before the norm) and `out_proj`. The MoE layer: router on x; the experts on
`fc1_latent_proj(x)` (4096 -> 1024), their weighted sum back through `fc2_latent_proj` (1024 -> 4096), plus the shared
expert on x.

## What it opens

The same work runs every `nemotron_h` checkpoint: the mixer types and sizes come from the pattern and the config.

- Nemotron-3-Nano-30B-A3B (MoE, no latent): the first target, it fits on one 32 GB card in NVFP4.
- Nemotron-3-Super-120B-A12B: latent MoE and the MTP drafter on top.
- Nemotron-H dense (8B, 47B, 56B) and Nemotron-Nano-9B/12B-v2: pattern with `-` (a dense relu2 MLP), no experts.
- Nemotron 3 Ultra, when released as `nemotron_h`: same parts, size permitting.
- Nemotron-3.5-Super-VL (`nemotron_h_omni`): the same text model plus a vision encoder and projector, a second step.

With the Mamba-2 kernels in place, other hybrids need only their own adapter and converter:

- IBM Granite 4.0 H (`granitemoehybrid`): Mamba-2 + attention, gated MoE (h-small: 72 experts).
- Falcon-H1 (`falcon_h1`): attention and Mamba-2 side by side in one layer.
- Zamba2 (`zamba2`): Mamba-2 with shared attention blocks.
- Pure Mamba-2 (`mamba2`, e.g. Codestral Mamba 7B).

Jamba and Falcon-Mamba use Mamba-1 (a different recurrence) and are not opened by this work.

## What Basalt has already

| Need | Already there |
| --- | --- |
| 512 routed experts, experts in RAM, VRAM expert cache, peer card | `core/expert_tier`, `expert_cache`, `expert_source`, `peer_experts` (as Qwen3.8-Flash-Next, 512 experts) |
| Router: sigmoid, correction bias, normalised, scale | `kernels/router.hpp` (`RouterGate::Sigmoid`, `bias`, `weight_scale`) |
| NVFP4 group-16 expert weights, FP8 projections | `nvfp4_grouped_mma.cuh`, `window_gemm_nvfp4.cu`, `window_gemm_f8.cu`, `fp8_gemm.cu`; modelopt NVFP4 read in `tools/convert` (GLM-5.3 NVFP4 checkpoint test) |
| GQA attention, small KV head count, KV formats | `gqa_attn.cu`, pooled KV |
| A recurrent state that only moves forward, conv history | the GDN path: `gdn_prompt.cu` (chunked prompt), `gdn_window.cu` (verify window), `gdn_commit.cu` (state at the accepted length); `glm5next` KDA as a second example |
| MTP drafter, verify windows | the qwen4exp / dense MTP paths |
| Checkpoints of a running state, `pos == 0` reset | `running_state`, `running_restored`, `core/checkpoint_transfer` |
| Pack, registry, loader plan | `model_file`, `program/model_registry`, `core/loader` (`LoadPlan`) |

## What is new

### Kernels (each with a parity test against a CPU reference and the current kernel, and a microbench line)

1. **SSD prompt** (`ssd_prompt`): the chunked Mamba-2 scan on the tensor cores. Per chunk: the decayed `C B^T` product,
   masked causal, times `dt x`; the state carried across chunks in FP32; `D x` skip. Simpler than `gdn_prompt` (no delta
   rule, no inverse); the chunk length is ours to choose (the release trains with 128).
2. **SSD window** (`ssd_window`): the recurrence for a verify window of k tokens, one output per position, the state read
   and not written; **SSD commit** writes the state at the accepted length, as `gdn_window` and `gdn_commit` split it.
3. **Conv + SiLU on xBC** (width 10,240 on Super): causal conv of kernel 4 with its 3-row history, fused into the SSD
   front as the GDN front fuses its conv.
4. **Gated group RMS norm**: `rms(y * silu(z))` per group of 1024, fused into the end of the window kernel.
5. **Non-gated expert path, relu2**: the routed experts carry `[up | down]`, no gate. A new blob role in
   `experts.layout` and an up-only epilogue (`relu(u)^2`) for the NVFP4 grouped MMA and the window GEMMs, for the
   expert tier and the peer card alike.
6. **relu2** for the shared expert and the dense MLP of the dense Nemotron-H (elementwise, beside SiLU/GELU).

The latent projections (`fc1_latent_proj`, `fc2_latent_proj`) are plain dense GEMVs/GEMMs; the expert sum happens at
width 1024, before `fc2`, so the expert-sum kernel runs at the latent width.

### Model code

- `src/models/nemotronh/` and `include/basalt/models/nemotronh/`: adapter (validate, describe, `LoadedModel`, tokens,
  pre-tokenizer, tool form), `meta.hpp` (geometry from the pattern), `pack` (sections), `model` (load plan: dense and
  states on the card, experts in tiers), `session` (`decode_window`, `prefill_chunk`, `running_state`), MTP.
- Conversation state: per sequence, the Mamba states (Super: 160 MiB FP32) and conv histories (2.3 MiB), the KV of the 8
  attention layers (8 KiB a token in fp16: 2 GiB at 256K). A read at `pos == 0` restarts the Mamba states and histories.
  Checkpoints save them as device regions; resuming a conversation needs no prompt re-read.
- Registry lines (`src/models/registry_table.cpp`): `{"Nemotron-3-Super-120B-A12B", "nemotronh", "nemotron_h", 88, 4096, 512, ...}`,
  `{"Nemotron-3-Nano-30B-A3B", "nemotronh", "nemotron_h", 52, 2688, 128, ...}`, then the dense ones with 0 experts; the id
  in `BASALT_BUILTIN_MODELS`, everything under `if(BASALT_MODEL_NEMOTRONH)`, the name in `models.json` and
  `tools/check_benchmarks.py`, the feature tests in `BASALT_PLUS_FEATURE_TESTS`.
- Converter `tools/convert/checkpoint_nemotronh.py`: from the BF16 release (any of our quants) and from NVIDIA's NVFP4
  release (its NVFP4 experts and FP8 projections kept as they are, no re-quantisation). The MTP layer goes into
  `mtp/dense` and `mtp/experts`.
- Dialect `serve/models/nemotron.py`: chat template, thinking switch and tool-call form, read from the release's
  `chat_template` and tokenizer, not assumed.

## Memory on one RTX 5090 (32 GB) plus RAM

Super (sizes from the release's shapes): dense part 7.9 B parameters (FP8/NVFP4 mixed about 6 GiB, Q8_0 7.8 GiB);
routed experts 112.7 B (NVFP4 59.1 GiB, 2.95 MiB an expert). A token reads 880 experts (22 x 40 layers), 2.54 GiB if none
were cached, about twice Qwen3.8-Flash-Next's. The card holds the dense part, the states, the KV and an expert cache of
roughly 20 GiB; the rest of the experts stay in RAM. The speed depends on the cache hit rate and is not predicted here:
it is measured in phase 2.

Nano: dense 2.2 B, experts 29.4 B (NVFP4 15.4 GiB): everything on the card.

## Verification

- Every kernel: parity test (random inputs and the real geometry) against the CPU reference, microbench line.
- Model: the decode path against the reference forward of `transformers` on a few short prompts (Nano in BF16 on the
  CPU; Super layer by layer).
- Quality: there is no local BF16 vLLM for a 120B model, so the reference is the one GLM-5.3 uses: **llama.cpp over the
  same quant bytes** (llama.cpp reads `nemotron_h`; that it runs Super's latent MoE is plausible from the published
  Nemotron-3.5-Super-VL GGUFs, to be checked first), PPL per chunk and KLD with `tools/ppl_gate.py`; then
  `basalt-bench --quality` against a BF16 reference when one can be produced (a rented GPU, the person's decision).
- Drafting: MTP acceptance and greedy identity of draft on/off.
- Conversations: resume from a checkpoint equals the same conversation read in one go; a new conversation in a reused
  slot equals a fresh slot (the `pos == 0` rule).
- `docs/precision/nemotronh.md` with the measured numbers, as every model has.

## Phases

| Phase | What | Done when |
| --- | --- | --- |
| 0. Reference | llama.cpp runs Nano and Super (GGUF from the BF16 release), wikitext rows stored; the BF16 and NVFP4 releases on the NAS | reference `.kld` files for both |
| 1. Nano | kernels 1-6, adapter, converter, dialect; one card, no drafter | parity tests green; PPL/KLD within the gate against llama.cpp; chat and tools in the GUI |
| 2. Super | latent MoE, experts in RAM with the VRAM cache, MTP drafter, NVFP4 release conversion | gate green; first speed numbers at a stated power limit |
| 3. Speed | prompt chunk tuning, batching (`BatchSession`), peer card for experts, KV formats | each change an A/B with numbers |
| 4. More checkpoints | Nemotron-H dense and Nano v2; then Granite 4.0 H or another hybrid if wanted | per model: registry line, guide, precision page |

## Implementation notes

- Packs: `tools/convert/arch/nemotronh.py` (from a GGUF, any ggml types) and `tools/convert/checkpoint_nemotronh.py` (from
  Model Optimizer's NVFP4 or a BF16 checkpoint, the 3.5 VL text model included) write the same tensor names and keys:
  llama.cpp's `nemotron_h_moe` GGUF names, `meta.geometry.layer_kinds` in the release's notation. A routed expert blob is
  `[up | down]`; in NVFP4 its tail is `{s_up, s_up, s_down, 0}`, so the up rows take a gated blob's gate slot and every
  kernel reads each scale where it already does (gate rows: tail[0]; down: tail[2]).
- Tokenizer: `tokenizer.ggml.pre` is `pixtral`; the split is `program::tokenizer::pretok_tekken`
  (`include/basalt/program/cased_forms.hpp`), the o200k splitter of Inkling 2 without contractions and one digit a piece.
- Experts: the shared grouped kernels (`kernels/cuda/iq_kernels.cu`, `grouped_impl<Act>`) select the activation at
  compile time (Plain, Clamp, Softcap, Gelu, Relu2). Relu2 is the gateless expert Mistral 5 uses too, with cap 0: the up
  rows run through the gate/up stage as two halves, the activation is `relu(u)^2` into q8_1, the down stage is unchanged.
  `native_expert_gateless(L, 0)` / `native_fmt_gateless(f, 0)` set it; the flag rides in `NativeExpertLayout` and
  `NativeFmt` so the CPU pool (`kernels/cpu/native_expert.cpp`), the peer card (`core/peer_experts.cpp`) and the expert
  tier (`core/expert_tier.cpp`) follow it; the prompt path's MoE kernels (`prefill/moe_mmq.cu`, `prefill/moe_fp4.cu`)
  need the same variant.
- Model code template: `src/models/glm5next/` (one sequence, a per-sequence recurrent state reset at `pos == 0`, experts
  in the shared tier): adapter, meta, pack, model (load plan, tier), session, forward, prompt path.

## Open points

- Size of the work: as large as any earlier family port; phase 1 holds most of the new kernels.
- Downloads: BF16 Super is about 240 GB, NVFP4 75 GB, Nano BF16 about 60 GB: NAS, not E:.
- Publishing packs: the NVIDIA Open Model License allows redistribution with its terms; whether and where to publish
  is the maintainer's decision.
- Upstream: whether jesdga/basalt is porting Nemotron already is not checked yet; our port would go upstream as a pull
  request from nuspy/basalt, with the maintainer's approval.
