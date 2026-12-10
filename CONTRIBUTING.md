# Contributing to Basalt-Plus

Basalt-Plus is a single-purpose engine: Qwen3.8-Flash-Next on Linux with NVIDIA Blackwell GPUs. Every rule below exists to keep it fast and correct on that one target.

## Scope

- **CUDA on Blackwell only: sm_120, and sm_121 on the integrated Blackwell of an Arm64 machine.** No ROCm/HIP, no AMD, no Intel/SYCL/oneAPI, no Apple/Metal, no CPU-only main path (a CPU fallback is fine where the GPU path is the default, like the experts held in RAM or `--vision cpu`). The main card is this build's Blackwell, sm_120 or sm_121 on Arm64, and split and tensor need every card the same; an older NVIDIA card (Ada, Ampere, Hopper and earlier) is accepted only in a role that computes no model layers, which is the peer card holding experts or the `--vision` sidecar encoder. Each of those roles is a build option off by default that adds its own cubins and leaves the Blackwell path unchanged (`-DPEER_ADA=ON` is the shipped example). No compatibility layers or `#if` branches for anything else, and pull requests adding a non-CUDA backend will be closed.
- **Linux and Windows, x64 and Arm64, are all supported.** CI compiles and CPU-tests every one on each pull request. Windows-only issues get a `windows` label, Arm64 ones (the NEON kernels, an integrated GPU's memory) are tested on the machine: a DGX Spark (GB10) or an RTX Spark laptop (N1X).
- **Engine code is platform-neutral.** No OS or compiler names and no raw OS calls outside the platform layer; a missing seam is added there with a Linux and a Windows body. See [platforms](docs/platforms.md).
- **Engine log lines carry their level.** A line to stderr goes through `include/basalt/log.hpp` (`basalt::log::info`, `warn` or `error`), which writes `basalt <area>: [warning: |error: ]<text>`; the server and the terminal read the level from that marker and never from the words. A warning is a fallback or a lost function, an error is a failure or a refusal, everything else is info. `tools/check_stderr_logging.sh` fails when engine code names stderr anywhere else. Lines are terse facts (what was decided, its value, at most the flag to change it), and the text of lines the server parses does not change.
- **No run scripts are shipped.** Running, serving, benchmarking and converting go through Basalt's own executables, never a shell, `.bat` or PowerShell wrapper. Repository checks under `tools/` may be scripts.
- **One fast path.** No per-user tuning flags or alternative kernels selected at run time. A change that wins replaces the old path; a change that doesn't win isn't merged. A/B and diagnostic flags are off by default and are not documented as settings. User-facing settings are limited to model, context, multi-GPU and serving options.
- **No environment-variable knobs.** Everything the engine reads is a command-line flag or a config entry; diagnostics (profiling, timing, logs) are flags too, off by default.

## What every change must include

1. **A parity test** for every new or changed kernel: random inputs plus the real model geometry, compared against (a) the current Basalt-Plus kernel it replaces and (b) the plain CPU reference for that operation (dequantize, then accumulate in double precision). Report the max absolute and relative error against both. A kernel meant to be bitwise-neutral must match the frozen output hashes of the current kernels. The output for a token must not depend on the batch/window width or the token's position in it; the test must check that.
2. **A profile.** Give a microbench line for the kernel: µs per call and achieved GB/s (or TFLOP/s) against the bytes or FLOPs it must move. Give an end-to-end number from `basalt-bench`: ms per decode window and passes/s, not only tok/s, which drafting luck moves by ±3-5%.
3. **A quality check:**
   - Bitwise-identical output: show the greedy-identity check against the previous build. Pin the expert tiers, since changes in GPU module size move the auto-sized tiers and change rounding.
   - Changed numerics (new reduction order, precision, quantization): run the perplexity/KLD gate against the Q8_0 reference through the decode path. Report PPL, mean KLD and top-1 agreement next to the previous build's. Large changes need the full 100-chunk run, not just the 20-chunk quick gate.
   - The bar: a default path is lossless only when mean KLD and top-1 are the same or better than the previous build's (within the suite's paired error bar). A change that costs quality is opt-in (a flag, as `--kv fp8` is) and its precision page states the measured cost.
   - Activation precision: decode never runs 4-bit activations (W4A4); a change that does is not accepted. Prefill may run W4A4. MoE decode experts run 8-bit (q8_1) or 16-bit activations; a new NVFP4 model uses the 16-bit tensor-core tiles where an ABBA shows they are at least as fast, and keeps q8_1 where they are not.
