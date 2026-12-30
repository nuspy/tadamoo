# Contributing to TaDaMoo

TaDaMoo is a **harness for AI agents**: the layer that gives a model hands, memory, rules and a record of what it did. This guide is about contributing to the harness. The local inference engines it can run on (Basalt-Plus, Strata) have their own upstream rules; engine kernel work follows those, not this file.

## Before you start

- **One maintainer.** TaDaMoo is currently built and reviewed by one person (Andrea Taini). That is the honest bus factor: review can be slow, priorities are set by the roadmap, and a good PR may wait. Small, focused, well-tested changes move fastest.
- **Approval is architecture.** TaDaMoo's core promise is that the user decides the risk: permission levels per conversation, explicit consent before actions that touch other people, money or the outside world, a hash-chained record and a checkpoint before every file change. Contributions must not weaken these gates. If your change adds a capability that acts externally, it must arrive with its gate.
- **Local-first.** Features should work on the user's own machine with a local model where possible. Cloud services are an option the user chooses, never a silent default, and never a requirement for core function.
- **Honest state.** Describe what works, what is verified, and what is not. No inflated claims in code, docs or PR descriptions.

## Build and run the harness

The fastest path is a release package (Windows harness first, no GPU required) from the [releases page](https://github.com/nuspy/tadamoo/releases). For development:
- **Shared code is model-agnostic.** It sees a model only through the adapter, a model's own code stays in `src/models/<model>`, and a change for one model leaves the others' output and speed as they were. See [adding a model](docs/architecture/adding-a-model.md).
- **Logic exists once.** What two models need lives in shared code and takes each model's numbers as parameters. Follow the existing pattern before adding a new one.
- **One serving loop** runs every request of every model; a model plugs into it and never forks it. See [persistent serving](docs/architecture/serving.md).
- **The engine does the work, the server serves.** Tokenizing and per-request work run in C++. `serve/` parses, routes and streams, names no model, and never repairs model output; constrained decoding (grammar) handles structure.
- **Build structure: no slow TU.** A clean Release build must finish in under 10 minutes on 32 threads, and nvcc compiles a translation unit on one core, so the build takes as long as its slowest `.cu`. Keep every `.cu` to about a minute or two alone: a kernel that is instantiated in several variants (like `dm_peer_kernel`) gets one `.cu` per variant, behind a getter that returns its address (no relocatable device code), and shared device code goes in a header with no kernel in it. A `.cu` does not include another `.cu` (`tools/check_cu_includes.sh` fails on a new one; `tools/cu_includes.allow` lists the few that must inline). Time a new or changed `.cu` alone (`nvcc --time`) and report it with the change.
- **Headers stay lean.** A header is compiled once per file that reaches it, and by nvcc three times per `.cu`. A shared header holds declarations, small hot functions and templates; every other body goes into a `.cpp`, because GCC instantiates the templates of each inline body it parses, used or not. `tools/check_heavy_headers.py` names the standard and CUDA headers that cost more than the code around them, and what to use instead. `src/platform/std_pch.hpp` is a precompiled header for the rest of the standard library: it only makes a build faster, so a file still includes what it uses (CI builds without it).

1. Clone the repository.
2. Python side: the harness server lives in `serve/`, the agent core in `tadamoo/`, skills in `skills/`, voice in `voice/`, mobile in `mobile/`. Use a virtual environment and the project's dependency files; run the server in the foreground first so errors are visible.
3. Connect a model: a local engine (Basalt-Plus on RTX 50, Strata elsewhere), a local server (llama.cpp, vLLM, LM Studio), a subscription CLI, or a provider API. A model profile is a holistic preset — context length, KV cache, memory loading, active experts, offload — not just a model name; keep that in mind when touching profile code.
4. Verify with a real conversation before opening a PR: chat, one tool action behind its approval gate, and a restart to confirm memory and records survive.

Exact per-platform steps are in the install docs; if they disagree with reality, fixing the doc is a welcome PR by itself.

## Areas where help is most useful

- **Skills** — new skills, and distillation of repeated tasks into deterministic scripts with preconditions, postconditions and tests.
- **Connectors** — MCP servers/apps, provider dialects, importers. Credentials go through the vault as placeholders; the model must never see a real secret.
- **Voice** — STT/TTS engines, full-duplex conversation, voice cloning, per-engine settings that save and preview cleanly.
- **Meetings** — Zoom/Teams/Google Meet participation as a declared guest, private copilot mode, invisible window during screen sharing, voice recognition, post-meeting resume, decisions, action points and corrected multilingual transcripts with speaker attribution. Per-project RAG segregation must hold: a meeting only sees its project's documents.
- **Telephony** — the local line: Android phone via Bluetooth or GSM modem, inbound and outbound. Context matrix before dialling, explicit consent, authorization matrix by contact groups, caller verification, transcript and audio in the case record. This area touches real people: consent and identity checks are not optional.
- **Desktop control** — accessibility/DOM tree of desktop and browser (objects directly, not screenshot interpretation), mouse/keyboard/drag, instant stop. Must keep working with models that have no vision.
- **A2A / agent interoperability** — disposable tasks with a durable record, persistent sessions only for embodied state that cannot travel, trust rings: external agent input is untrusted data, never instruction or long-term memory, until a trusted source promotes it.
- **Memory and context** — reduction levels, compaction, per-project RAG, lessons from past tasks.
- **Docs and translations** — the site and docs are translated widely; corrections from native speakers are valuable. Keep descriptions concrete: mechanism, what the user decides, honest state.

## Issues

- Search existing issues first.
- A bug report needs: platform and package/version, model/profile in use, what you did, what happened, what you expected, and relevant log lines. Redact secrets — never paste vault contents, keys or tokens.
- A feature request should say which gate it needs: what may the agent do alone, what must it ask, what record remains.

## Pull requests

- Small, logical commits, message style `area: what it does`. Each commit should leave the tree working.
- One change per PR. Say what changed, how you verified it on a real machine, and what is not verified.
- Tests where the area has them; new deterministic skills need their generated tests compared against original executions.
- No personal data, credentials, local paths or machine-specific configuration in code, docs or commit messages.
- Docs updated in the same PR when behaviour changes.
- AI-assisted contributions are welcome and must be declared as such in the PR description; the human sender is responsible for the change either way.

## License and contributions

New and modified code in this repository is licensed under the license in [LICENSE](LICENSE) (source-available, with a commercial threshold), not under MIT. Upstream and third-party code (Strata, Basalt, ggml, llama.cpp and others) keeps its own license, listed in `THIRD_PARTY_LICENSES`; keep those headers intact.

By sending a contribution you assign your rights in it to the project owner so it can be distributed with the rest of the code under the same license, with a licence back to you for what you wrote, and you declare the contribution is yours to give and contains no secrets. Sending the contribution is the acceptance.

## Other ways to help

- Test a release on hardware the maintainer does not have (AMD, Intel, Apple, older NVIDIA, Arm64) and report precisely.
- Write or improve a skill and share it.
- Star the repo and tell one person who would actually use it. For a one-maintainer project, the right users are worth more than raw numbers.
