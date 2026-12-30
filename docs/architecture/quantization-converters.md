# Converters that keep the source quantization

Rule: a converter writes every weight in the quantization the source holds. It never rounds a quantized source to another
format (MXFP8, BF16 or any 8-bit), and where the engine has no kernel for a source format it stops with an error naming
the tensor and the format; it does not convert silently. A format change happens only when the person asks for it
(`--requant FORMAT`) and the pack records it.

## What is there today

| Source | Path | Keeps the format? |
| --- | --- | --- |
| DeepSeek-V4.1, Mistral 5, GLM-5 NVFP4, Qwen NVFP4, Muse Meta NVFP4 | `checkpoint_*.py` | yes, the released codes and scales are copied (each has a `verify_*` that reads the pack back against the source) |
| Inkling 2 GGUF (`inkling2_gguf.py`) | passthrough jobs for NVFP4 experts | partly: the mixed types of a GGUF (IQ, Q2_0, K quants) are listed, not all are kept |
| Qwen4 / Flash-Next GGUF (`convert.py --gguf`) | `model_sections.py` | the GGUF tensor types are kept in the `gguf` section; `--requant-dense-q6k`, `--dense-q8-0` and `--dense-i8` change them on request |
| BF16 checkpoints (Gemma 4, Hy-MT3, Qwen 3.5 MoE, Hy4 BF16) | `checkpoint_*.py`, `hy4flash_bf16.py` | a first quantization, so there is no source format to keep |
| GPTQ, AWQ, MLX (`source_formats.py`) | read back to BF16, then converted | **no**: two roundings; the file says so |
| Muse Glimmer GGUF (`gguf_to_checkpoint_museglimmer.py`) | GGUF, to BF16, to MXFP8 | **no**: the Ora 3.1 bpw GGUF is 10 GB (IQ2_XXS, IQ2_XS, IQ2_S, IQ3_XXS, IQ3_S, IQ4_XS, Q4_K, Q5_K, Q6_K) and the pack is 30.6 GB |
| EXL3 (`exl3_checkpoint.py`, `stq.py`) | bank codes copied | yes |

The pattern behind the failures is one: a source is read as numbers (dequantized), not as stored blocks, so the writer can
only choose a format. A converter that keeps the format has to carry the blocks themselves from the reader to the writer.

## What a universal converter needs

1. **A reader that yields stored tensors.** One record per tensor: name, shape, format id, the raw blocks (codes, scales,
   global scale, zero points) and the permutation the source applied (for example llama.cpp's rotation of q and k). Readers:
   safetensors (FP8 with block scales, NVFP4, MXFP4, MXFP8, INT8, GPTQ, AWQ, MLX, EXL3), GGUF (every ggml type id, the K and
   IQ families included). Dequantizing stays available, for checks only.
2. **A table of what the engine reads.** For each architecture and tensor class (embedding, attention, dense MLP, routed
   experts, shared expert, head, norms): the formats the kernels accept, taken from the engine's own table rather than copied
   into Python. The engine already holds it in part (`text_table` in `src/models/museglimmer/pack.cpp`, the expert type lists
   of the other architectures); it is exported as data (`--gpu-plan` style) so the converter and the loader read one source.
3. **A mapping with three outcomes.** Source format in the table: copy the blocks (bit-exact, verified by reading back).
   Source format not in the table: stop with the tensor name, the format and the architecture. `--requant FORMAT`: round
   to the format named, record `requant` in the pack's `meta` with the source and the format.
4. **Repacking, not requantizing.** Where the engine reads the same numbers in another layout (tile order, scale swizzle,
   a different block size that holds the same values, E4M3 scales promoted to E8M0 only when exact), the converter repacks.
   A repack is exact or it is refused.
5. **A read-back check on every conversion.** Every tensor of the pack is compared with the source blocks, one by one: equal
   bytes for a copy, equal dequantized values for a repack.

## The gap in the engine

A converter cannot keep a format the engine cannot read. For Muse Glimmer the engine reads only NVFP4, STQ_PAIR1 and MXFP8
for the dense matrices, so keeping the IQ and K types of the Ora GGUF needs kernels in the Muse path:

- decode: a matrix-vector product per type (IQ2_XXS, IQ2_XS, IQ2_S, IQ3_XXS, IQ3_S, IQ4_XS, Q4_K, Q5_K, Q6_K);
- prefill: a product per type or a tile dequantization into the BF16/FP8 product Muse already runs;
- the weight placement and split code, which sizes a matrix by format.

The shared kernels in `src/kernels/cuda/iq_*` (vec-dot per ggml type, written for routed experts) are the starting point for
decode. Each new kernel needs its parity test and the PPL/KLD gate (`AGENTS.md`).

## Order of the work

1. The reader and the stored-tensor record (GGUF and safetensors), with the read-back check.
2. The engine's format table as data, and the error with the tensor name.
3. Muse: the missing dense kernels, then the Ora GGUF written at its own size.
4. The other converters moved one by one onto the reader; each keeps its `verify_*`.
5. GPTQ, AWQ and MLX: the formats that have a counterpart in the table are repacked, the rest stop with the error.

Not possible without a change of the engine: any source format with no kernel in the target architecture. The converter can
only name it.