4. **Benchmark hygiene:**
   - Every performance number states the GPU power limit it was measured at; the standard is 400 W.
   - A/B comparisons alternate the two builds in the same session. Numbers taken in different sessions drift and aren't comparable.
   - Keep warm-up and fixture order as `basalt-bench` defines them.

## Code style

- Kernels are written as `__device__` stage functions that take their block/warp index as an argument, with thin `__global__` wrappers, so they can be fused into persistent kernels later.
- Comments are brief and stateless: what the code does and why. No hardware names, measured numbers, dates or history in comments. Those belong in the commit message or the PR.
- Never use `cp.async.bulk.shared::cluster`. Use `cp.async.bulk.tensor.*.shared::cta` for TMA.
- Keep adapted third-party code's license headers intact (ggml/llama.cpp is MIT).

## Commits and pull requests

- Small, logical commits with the message style `area: what it does`. Each commit must build.
- Never amend or force-push shared branches; add new commits.
- Before opening a PR, search open PRs and issues for the same change. If one already covers it, contribute there or coordinate before opening another.
- No notes, scratch files or generated reports in the repo.
- Docs: no file over 300 lines; split a longer topic into a folder of files; keep docs short, stateless and free of duplication. Web UI text uses proper casing ("Basalt") and no em dashes.
- **An agent-written PR uses the template, in full.** An AI agent that writes a PR description reads `.github/PULL_REQUEST_TEMPLATE.md` and fills every section in order. Write "n/a" and the reason in a section the change does not touch; do not delete it and do not replace the template with a summary of your own.
- A PR description lists: what changed, the parity results, the microbench and `basalt-bench` before/after (with the power limit), and the quality-check result. Link or attach the underlying evidence; summary claims alone are not sufficient.
- Performance evidence includes the candidate and baseline revisions, command and configuration, the ABBA measurements in run order, power limit and expert placement, plus raw output or a durable artifact link.
- For changed numerics, include the full quality-suite results (not only `--smoke`): exact command, candidate and baseline revisions, reference name and checksum, mean KLD, top-1 agreement and PPL ratio with error bars, and raw output or a durable artifact link. The [Basalt quality dataset](https://huggingface.co/datasets/jesdga/basalt-quality-v2/tree/main) and [KLD bases dataset](https://huggingface.co/datasets/jesdga/basalt-kld-bases) hold the published quality data and reference bases.

## Other ways to help

- Cannot contribute code? Add a benchmark run from your hardware to the community table (details in [community runs](docs/community.md)):
  1. Run `basalt-bench --community --model PACK --submitter "Your Name"`. It adds the row to `docs/community/benchmarks.json` ([building](docs/building.md)).
  2. Review the row. After a hand edit, format and check it with `python3 tools/check_benchmarks.py --fix docs/community/benchmarks.json`.
  3. Commit it.
  4. Open a pull request; the `pages` workflow runs the same check.
  5. Once merged, the row appears on the runs page.
- Any Blackwell (sm_120) machine with spare hours helps; bigger setups help most: 96 GB+ VRAM (single large cards or multi-GPU), quad- or octa-channel DDR5.
- A few hours of remote access to a machine speeds up development.
- Or sponsor the project through GitHub Sponsors (the repository's Sponsor button): it pays for tokens for agentic development and for time on different hardware to test on.

## License

New and modified code in this repository is licensed under the Basalt Win+GUI Community and Commercial License (see `LICENSE`); it is not MIT. Code that comes from Strata, upstream Basalt, ggml, llama.cpp and other third parties keeps its own licence (mostly MIT), listed in `THIRD_PARTY_LICENSES`. By contributing you agree your contribution is licensed under the Basalt Win+GUI Community and Commercial License, or, when it modifies third-party code, under that code's licence.
