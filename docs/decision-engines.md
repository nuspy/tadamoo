# Decision engines

A decision engine answers a typed question: a choice among a few options, in one forward pass of a small model. Models > Decisional lists the
engines and says which function uses which.

## Engines

| Kind | What it is |
|---|---|
| `decision` | a model in a folder of this PC (bf16 on the GPU, fp32 on the CPU), run by `tadamoo/decision/worker.py` in the `decision` environment |
| `jev` | the TypeSafe service, in the cloud or on this PC; only short excerpts go to it |

Both are providers of the registry (`llm_providers.json`) whose API is `judge`: they never appear as a main model, and the Cloud & Local page does
not list them. `decision` keeps its own `device` (`cuda` or `cpu`) and `idle_minutes` in the provider entry.

## Loading

`tadamoo/decision/runtime.py` starts one worker process per engine, on the first question or on Load now. Unloading ends the process, so the GPU
memory is whole again. An engine unloads after `idle_minutes` without a question (0 keeps it). A question that is not answered in time ends the
worker; the next one starts a new one. There is one copy of an engine for the whole server: the agent sessions and the voice ask the server
(`POST /api/decision/choose`), they never load a model themselves.

## Functions

A function of kind `judge` in `tadamoo/llm/functions.py` is pointed at an engine by the registry's assignment, so the person's yes for personal data
and the daily caps work as for any provider. With no engine chosen the loaded model judges (or, for `voice_desktop`, the caller's fixed rules).

| Function | What it decides |
|---|---|
| `voice_desktop` | a voice command for the desktop: direct or agent, and whether the action is risky |
| `router` | a message that arrives while a task runs: steer, queue or urgent |
| `pipeline` | the checks of an answer |
| `triage` | the events of a plan |
| `relevance` | which excerpts are relevant |

`POST /api/decision/choose {feature, question, options: {name: meaning}, context, min_confidence}` returns `{choice, scores, engine, source}`;
`choice` is null when nobody answers (no engine chosen, not allowed, failed, or below `min_confidence`).

## Installing the models from the page

Models > Decisional lists the models that can be installed (`serve/decision_catalog.py`): Qwen3.5-0.8B, Granite 4.0 H 1B and LFM2-700M, each one Hugging Face repository at one commit with
the SHA-256 and the size of every file. One button each: the plan (files, size, free disk, license) comes first, the person accepts the license and confirms, and the download is the voice
models' own (`.part` files, resume, SHA-256 check). The models go into the decision models folder; a model already there is shown as installed. After the first model the `decision`
environment with the fast libraries (flash-linear-attention, causal-conv1d, mamba-ssm) is made if it is missing (`serve/voice_engines_jobs.py`, `after_download`). An installed model that is
not an engine yet has a button to add it as one. Routes (this PC only): `GET /api/decision/download/plan?id=`, `GET /api/decision/download/status`, `POST /api/decision/download`,
`POST /api/decision/download/cancel`.

## The environment

`voice/engines/engines.json` names the `decision` environment (Python 3.12, PyTorch for CUDA 13, transformers, Triton, flash-linear-attention). It is
made from Models > Decisional, from Settings > Voice engines, or with `python -m serve.voice_engines_env install --engine decision`. The step after it,
`tools/windows/build_decision_kernels.ps1`, builds causal-conv1d for the GPU in use (the convolution of Qwen3.5, LFM2 and Granite) and installs the Triton kernels of mamba-ssm (the state-space layers of Granite).

## The question

`tadamoo/decision/prompt.py` writes the question, the options on one line (`A = ... B = ...`), the text last under a label, and asks for one letter.
The probability of each letter as the first token is the answer's score. The shape matters: a variant with the options on separate lines and the text
under another label lost about 18 points of accuracy on the same model.

## Voice control of the desktop

`POST /api/decision/desktop {text, level}` (`tadamoo/decision/desktop.py`) says where a spoken command goes and whether the person is asked first:
`{route: direct|agent, ask, allowed, reason, source, word}`. `level` is the permission level of the voice channel. A fixed list of notoriously
dangerous words always asks, before any engine; `default` asks the engine about the rest; `auto` does not call it for authorizations; `read_only`
allows no action. An engine that does not answer leaves the route to the agent and only the list asks. The voice never learns whether the engine
is on this PC or in the cloud.
