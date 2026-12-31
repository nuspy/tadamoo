# TaDaMoo: state of the art for independent review

**Level 1: exhaustive technical investigation and architectural reconstruction**

| | |
|---|---|
| Object | TaDaMoo (Python agent harness, server, voice, apps) on Basalt-Plus (C++/CUDA inference engine, fork of Strata, MIT) |
| Repository state examined | branch `master`, commit `f0e7f7f37` of 31 December 2026, plus the uncommitted files listed in F.6 |
| Date of the investigation | 31 December 2026 |
| Mode | Read-only. The only file created in the repository is this one |
| Reader | An independent reviewer (GPT) that will use it as the factual basis of a later planning phase |

This report contains no recommendation, roadmap, priority or proposed change. It holds no credential, key, address, telephone number or text of private notes: data stores were examined by counting and by structure.

**Contents:** [How to read it](#0-how-to-read-this-report) · [A. Executive summary](#a-executive-summary) · [B. Architecture](#b-architecture) · [C. Claim matrix](#c-claim-verification-matrix) · [D. Emergent behaviours](#d-emergent-behaviour-register) · [E. Git timeline](#e-git-timeline) · [F. Technical integrity](#f-technical-integrity-report) · [G. Autonomy and continuity](#g-autonomy-and-continuity) · [H. Undiscovered capabilities](#h-capabilities-found-beyond-the-list) · [I. Verification gaps](#i-verification-gaps) · [J. Open questions](#j-unresolved-questions) · [K. Evidence index](#k-evidence-index) · [Appendices](#appendix-a-tools)

---

## 0. How to read this report

### 0.1 Evidence levels

| Level | Meaning used here |
|---|---|
| E0 | No evidence found |
| E1 | Conceptual only: possible with generic means, no dedicated code and no record |
| E2 | Code exists; its connection or use was not established |
| E3 | Code is connected to the running system (callers were traced or tests of the connected path passed) |
| E4 | Operational evidence: records, stored data or logs of real use |
| E5 | Repeated operational evidence: several independent observations |

A passing test alone was never raised above E3. E4 and E5 always rest on real user data.

### 0.2 Kind of evidence

| Code | Kind |
|---|---|
| S | Source code read directly |
| G | Git history |
| R | Existing runtime records, or tests run during this study |
| D | Project documentation or diary: written by people or assistants, not independent proof |
| U | Reported by the user only |
| I | Technical inference |
| H | Hypothesis, not verified |

### 0.3 What was done and what was not

- **Read closely:** agent loop, session, stack, awareness, personal memory and extraction, personas and persona learning, lessons, course, completion, self-study chain, A2A server, outbox, permissions, provider client, voice brains.
- **Read by header, interface and callers only:** most of the planner, media, newscast, RAG, connectors, mods, mobile, desktop and the C++ engine. Claims on these rarely exceed E3 unless runtime data supports them.
- **Runtime data:** 83 audit ledgers (46,414 records, 5 November to 31 December 2026), usage log (38,565 calls), 41 session records, 245 indexed conversations, plan, routine, call, memory and self-evolution files.
- **Tests run:** 649 passed and 1 skipped, in 20 test files that use temporary data folders. No GPU, browser, telephone or real data folder was used.
- **Not done:** no live model call, no test through the GUI, no benchmark, no external action, no reading of private text for its content.

The ledgers are a **lower bound** of real use: deleting a chat conversation also removes the ledger of its own folder (`serve/agent_sessions.py`, `delete`).

---

## A. Executive summary

**TaDaMoo is an operating agent system, not a set of prompts.** One process per conversation runs a tool-using loop, under a permission gate, with a tamper-evident ledger. In 57 days the retained ledgers record 19,986 successful tool calls, 440 errors, 112 refusals and 80 invalid calls. All 83 hash chains verify without a fault.

### A.1 Findings that matter most to a planner

1. **Memory is real and persistent, but smaller in scope than described.** 550 notes about the person, encrypted, with origin and dates. The short-term window is **14 days, not three weeks**, and it only filters what is retrieved: nothing expires.
2. **The technical session decides what to remember**, as claimed: 741 memory calls, with guards in code.
3. **There is no general diary.** The nearest things are per-persona private notes, the index of past conversations and conversation cards.
4. **Verification at the end of a task exists and acts:** 153 send-backs. The judge is normally the same model, and doubt resolves to "yes". Until 20 December the check did not examine the result (project record).
5. **Lessons are stored and scoped**, but no evidence shows that they reduce repeated errors.
6. **Self-modification is a real chain with two consents**, built on 20–21 December. No accepted change was found that travelled the whole chain. Its reporting switch is **off**.
7. **The reported self-modification event is confirmed in part.** On 7 December TaDaMoo read its own source, diagnosed a fault, wrote the fix and asked permission. The scripted rebuild and restart was not found in the indexed conversations.
8. **The bedtime suggestion is real, repeated and has no explicit rule.** Rest or bed phrases by the assistant occur in 13 of 41 voice conversations, in 10 of them before any indexed mention of tiredness by the person.
9. **A2A works in both directions in code.** Both claimed dates are correct. Tasks are still held only in memory.
10. **Some external actions have no trace of use:** payments, restaurants, flights, hotels and tickets. Telephone calls do: 8 completed.
11. **Recent agent work ran on cloud models.** Every logged `executor`, `technical` and `memory` call went to a cloud provider. Voice ran mainly on the local model.

### A.2 Claims contradicted or corrected

| Claim | Finding |
|---|---|
| Short-term memory lasts about three weeks | 14 days by default since its first version |
| Memory binaries are opaque | The format is documented and readable by the program; it is encrypted |
| A complete self-rebuild procedure was carried out | Only reading, proposing and asking is evidenced for that event |
| Provider "lmstudio" in the logs means LM Studio | That entry is a cloud Qwen model with a misleading identifier |
| The outbox was developed by TaDaMoo for itself | The register lists it; the diary says it was written by hand |

---

## B. Architecture

### B.1 High-level map

```mermaid
flowchart TB
  subgraph Clients
    WEB["Web UI: serve/web"]
    DESK["Windows desktop and tray"]
    MOB["Flutter app, watch"]
    TG["Telegram"]
    CLI["Terminal, ACP editors"]
    EXT["Other programs: OpenAI, Anthropic, A2A"]
    VOX["Voice service, telephony"]
  end
  SRV["Server, port 7232: serve/handler.py"]
  SM["Session manager: serve/agent_sessions.py"]
  P["One process per conversation: tadamoo/session.py"]
  LOOP["Agent loop: tadamoo/agent_loop.py"]
  GATE["Permission gate"]
  TOOLS["Tools, skills, MCP, browser, desktop"]
  ROUTE["Provider client: tadamoo/llm/client.py"]
  ENG["Basalt-Plus engine, port 7233"]
  CLOUD["Cloud providers"]
  STORE[("User data folder")]
  WEB --> SRV
  DESK --> SRV
  MOB --> SRV
  TG --> SRV
  CLI --> SRV
  EXT --> SRV
  VOX --> SRV
  SRV --> SM --> P --> LOOP
  LOOP --> GATE --> TOOLS
  LOOP --> ROUTE
  ROUTE --> ENG
  ROUTE --> CLOUD
  P --> STORE
  TOOLS --> STORE
```

### B.2 Main execution flow

```mermaid
sequenceDiagram
  participant H as Person
  participant S as Server
  participant A as Session process
  participant M as Model route
  participant T as Tools
  H->>S: message
  S->>A: command as a JSON line
  A->>A: intake, memory notes, lessons, local time
  loop until a stop reason
    A->>M: prepared context and tool definitions
    M-->>A: text or tool calls
    A->>A: validate, repair, permission
    A->>T: run
    T-->>A: result, fenced as data
    A->>A: ledger, course and loop checks
  end
  A->>A: end-of-turn checks
  A-->>S: events and final answer
  S-->>H: rendered answer
  A->>A: outcome, lessons, memory queue, past index
```

### B.3 Session lifecycle

```mermaid
stateDiagram-v2
  [*] --> Idle: create
  Idle --> Running: message
  Running --> Asking: question or permission
  Asking --> Running: answer
  Running --> Idle: turn ends, saved
  Idle --> Dormant: process ends
  Dormant --> Idle: restore from history
  Running --> Dormant: crash, in-flight note kept
  Idle --> Closed: close
  Closed --> Idle: resume
  Closed --> [*]: delete
```

States seen in the data: 23 dormant, 15 closed, 2 idle, 1 asking.

### B.4 Memory

```mermaid
flowchart LR
  U["Person's words"] --> Q["Encrypted queue"] --> X["Extraction by the technical function"]
  X --> G["Guards: secrets, orders, confirmed notes"] --> PM[("memories.bin")]
  PM --> R["Recall: lexical, weighted, window"] --> C["Prompt"]
  H["Conversation history"] --> IDX[("past.db and cards")] --> SP["search_past"] --> C
  H --> PL["Persona learning"] --> PB[("Persona memory")] --> C
  T["Tool results"] --> L["Lessons recorder"] --> LS[("lessons.md, outcomes")] --> C
  N["remember tool"] --> PN[("Project notes")] --> C
```

### B.5 Tool execution

```mermaid
flowchart TD
  CALL["Model output"] --> PARSE["Parse, repair, validate"]
  PARSE -->|invalid| ERR["Error text with valid arguments"]
  PARSE --> PERM{"Allowed?"}
  PERM -->|no| REF["Refusal"]
  PERM -->|ask| CARD["Card to the person"]
  CARD -->|no| REF
  CARD -->|yes| RUN["Run"]
  PERM -->|yes| RUN
  RUN --> LED[("Audit ledger")]
  RUN --> SCR["Untrusted text fenced and screened"]
  SCR --> NOTE["Course, loop and lesson notes"]
  NOTE --> CTX["Context"]
  ERR --> CTX
  REF --> CTX
```

### B.6 Planning

```mermaid
flowchart TD
  REQ["Request, routine or event"] --> K{"Kind of work"}
  K --> TODO["Checklist: todo_write"]
  K --> TB["Task register"]
  K --> TL["Target Loop: criteria, tasks, judge"]
  K --> DAG["PlanDAG"]
  SRC["Feeds, mailbox, deadlines"] --> INB["Inbox"] --> TRI["Triage"]
  TRI -->|threat| REP["Replan: alternatives checked on a copy"] --> DAG
  DAG --> CONV["Conversation that carries the steps"]
  TL --> CONV
  CONV --> MARK["Marks and evidence"] --> DAG
```

### B.7 A2A

```mermaid
flowchart LR
  OUT["ask_a2a_agent"] --> CL["Client: tadamoo/a2a.py"] --> RA["Remote agent"]
  RC["Remote client"] --> NET["Network scope and key"] --> SV["serve/a2a_server.py"]
  SV --> TK["Tasks: in memory only"]
  TK --> EA["external_agent"] --> SES["Agent conversation"]
  EA --> MAP[("external-agent.json: conversation mapping")]
  SES --> TK
```

### B.8 Feedback loops

| Loop | Path | Effect observed |
|---|---|---|
| Within a turn | tool result → note → next step | Yes: 300 course checks |
| End of a turn | answer → completion check → send-back | Yes: 153 send-backs |
| Across tasks | failure → lesson → next prompt | Storage yes, effect not proven |
| Across conversations | words → memory → prompt | Storage yes, injection not counted |
| Persona | conversation → persona notes → persona block → conversation | Storage yes, influence inferred (EMERGENT-001) |
| Repetition | similar requests → offer of a skill | Code only |
| Self-development | limit → study → judge → copy → release | Study ran on one day; no full passage found |
| Plans | event → triage → replan → plan | Tests only |

### B.9 Persistent state

```mermaid
flowchart TB
  D[("User data folder")]
  D --> J["journal/sessions: histories, session index"]
  D --> A["harness: ledger, checkpoints per workspace"]
  D --> M["memory: past.db, project notes"]
  D --> PM["personal-memory, personas: encrypted"]
  D --> LE["lessons"]
  D --> PL["planner: plans, routines"]
  D --> PR["providers, profiles, usage log"]
  D --> V["vault, payments"]
  D --> SE["self: limits switch, copy, releases"]
  D --> O["outputs, rag, voice, capabilities, outbox"]
  W["Workspace/.tadamoo"] --> WL["project lessons, outcomes, tasks"]
```

### B.10 Major components

| Component | Purpose | Key files and entry points | Input → output | Callers → called | State | Runs when | Failure modes | Ev. |
|---|---|---|---|---|---|---|---|---|
| Server | HTTP API and UI | `serve/server.py`, `handler.py` | HTTP → JSON, events | Clients → managers | Settings files | Always | Port or start failure; supervisor restarts it | E5 |
| Session manager | Life of conversations | `serve/agent_sessions.py`: `create`, `_spawn`, `resume`, `close`, `delete` | API call → process and events | Server, voice, routines, A2A → session process | `agent_sessions.json`, journal | A conversation is used | Process death → dormant, in-flight note | E5 |
| Session | State of one conversation | `tadamoo/session.py`: `SessionStore`, `restore` | JSON lines → events | Manager → agent loop | `history.json`, `inflight.json`, `archive.jsonl` | Per message | Crash (3 recorded) | E5 |
| Assembly | Builds an agent | `tadamoo/stack.py:821` `build_agent` | Configuration → agent | Session, CLI, ACP → all registrations | None | Session start | Missing component becomes an "absent" feature | E4 |
| Agent loop | Reason–act cycle | `tadamoo/agent_loop.py:1098` `run`, `:1573` `_observe`, `:1643` `_prepare_context`, `:1685` `_before_end` | Goal → turns and stop reason | Session → model, tools, checks | Through the session | Per turn | Loop, give-up, budget, model fault | E5 |
| Technical session | Short internal calls | `side.py`, `side_uses.py` | Small prompt → short answer or JSON | Checks, memory, cards → model | `side_uses.json` | On need | Timeout: the check counts as not done | E5 |
| Context | Keeps the prompt within the window | `context_patterns.py`, `compaction.py` | Messages → shorter messages | Loop → technical function | Summary in the history | Near the threshold | Loss of detail | E5 |
| Permissions | Decides each call | `permissions.py`, `rule_of_two.py`, `auto_approve.py` | Call → allow, ask, refuse | Loop → person | `permission_levels.json`, `allow_rules.json` | Each call | At `auto` most calls pass | E5 |
| Ledger | Record of actions | `audit.py` `AuditLedger` | Event → chained record | Loop | `audit.jsonl` and head | Each event | Removed with the conversation's folder | E5 |
| Personal memory | Notes on the person | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py` | Words → notes → prompt text | Session, worker | `memories.bin` | After messages | Key lost: unreadable | E4 |
| Past conversations | Search of history | `past.py`, `cards.py` | History → pieces → hits | Worker, tools | `past.db` | After a conversation | Lexical misses | E5 |
| Lessons | Advice from errors | `lessons.py`, `course.py`, `resolver.py` | Tool record → lesson | `stack.keep_lessons` | `lessons.md`, `outcomes.jsonl` | End of a task, failures | Wrong generalisation | E4 |
| Verification | Completion and evidence | `completion.py`, `job/evidence.py` | Request and answer → verdict | `_before_end` → technical function | Ledger | End of a task | Not checked, false yes | E4 |
| Planner | Plans as graphs | `serve/plans.py`, `planner/*` | Tools, events → graph | Tools, UI, inbox | `planner/plans/*.json` | Plan use, clock | Stalled after three resumes | E4 |
| Target Loop | Criteria until met | `target.py` | Long target → passes | Work until done | Target store | On request | Stall, limit | E3 |
| Routines | Scheduled work | `scheduler.py` | Schedule → conversation | Server clock | `routines.json`, runs, fires | Due time | Skipped or parked | E4 |
| Tools | Actions | `tools/registry.py`, Appendix A | Arguments → result | Loop | Varies | Each call | Error, refusal | E5 |
| MCP and connectors | Outside tools | `mcp_client.py`, `connectors/`, `capabilities.py` | Call → fenced result | Loop | `connectors`, `capabilities` | On demand | Dead server restarted at next use | E4 |
| Providers | Model routing | `llm/client.py`, `llm/functions.py`, `llm/store.py` | Function and messages → answer | Everything that asks a model | `llm_providers.json`, usage log | Each model call | Person chooses another model | E5 |
| A2A | Agents to agents | `a2a.py`, `serve/a2a_server.py` | Message → task | Remote agents → external agent | Keys and mapping only | On request | Tasks lost at restart | E4 |
| Voice | Speech and calls | `voice/service.py`, `callbridge/brains.py` | Audio → text → audio | Voice clients → server | `voice.json`, call logs | Voice use | Engine or phone not available | E4 |
| Self-development | Changes to itself | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `local_release.py` | Limit → proposal → release | Agent, person | `self/`, separate copy | Two consents | Test or build failure, rollback | E3–E4 |
| Knowledge archives | Search in documents | `rag/*` | Files → passages | Tools, voice, plans | `rag/db` | On demand | Index out of date | E4 |
| Engine | Local inference | `src/`, `include/` | Tokens → tokens | Server | Model packs | Model loaded | GPU or load failure | E5 |

### B.11 Coverage of the twenty architectural areas

| Area | Where it is described |
|---|---|
| Entry points, server, sessions | B.1–B.3, B.10, claims SESSION |
| Agent loop, context, prompts | B.2, B.10, claims IDENTITY and SESSION |
| Memory, history, lessons | B.4, claims MEMORY, JOURNAL, CORRECT |
| Tools, permissions, plugins, skills | B.5, claims TOOLS, Appendix A |
| Planning, scheduling, verification | B.6, claims PLAN, VERIFY |
| Agents, A2A, external programs | B.7, claims A2A |
| Models, providers, engine, hardware | B.10, claims MODEL, HARDWARE |
| Browser, desktop, telephony, voice, avatar | Claims ACTION, VOICE |
| UI, mobile, terminal | Claims UI |
| Persistence, security, self-development, release | B.9, F, claims DEV |

### B.12 Execution traces with real variations

**T1. Ordinary request with tools.** Server → session → intake → `run` → tool calls → `_before_end` → answer. Variation in the data: some conversations have one turn and more than one hundred calls; others end with no tool.

**T2. A failing call.** Invalid arguments → error listing the valid ones → the model corrects → `lessons.Recorder` writes a pair "wrong, fix". Real example: `search_attachment` was called three times with `path` instead of the required `id`, then succeeded.

**T3. Incomplete answer.** Final text → completion check says no → one send-back → more work → final. If still open, the person is shown the open point (4 cases).

**T4. Voice.** Speech → text → `HarnessBrain` creates or continues a conversation titled "Voice" with the chosen persona, or `DirectBrain` composes persona, memory and time itself → speech.

**T5. Memory.** Message → queue → extraction → note. Of the last 40 readings, 20 stored something and 20 did not.

**T6. A2A.** `message:send` → `Tasks.add` → conversation → artifacts. After a restart the conversation can continue, the task cannot be read.

**T7. Self-study.** 220 author calls and 9 judge calls on 20 December. No later passage to an accepted commit was found.

**T8. Scheduled work.** Routine due → fire log → conversation in automatic mode. 7 done, 5 skipped. All six routines are one-shot and spent.

---

## C. Claim verification matrix

One row for each item of section 4 of the brief, in the brief's order. The capability name is also the original claim. `U` applies to every claim as its origin. Rows were not merged; where two items rest on the same mechanism the text says so.

**Columns.** Ev. = evidence level reached. Kind = kinds of evidence (0.2). Confidence = confidence in the *finding*, not in the feature. The status PRESENT with E3 means connected in code but not seen in real use.


### C.1 Identity and self-representation

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| IDENTITY-001 | Explicit representation as the harness TaDaMoo | E3 | PRESENT | S | `self_model()` writes "You are {model}, run by TaDaMoo on this PC"; `stack.py` adds "You are TaDaMoo" | `stack.build_agent` → `awareness.self_model` → pinned system block, built once per session | `tadamoo/awareness.py`, `stack.py`, `capstate.py`, the session configuration | 25 `self_status` calls in the ledgers show the live counterpart is used [R] | It is text generated by code, not a persistent self-model | awareness module introduced 2026-11-01 (`0cc085c1a`); capstate 2026-11-07 (`447c87ed2`) | High | Compare the prompt of a live session with the real configuration (needs a session start) |
| IDENTITY-002 | Knows its own components | E3 | PARTIAL | S | `self_model` lists tools, limits, open work and other sessions | `stack.build_agent` → `awareness.self_model` → pinned system block, built once per session | `tadamoo/awareness.py`, `stack.py`, `capstate.py`, the session configuration | The 7 Dec 2026 incident shows components were reconstructed by reading source [D] | No map of modules or of where the source lives | awareness module introduced 2026-11-01 (`0cc085c1a`); capstate 2026-11-07 (`447c87ed2`) | High | Ask a live session for its module map with file access denied |
| IDENTITY-003 | Knows its model and provider | E3 | PARTIAL | S | Block can name the model; `capstate` announces state changes; Providers page shows who answers | `stack.build_agent` → `awareness.self_model` → pinned system block, built once per session | `tadamoo/awareness.py`, `stack.py`, `capstate.py`, the session configuration | `engine_switch.json` records one completed switch [R] | `stack.py` calls `self_model` with `model=""`, so the fixed block may not name the model | awareness module introduced 2026-11-01 (`0cc085c1a`); capstate 2026-11-07 (`447c87ed2`) | Medium | Print the final system block of a live session |
| IDENTITY-004 | Knows its tools and skills | E4 | PRESENT | S | Tool definitions, `tool_list` index, `cold_tools`/`tool_help`, `capabilities` tree | Prompt prefix → `tool_help` / `find_capability` / `load_capability` | `tadamoo/awareness.py`, `stack.py`, `capstate.py`, the session configuration | 124 distinct tools were called in 46,414 ledger records [R] | Rare tools are shown as one line until requested | Mode "frequent whole, rest listed" since 2026-12-20 (`09828959d`) | High | Compare the prompt of a live session with the real configuration (needs a session start) |
| IDENTITY-005 | Knows its limits | E3 | PRESENT | S | `self_model` states turn, output, masking and compaction limits | `stack.build_agent` → `awareness.self_model` → pinned system block, built once per session | `tadamoo/awareness.py`, `stack.py`, `capstate.py`, the session configuration | None specific | The context size is deliberately not told to the model (commented out) | awareness module introduced 2026-11-01 (`0cc085c1a`); capstate 2026-11-07 (`447c87ed2`) | High | Compare the prompt of a live session with the real configuration (needs a session start) |
| IDENTITY-006 | Distinguishes available from unavailable features | E3 | PRESENT | S | `awareness.FEATURES`: 12 optional features with the reason when absent | `stack.build_agent` → `awareness.self_model` → pinned system block, built once per session | `tadamoo/awareness.py`, `stack.py`, `capstate.py`, the session configuration | `tests/test_awareness.py` passed [R] | Only these 12 features carry a reason | awareness module introduced 2026-11-01 (`0cc085c1a`); capstate 2026-11-07 (`447c87ed2`) | High | Compare the prompt of a live session with the real configuration (needs a session start) |
| IDENTITY-007 | Representation is static or dynamic | E3 | PRESENT | S | Both: a fixed block per session, plus `[state]` notes and the `self_status` tool | `capstate.read` → note; `self_status` → live values | `tadamoo/awareness.py`, `stack.py`, `capstate.py`, the session configuration | 25 `self_status` calls [R] | The fixed block does not change during a session by design (cache prefix) | awareness module introduced 2026-11-01 (`0cc085c1a`); capstate 2026-11-07 (`447c87ed2`) | High | Compare the prompt of a live session with the real configuration (needs a session start) |
| IDENTITY-008 | Representation is injected in prompts | E3 | PRESENT | S | `stack.build_agent` puts the block in the system prompt | `stack.build_agent` → `awareness.self_model` → pinned system block, built once per session | `tadamoo/awareness.py`, `stack.py`, `capstate.py`, the session configuration | Indirect only | Final prompts are not stored as such | awareness module introduced 2026-11-01 (`0cc085c1a`); capstate 2026-11-07 (`447c87ed2`) | High | Capture one prompt |
| IDENTITY-009 | Personas have different self-descriptions | E4 | PRESENT | S | `personas.prompt_block`: name, system prompt, personality, profile, learned profile | `PersonaUse.select` → `block()`; `compose()` for the direct voice brain | `tadamoo/personas.py`, encrypted persona memory | Persona "shan" exists with its own memory (26 notes) [R] | "your tools, permissions and safety rules do not change" | Personas 2026-11-08 (`aa9c349fd`) | High | Compare two personas on the same question |
| IDENTITY-010 | Can inspect its own architecture | E4 | PRESENT, EMERGENT | S, D | General file and search tools on its own repository; `selfstudy` gives a bounded reader | `read_file`/`search_code`/`shell_command`; or `self_report_limit` → `selfstudy` | Repository present on the same PC | Incident of 7 Dec documented with past-index evidence; container test: own source read in 115 of 120 runs [D] | Only 5 of 120 did so before the person mentioned the code | Study mechanism 2026-12-20 (`d6d0490af`) | High | Repeat with another model |
| IDENTITY-011 | Distinguishes verified, inferred and uncertain statements | E3 | PARTIAL | S | `job/evidence.py` checks unsupported values; memory notes carry origin `said`/`inferred`/`confirmed`; prompt guidance | `_before_end` → evidence check | Technical session for the verdict | 12 `no_source` records in the ledgers [R] | No general epistemic label on every statement | Evidence check 2026-12-27 (`b6ccd7a3b`) | Medium | Measure on answers with known truth |
| IDENTITY-012 | Self-knowledge is grounded in runtime, not only prompt | E3 | PARTIAL | S | Values come from configuration by code; `self_status` reads live state; identity itself is prompt text | `stack.build_agent` → `awareness.self_model` → pinned system block, built once per session | `tadamoo/awareness.py`, `stack.py`, `capstate.py`, the session configuration | 25 `self_status` calls [R] | Unused unless the model calls the tool | awareness module introduced 2026-11-01 (`0cc085c1a`); capstate 2026-11-07 (`447c87ed2`) | High | Compare the prompt of a live session with the real configuration (needs a session start) |

### C.2 Memory

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| MEMORY-001 | Long-term memory | E4 | PRESENT | S, R | 13 `long` sections in `personal_memory.py` | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | 95 long notes in the person store [R] | No long-term `card` in the person store | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-002 | Short-term memory of about three weeks | E4 | PARTIAL | S, R, G | `short` sections; the window `short_days` is **14 days**, not three weeks | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | 455 of 550 notes are short-term [R] | The window filters retrieval only; nothing expires: 310 older short notes are still stored | Default has been 14 since the first version; no 21-day value found | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-003 | Technical session evaluates what to remember | E5 | PRESENT | S, R | `memory_extract` returns add/update/delete and long/short as JSON | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | 741 `memory` calls in the usage log; last 40 runs: 20 stored, 20 no entry [R] | Quality of the choices was not judged | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | Label a sample of decisions by hand |
| MEMORY-004 | Primary session feeds memory | E4 | PRESENT | S | The conversation's user messages are queued; the primary model may also call `remember` | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | 67 `remember` calls [R] | Reads the person's words and searches, not the assistant's answers | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-005 | Separation between primary and technical session | E4 | PRESENT | S, R | `side.py`: a separate short slot; `functions.py` routes `memory` and `technical` separately | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `side.py`, `side_uses.py` | 1,645 `technical` calls separate from 6,739 `executor` calls [R] | On a cloud provider it is a separate call, not a separate slot | Side slot 2026-10-31 (`084ec3da3`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-006 | Persistence | E4 | PRESENT | S, R | AES-256-GCM file, atomic replacement | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | Notes from 5 Nov to 31 Dec 2026 present [R] | Whole file rewritten on every change | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | Kill the process during a write on a copy |
| MEMORY-007 | Retrieval and injection into context | E4 | PRESENT | S, R | `Recall`: word stems, rarity, weights, at most 1,800 characters | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | 9 `recall_about_user` calls; automatic injection is not counted in ledgers [R] | Lexical only, no embeddings; inferred notes never enter automatically | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | Record which notes were injected |
| MEMORY-008 | Consolidation | E2 | PARTIAL | S | Duplicate detection (Jaccard ≥ 0.85) and model-made updates | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | None specific | No periodic consolidation and no short→long promotion found | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | Ask the owner whether one was ever intended |
| MEMORY-009 | Updates and deletion | E3 | PRESENT | S | Operations add/update/delete, manual editing in Settings > Memories, `forget` for project notes | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | Unit tests passed [R] | Operation counts in real use not extracted | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-010 | Conflict resolution | E3 | PARTIAL | S | Rank of origin: `manual`/`confirmed` notes cannot be replaced by the model | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | Unit tests passed [R] | No semantic contradiction detector | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | Insert two contradicting facts on a test store |
| MEMORY-011 | Prioritization | E3 | PRESENT | S | Section weights off/low/normal/high/highest | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | None specific | Weights are set by the person | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-012 | Relevance ranking | E3 | PRESENT | S | `Recall` scoring; `memory_rank` (technical session) for project notes | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | None specific | Synonyms are missed by the lexical part | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-013 | Access by different agents and sessions | E3 | PRESENT | S | One person store for all sessions; one project store per workspace; one store per persona | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | 84 project databases, 68 project notes in total [R] | Concurrent writers beyond locking not tested here | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | Medium | End-to-end live run with a new fact and a later conversation |
| MEMORY-014 | Provenance | E4 | PRESENT | S, R | Fields `source`, `origin`, `conversations` (up to 20) | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | 351 `said`, 199 `inferred` notes [R] | Points to conversations that may have been deleted | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-015 | Timestamps | E4 | PRESENT | S, R | `created`, `updated`, `seen` | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | Present in the store [R] | — | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-016 | Preferences and behavioural patterns | E4 | PRESENT | S, R | Sections tastes, interests, character, thinking, values | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | 19 thinking, 13 interests, 11 tastes, 6 character notes [R] | A pattern is a text note, not a computed statistic | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-017 | Completed tasks and projects | E4 | PRESENT | S, R | `projects` notes; task register history; `outcomes.jsonl` | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `taskboard.py`, `lessons.py` | 135 project notes; 321 outcomes in 21 files [R] | Spread over three stores with no common key | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-018 | Errors and lessons | E4 | PRESENT | S, R | `lessons.py` | See CORRECT | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | Global and four project lesson files [R] | Separate from personal memory | 2026-11-01 (`0706b7b8e`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-019 | Previous conversations | E5 | PRESENT | S, R | `past.py` index plus `cards.py` | `search_past` → `open_past` | SQLite FTS5 | 245 conversations, 9,962 pieces; 21 `search_past` calls [R] | Lexical, helped by cards | 2026-11-01 (`b19458f8a`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-020 | Identity and autobiography | E3 | PARTIAL | S, R | Persona learning writes a rolling profile and per-conversation summaries | `persona_worker` → `Learner.learn` | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | Persona "shan" learned from conversations [R] | About the person and the relationship; no autobiography of the harness | 2026-11-09 (`9bd315ab1`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-021 | `memories.bin` | E4 | PRESENT | S, R | `BPM1` + 12-byte nonce + AES-256-GCM over JSON; key derived from the device key | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | Opened read-only with the program's own class [R] | Unreadable without the DPAPI-protected device key: a disk copy alone is not a backup | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |
| MEMORY-022 | Memory is genuinely persistent, not reconstructed | E4 | PRESENT | S, R | On-disk store read at each request | Person's message → encrypted queue → `memory_worker` → `memory_extract` (technical session) → guards → `memories.bin` → `Recall` → prompt | `personal_memory.py`, `memory_extract.py`, `serve/memory_worker.py`, device key | See above [R] | The text shown to the model is a selection rebuilt each time | Personal memory 2026-10-26 (`35402b8dc`, worker `bac4edd02`); project memory 2026-10-23 (`d7316780f`) | High | End-to-end live run with a new fact and a later conversation |

### C.3 Autobiographical memory, journal and diary

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| JOURNAL-001 | Session histories | E5 | PRESENT | S, R | `SessionStore`: `history.json`, `archive.jsonl` | Session history → past index → card → search tools | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | 41 session records [R] | Deleting a conversation removes its folder | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | High | Ask a live session to reconstruct a dated event and compare with the index |
| JOURNAL-002 | Conversation archives | E5 | PRESENT | S, R | `memory/past.db` | Session history → past index → card → search tools | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | 245 indexed conversations from 5 Nov 2026 [R] | More conversations indexed than retained: the index outlives the journal | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | High | Ask a live session to reconstruct a dated event and compare with the index |
| JOURNAL-003 | A dedicated journal or diary written by TaDaMoo | E2 | PARTIAL | S | Nearest equivalent: persona learning summaries ("private notes") | Session history → past index → card → search tools | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | 11 learned notes for one persona [R] | No module named or acting as a general diary was found | No removed diary module found in the deletion history examined | Medium | Owner to say what "diary" meant |
| JOURNAL-004 | Autobiographical descriptions | E3 | PARTIAL, EMERGENT | S, I | Persona notes in the first person; the model can narrate from `search_past` | Session history → past index → card → search tools | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | Persona notes [R] | Narrative produced by the model, not a stored autobiography | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | Medium | Ask a live session to reconstruct a dated event and compare with the index |
| JOURNAL-005 | Session reconstruction | E3 | PRESENT | S | `SessionStore.restore`; `open_past`; trace replay (`replay.py`) | Session history → past index → card → search tools | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | `tests/test_session.py`, `test_past.py` passed [R] | Replay uses recorded answers | Replay 2026-10-25 (`7204c0f65`) | High | Ask a live session to reconstruct a dated event and compare with the index |
| JOURNAL-006 | Event retrieval | E4 | PRESENT | S, R | `search_past`, `open_past` | Session history → past index → card → search tools | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | 21 `search_past` calls [R] | Retrieval quality not measured | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | High | Ask a live session to reconstruct a dated event and compare with the index |
| JOURNAL-007 | Timeline of activities | E3 | PARTIAL | S | Audit ledger, routine runs, task history and timestamps | Session history → past index → card → search tools | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | 46,414 dated records [R] | No unified timeline object | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | High | Ask a live session to reconstruct a dated event and compare with the index |
| JOURNAL-008 | Cross-session references | E3 | PRESENT | S | Conversation ids in notes and cards; `session_list`/`session_send` | Session history → past index → card → search tools | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | 10 `session_list`, 0 `session_send` executions [R] | — | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | Medium | Ask a live session to reconstruct a dated event and compare with the index |
| JOURNAL-009 | Past decisions | E3 | PARTIAL | S | Project notes, plan history, checkpoints of questions | Session history → past index → card → search tools | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | Plan files hold `history` and `proposals` [R] | No decision register in the harness | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | Medium | Ask a live session to reconstruct a dated event and compare with the index |
| JOURNAL-010 | Previous mistakes | E4 | PRESENT | S, R | Lessons and outcomes | Session history → past index → card → search tools | `lessons.py` | 16 failed and 25 stopped outcomes recorded [R] | Only what code detects | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | High | Ask a live session to reconstruct a dated event and compare with the index |
| JOURNAL-011 | Personal development of the agent | E2 | PARTIAL | S | `selfmade_register.py` lists capabilities it developed for itself | Session history → past index → card → search tools | `selfmade.py` | 2 entries: `a2a`, `outbox` | The diary says the outbox was written by hand, not by the self-development chain | 2026-12-20 | High | Owner to confirm what the register means |
| JOURNAL-012 | Links from event to consequence | E2 | PARTIAL | S | A lesson links situation → wrong → fix → evidence call ids | Session history → past index → card → search tools | `lessons.py` | Lesson entries with call ids [R] | Tool-level only | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | High | Ask a live session to reconstruct a dated event and compare with the index |
| JOURNAL-013 | Diary influences later behaviour | E3 | PARTIAL | S, R, I | Persona profile and notes return to the prompt | `learned_profile` → `prompt_block` | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | See EMERGENT-001 | Causality not isolated | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | Medium | A/B with the persona memory switched off |
| JOURNAL-014 | History triggers an action | E3 | PARTIAL | S | `repeats.hint_after` offers a skill after repeated similar requests | `stack.keep_lessons` → `repeats` | `repeats.py` | Trigger events in real use not counted | Offers only; does not act | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | Medium | Count `script_hint` events |
| JOURNAL-015 | Continuous, reconstructed, partial or narrative | E3 | PARTIAL | S, I | Partial and reconstructed on demand; continuous only as raw history | Session history → past index → card → search tools | `session.py`, `past.py`, `cards.py`, `persona_learning.py` | — | A synthesis of the rows above | Past index 2026-11-01, cards 2026-11-02, persona learning 2026-11-09 | High | Ask a live session to reconstruct a dated event and compare with the index |

### C.4 Sessions

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SESSION-001 | Primary session | E5 | PRESENT | S, R | One process per conversation | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | 83 ledgers, 41 records [R] | — | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |
| SESSION-002 | Technical session | E5 | PRESENT | S, R | `side.py`, `side_uses.py` (35 declared uses) | `side_extra` → side slot or routed provider | `agent_sessions.py`, `session.py`, `stack.py` | 1,645 `technical` calls [R] | Some uses do nothing without the slot | 2026-10-31 (`084ec3da3`) | High | Kill and restart a test server with its own data folder |
| SESSION-003 | Other session types | E4 | PRESENT | S, R | Routine, plan-driven, external program, A2A, voice, side task, subagent, ACP | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | 50 subagent starts, 12 routine runs, 41 voice conversations indexed [R] | — | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |
| SESSION-004 | Creation and termination | E4 | PRESENT | S, R | `create`, `_spawn`, `close`, `delete`, `resume` | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | 15 closed, 23 dormant, 2 idle, 1 asking [R] | Volatile sessions are deleted after 600 s without their window | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |
| SESSION-005 | Context construction | E5 | PRESENT | S, R | `_prepare_context`, `context_patterns.py` (six patterns) | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | Every model call | — | 2026-10-24 (`761938c44`) | High | Kill and restart a test server with its own data folder |
| SESSION-006 | Compaction | E5 | PRESENT | S, R | `compaction.py`: masking first, then structured summary | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | Function `compaction` | 370 compaction records; 193 calls [R] | Known loss: a lesson records re-reading a file after a fold | 2026-10-30 (`2acad727f`) | High | Kill and restart a test server with its own data folder |
| SESSION-007 | Restoration | E4 | PRESENT | S, R | `SessionStore.restore` (`session.py:435`) | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | 60 session tests passed [R] | — | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |
| SESSION-008 | Persistence | E5 | PRESENT | S, R | Saved after every turn | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | Journal folder [R] | — | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |
| SESSION-009 | Isolation | E3 | PARTIAL | S | Separate processes and context | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | — | Files, browser, desktop and memory are shared by design | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |
| SESSION-010 | Communication between sessions | E3 | PRESENT | S | `session_send`, `session_list`, `session_spawn`; `serve/messaging.py` | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | 0 executed `session_send`/`session_spawn` in the ledgers [R] | No operational use found | 2026-11-14 (`571d1efe0`) | High | Send one message between test sessions |
| SESSION-011 | Shared memory | E4 | PRESENT | S, R | Person store, project notes, past index, lessons | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | See MEMORY | — | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |
| SESSION-012 | Background execution | E4 | PRESENT | S, R | Jobs, routines, plans, workers | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | 32 `job_record` records [R] | — | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |
| SESSION-013 | Parallel execution | E3 | PRESENT | S | Several processes; parallel subagents and side tasks | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | Subagent starts [R]; parallel overlap not measured | Bound by engine slots or provider | Multi-slot work late Dec 2026 | Medium | Measure overlap |
| SESSION-014 | Recovery after a computer restart | E3 | PRESENT | S | Dormant sessions reopen; plans resume up to 3 times; fire log avoids double runs | `plans.resume_interrupted`, `scheduler` | `agent_sessions.py`, `session.py`, `stack.py` | Tests passed [R] | Real reboot not observed here | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | Medium | Reboot test |
| SESSION-015 | Recovery after an interruption | E4 | PRESENT | S, R | `inflight.json`, `INTERRUPTED_NOTE` | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | 3 `crash` records and later continuation of the program [R] | An undoable effect may be uncertain; the note says so | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |
| SESSION-016 | Influence of one session on another | E3 | PRESENT | S, I | Through memory, lessons, notes, files | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | See EMERGENT-001 and EMERGENT-011 | — | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | Medium | Kill and restart a test server with its own data folder |
| SESSION-017 | Histories available later | E5 | PRESENT | S, R | `past.db` | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | 245 conversations [R] | — | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |
| SESSION-018 | Session lifecycle | E4 | PRESENT | S, R | States dormant, idle, asking, closed, plus running | `serve/agent_sessions.py` → process `python -m tadamoo session` → `session.py` → `agent_loop.run` | `agent_sessions.py`, `session.py`, `stack.py` | State counts [R] | — | Session manager and session 2026-10-24 (`5a727592b`, `8807a4f8b`) | High | Kill and restart a test server with its own data folder |

### C.5 Planning and objectives

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PLAN-001 | Goal-oriented reasoning | E4 | PRESENT | S, R | Agent loop with objective and completion check | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 277 `done` outcomes [R] | Reasoning itself is the model's | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-002 | Autonomous task generation | E4 | PRESENT | S, R | `todo_write`, `task_add`, Target Loop decomposition | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 247 `todo_write`, 19 `task_add` [R] | Inside a given request | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-003 | Planning | E4 | PRESENT | S, R | PlanDAG | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 2 `plan_create`, 58 `plan_mark`; 3 plan files [R] | Few plans in total | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-004 | Generation of alternatives | E3 | PRESENT | S | `replan.py`: two or three alternatives, each validated on a copy | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | Planner tests passed [R] | 0 `plan_propose_change` executions | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Trigger a threat event |
| PLAN-005 | Hierarchical objectives | E3 | PRESENT | S | Target → criteria → tasks → subtasks; long-term vs short plans (`horizon.py`) | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | Tests [R] | No real use found | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | Medium | Run a multi-day plan with an injected failure |
| PLAN-006 | Subplans | E3 | PARTIAL | S | Task subtasks, plan inner stages (`inner.py`) | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | None | Nested plans not confirmed | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | Medium | Owner: were nested plans intended? |
| PLAN-007 | Dependencies | E4 | PRESENT | S, R | Symmetric `dependencies`/`outputs` in the DAG | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 63-node plan: 59 completed, 4 skipped [R] | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-008 | Replanning | E3 | PRESENT | S | `replan.py`; long-answer replan; course notes | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 14 `long_replan` records [R]; plan replan not observed | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | Medium | Run a multi-day plan with an injected failure |
| PLAN-009 | Prioritization | E3 | PARTIAL | S | Task order, `task_next`, message kinds | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | — | No numeric optimiser | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | Medium | Run a multi-day plan with an injected failure |
| PLAN-010 | Constraints | E3 | PRESENT | S | Plan card: people, bookings, budget, periods; `alignment.py` | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | Tests [R] | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-011 | Progress tracking | E5 | PRESENT | S, R | Checklist, plan marks, task register, `progress` use | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | See counts above [R] | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-012 | Deadlines | E3 | PRESENT | S | `DeadlineSource`, schedules, waits | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | Tests [R] | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | Medium | Run a multi-day plan with an injected failure |
| PLAN-013 | Long- and short-term objectives | E3 | PRESENT | S | `horizon.py`: constant and occasional plans | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | No constant plan identified in the three files | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | Medium | Run a multi-day plan with an injected failure |
| PLAN-014 | Decomposition | E4 | PRESENT | S, R | Target Loop, checklist, `write_long` plan | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 149 long parts, 231 long answers [R] | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-015 | Delegation | E4 | PRESENT | S, R | `spawn_subagent`, council, ACP, A2A client | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tools/extra.py`, `swarm/` | 50 subagent starts, 49 ends: 35 final, 6 error, 4 loop, 3 cancelled [R] | 0 executions of council, ACP or A2A tools | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-016 | Continuation of unfinished work | E4 | PRESENT | S, R | Open checklist gate, task register, plan resume | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 7 `todo_open` records [R] | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-017 | Recognition of unreachable objectives | E3 | PRESENT | S | Criterion state `blocked`; stop reasons `gave_up`, `stalled`; course diagnosis | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 1 `abandoned`, 25 `stopped` outcomes [R] | Mostly judged by a model | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | Medium | Run a multi-day plan with an injected failure |
| PLAN-018 | Alternative solutions | E4 | PRESENT | S, R | Course notes ask for a different approach | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `course.py`, `job/unblock.py` | 300 course checks: 139 repeated error, 72 fold, 33 streak, 32 variants, 11 standstill [R] | Success after the note not measured | 2026-11-01 (`2c09b755c`) | High | Measure the step after each note |
| PLAN-019 | Notifies the user | E4 | PRESENT | S, R | Question cards, attention, Telegram, outbox | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 144 questions shown, 43 answered; 4 `telegram_send` [R] | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-020 | Uses external information | E5 | PRESENT | S, R | Web, documents, sources | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 533 `search_web`, 734 `browse_url` [R] | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-021 | Uses internal information | E4 | PRESENT | S, R | Memory, notes, past, archives | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | 43 `knowledge_search`, 21 `search_past` [R] | — | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-022 | Initiates work without a new instruction | E4 | PARTIAL | S, R | Routines, plan events, watchers | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `scheduler.py`, `inbox.py` | 12 routine runs (7 done, 5 skipped) [R] | All 6 routines are one-shot and now disabled; each came from an earlier request | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |
| PLAN-023 | Real mechanism or simulated by prompt | E4 | PRESENT | S, R | Real data structures and code gates, with model content inside | Tool `plan_*` or Plans page → `serve/plans.py` → `planner/dag.py` → conversation carries steps | `tadamoo/planner/*`, `serve/plans.py`, `target.py`, `taskboard.py` | See above | Decomposition and verdicts are prompt-generated | Planner 2026-10-23 (`b73244f9c`), replan 10-24, target loop 10-30, task register 11-14 | High | Run a multi-day plan with an injected failure |

### C.6 Verification and quality control

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| VERIFY-001 | Verification of book chapters | E3 | PARTIAL | S, R | `longform.py` checks a long text and fixes located passages | `write_long` → parts → check → fixes | Function `chat` | 219 `write_long` calls [R] | No chapter-specific module in the harness; which text was a book is not recorded | Rewritten 2026-10-31 (`9e66e2237`) | Medium | Inspect one book job with the owner |
| VERIFY-002 | Coherence | E3 | PARTIAL | S | Longform hand-off between parts and final check | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | 149 `long_part` [R] | Judged by the model | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | Medium | Tasks with planted omissions and a known answer |
| VERIFY-003 | Narrative continuity | E2 | PARTIAL | S, U | Plan plus end of previous text as context | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | Not measured | User-reported behaviour not separately recorded | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | Low | Read a produced text |
| VERIFY-004 | File verification | E3 | PRESENT | S | Configured checks, output guards, "read before claiming" rules | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | 94 reviews: 67 ok, 27 not ok [R] | — | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | Medium | Tasks with planted omissions and a known answer |
| VERIFY-005 | Omissions | E4 | PRESENT | S, R | Objective (max 6 outcomes) against the answer | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | 153 completion send-backs since 5 Nov [R] | Before 20 Dec the check did not verify the result (roadmap rm153) | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |
| VERIFY-006 | Inconsistencies | E3 | PARTIAL | S | Evidence check of unsupported values | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | 12 `no_source` [R] | Not a general consistency checker | 2026-12-27 | Medium | Tasks with planted omissions and a known answer |
| VERIFY-007 | Repeating a failed operation | E4 | PRESENT | S, R | Retry, call repair, course notes | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | 22 `tool_repeat`, 12 engine retries [R] | — | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |
| VERIFY-008 | What triggers verification | E4 | PRESENT | S, R | A final answer of a task that is not plain conversation | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | 9 `completion_skipped` [R] | — | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |
| VERIFY-009 | Automatic or decided by the model | E4 | PRESENT | S, R | Automatic trigger by code; verdict by a model | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | No specific record extracted | Extra checks by the model are voluntary | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |
| VERIFY-010 | A real pipeline | E4 | PRESENT | S, R | Verify gate → checklist → leaked call → own question → completion → evidence → stop hooks | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | Records of each stage [R] | — | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |
| VERIFY-011 | A separate model verifies | E3 | PARTIAL | S | Function `technical` may be another provider | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | By configuration `technical` follows the primary model | Normally the same model in another slot | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |
| VERIFY-012 | Acceptance criteria | E4 | PRESENT | S, R | Objective outcomes; Target Loop criteria; plan checks | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | Send-backs cite them [R] | Written by the model from the request | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |
| VERIFY-013 | Detects its own errors | E4 | PARTIAL | S, R | As above | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | 27 failed reviews [R] | Recall unknown; "in doubt answer yes" favours false passes | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |
| VERIFY-014 | Corrective action | E4 | PRESENT | S, R | One send-back normally, then the open point is shown to the person | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | 4 `completion_open` [R] | — | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |
| VERIFY-015 | Completion vs verified completion | E3 | PRESENT | S | `NotChecked` reasons are never counted as yes | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | 26 completion tests passed [R] | — | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |
| VERIFY-016 | Hidden verification mechanisms | E3 | PRESENT | S | Stop hooks, leaked-call detection, degenerate-output check | End of turn → `agent_loop._before_end` (line 1685) → checks → send-back or finish | `completion.py`, `job/evidence.py`, `verify` hooks, technical session | 5 degenerate, 5 repetition records [R] | Code, not a hidden mind | Review 2026-11-01 (`f8abb828f`); old `review.py` replaced 2026-12-20 (`b3cdd052d`) | High | Tasks with planted omissions and a known answer |

### C.7 Errors, lessons and self-correction

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CORRECT-001 | Error detection | E5 | PRESENT | S, R | Status of each call | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | 440 `tool_error`, 80 invalid, 112 refused of about 20,600 calls [R] | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-002 | Analysis of tool calls | E4 | PRESENT | S, R | `Recorder`, `_same_error_note` | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | 139 repeated-error notes [R] | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-003 | Invalid arguments | E5 | PRESENT | S, R | Schema validation and `repair.py` | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | 80 `tool_invalid` [R] | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-004 | Missing parameters | E5 | PRESENT | S, R | Validation message names them | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | At least two global lessons are about missing arguments [R] | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-005 | Retry | E5 | PRESENT | S, R | Backoff 2 to 300 s for model faults; model-led for tools | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | 12 `engine_fault_retry` [R] | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-006 | Error classification | E3 | PRESENT | S | Signatures and kinds in `lessons.py`; client error classes | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | Signatures in lesson files [R] | Rule-based | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-007 | Persistent lessons | E4 | PRESENT | S, R | Readable Markdown, up to 120 entries | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | Project files with 3, 3, 11 and 12 sections plus a global file [R] | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-008 | Retrieval of lessons | E3 | PRESENT | S | At task start and after a failure | `_lesson_for_failure` (line 492) | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | Tests passed; injections not counted [R] | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-009 | Behavioural corrections | E3 | PARTIAL | S, I | A lesson is advice in the prompt | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | Several entries with `confirmed: 1` | No proof that behaviour changed | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | Medium | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-010 | Avoids repeating errors | E2 | PARTIAL | S, I | Loop guard stops identical calls; lessons advise | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | A lesson seen twice (`confirmed: 2`) shows at least one repetition [R] | Across sessions not demonstrated | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | Medium | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-011 | Changes of strategy | E4 | PARTIAL | S, R | Course note asks for another approach | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | 33 course cards reached the person [R] | Effect not measured | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | Medium | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-012 | Self-criticism | E3 | PRESENT | S | Diagnosis by the conversation's model; council | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | 94 reviews [R]; council never executed | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | Medium | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-013 | Recognizes wrong assumptions | E2 | UNVERIFIED | S | No dedicated detector | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | — | Left to the model | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | Medium | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-014 | Handles uncertainty | E3 | PARTIAL | S | `unclear` verdict, questions, memory confidence | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | 144 questions [R] | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | Medium | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-015 | Failure vs incomplete work | E4 | PRESENT | S, R | Outcomes `done`, `failed`, `stopped`, `corrected`, `abandoned` | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | 277 / 16 / 25 / 2 / 1 [R] | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-016 | Automatic vs manual correction | E4 | PRESENT | S, R | Both: code notes and person's corrections | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | 2 `corrected` outcomes [R] | — | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-017 | Global, user and task-specific lessons | E4 | PRESENT | S, R | Scope field; project and global files | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | Both kinds exist [R] | User-specific advice lives in memory/guidelines | Local/global split revised 2026-12-29 | High | Repeat a past failing call and see if the lesson prevents it |
| CORRECT-018 | Learns from repeated tool-call mistakes | E4 | PRESENT | S, R | `error_fix` and refusal candidates | Tool result → `_observe` → course / loop guard → `lessons.Recorder` → `lessons.md` → next task or failure | `agent_loop.py`, `course.py`, `lessons.py`, `tools/repair.py` | Lessons for `search_attachment`, `settings_read`, `task_update`, `switch_local_model` [R] | Learning means stored advice, not training | Lessons and course 2026-11-01; resolver 2026-12-29 (`1b3d54f05`) | High | Repeat a past failing call and see if the lesson prevents it |

### C.8 Autonomous programming and self-modification

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| DEV-001 | Code generation | E5 | PRESENT | S, R | `write_file`, `run_code` | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | 766 `write_file`, 2,831 `run_code` executions or errors [R] | — | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-002 | Code editing | E5 | PRESENT | S, R | `edit_file` | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | 1,536 `edit_file`; 151 failures [R] | — | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-003 | Skill generation | E4 | PRESENT | S, R | `create_skill`, `learn_*` | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `personal_skills/` | 3 `create_skill`; 2 active personal skills [R] | — | 2026-10-26 (`a1a9d5b24`) | High | One accepted proposal followed to installation in a test copy |
| DEV-004 | Skill modification | E3 | PRESENT | S | Skill store, guided learning and editor | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | Not counted | — | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | Medium | One accepted proposal followed to installation in a test copy |
| DEV-005 | Script generation | E5 | PRESENT | S, R | `run_code`, `shell_command` | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | 3,441 `shell_command` [R] | — | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-006 | Python automation | E5 | PRESENT | S, R | `run_code` | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | As above | Code runs with the user's rights ("free" level) | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-007 | Script reuse | E3 | PARTIAL | S | Personal skills; `learned/` recipes | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | `learned/` folder empty; 0 `use_skill` executions [R] | Learned recipes only in capture phase | 2026-12-15 (`0b40fabd6`) | High | One accepted proposal followed to installation in a test copy |
| DEV-008 | Capability development | E3 | PARTIAL | S | `self_propose_capability`, mods, connectors | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | 0 executions of `self_propose_capability` and `make_mod` in the user's ledgers [R] | — | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-009 | Analysis of its own source | E4 | PRESENT | S, R, D | Study reads with a 40-read budget | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | 220 `self_author` and 9 `self_judge` calls, all on 20 Dec 2026 [R] | One day only | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-010 | Improvement proposals | E4 | PRESENT | S, R, D | Proposal reviewed by a judge model | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | Container test: code proposed in 84 of 120 runs [D] | — | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-011 | Autonomous source changes | E3 | PARTIAL | S, G | Applied only in a copy after acceptance | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | No accepted-proposal commit found, only synchronisation commits [G] | Reporting switch is currently off | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-012 | User approval | E3 | PRESENT | S | Two explicit yes in the chain | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | No specific record extracted | Outside the chain, at level `auto`, the code does not stop a source edit | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-013 | Git checkpoints | E3 | PRESENT | S, G | Chained branches in `selfgit.py`; file checkpoints | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | 1,066 `checkpoint` records [R]; Self-Sync commits [G] | — | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-014 | Rollback | E3 | PRESENT | S | `selfgit` take-back; `bin.prev`; `rewind.py` | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | Unit tests exist; not run for release | — | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | Medium | One accepted proposal followed to installation in a test copy |
| DEV-015 | Recompile | E3 | PRESENT | S | `local_release` rebuilds what changed | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | Release history has 20 rows [R] | Engine code is not writable by the study | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-016 | Installation and restart | E4 | PRESENT | S, R | `local_release`, `restart.py`, supervisor | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | Release history [R] | Who started each release (person, assistant or TaDaMoo) is not shown | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | Medium | Owner or log to identify the initiator |
| DEV-017 | Post-change validation | E3 | PRESENT | S | Tests in the copy; new version tried on another port before the swap | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | No specific record extracted | — | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-018 | Separation of analysis from implementation | E3 | PRESENT | S | Author and judge are separate functions; study cannot write | `self_report_limit` → person's yes → `selfstudy` → judge → person's yes → `selfgit.apply` in the copy → `local_release` | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | 220 / 9 calls [R] | By default both follow the primary model | 2026-12-20/21 (`d6d0490af`, `6d7d31660`, `4c0f93ef8`, `9848d8e67`) | High | One accepted proposal followed to installation in a test copy |
| DEV-019 | Reported event: proposed a change to its own source, asked permission, scripted rebuild, shutdown, restart | E4 | PARTIAL, EMERGENT | D, G | General tools at the time; dedicated chain only later | 7 Dec: `read_file`/`search_code` → diagnosis → code → question | `selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `local_release.py` | Reading, proposal and question confirmed for 7 Dec; the fix later entered as `f21913ff6` [D, G] | The five-step rebuild/restart procedure was **not found** in the indexed conversations | Before the self-development chain existed | High | Title or phrase of that conversation |

### C.9 External actions

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ACTION-001 | Browser automation | E5 | PRESENT | S, R | `browser_*` tools | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | 489 `browser_click`, 198 `browser_open`, 75 `browser_type` [R] | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Mock sites; real transactions need the owner |
| ACTION-002 | Real Chrome | E4 | PRESENT | S, R | `browser_shared.py`: one Chrome, one window per conversation | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | Sessions of 28–29 Dec used the browser [R] | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Mock sites; real transactions need the owner |
| ACTION-003 | agent-browser | E4 | PRESENT | S, R | `browser_ab.py`, vendored program | Tool call → permission gate → driver → page, app or service → result fenced as data | `third_party/agent-browser` | Default when found; per-call backend not counted | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | Medium | Mock sites; real transactions need the owner |
| ACTION-004 | CDP control | E3 | PRESENT | S | TaDaMoo's own driver; `--browser-cdp-url` | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | Tests exist | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Mock sites; real transactions need the owner |
| ACTION-005 | Navigation | E5 | PRESENT | S, R | `browser_open`, `browse_url` | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | 181 `browse_url` failures of 734 [R] | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Mock sites; real transactions need the owner |
| ACTION-006 | Form filling | E4 | PRESENT | S, R | `browser_type`, `browser_select`, `browser_upload` | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | Job-application and publishing sessions [R] | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Mock sites; real transactions need the owner |
| ACTION-007 | Web research | E5 | PRESENT | S, R | `search_web`, `browse_url`, `research/` | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | 533 searches [R] | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Mock sites; real transactions need the owner |
| ACTION-008 | E-mail | E2 | PARTIAL | S, D | Plan source reads IMAP read-only; a mail connector was used on 7 Dec | Tool call → permission gate → driver → page, app or service → result fenced as data | External connector and credentials | Diary/incident mention only [D] | No SMTP or send tool in the harness code | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Which mail connector is authorised now |
| ACTION-009 | Telephone communication | E4 | PARTIAL | S, R | `phone_*` tools, `voice/callbridge` | Tool call → permission gate → driver → page, app or service → result fenced as data | Android phone, Bluetooth radio, voice service | 30 outgoing records: 8 completed, 22 without conversation [R] | 0 `phone_call` in the conversation ledgers: calls took another path. No incoming call recorded | Bumble radio 2026-12-13 (`30186a7d8`) | High | A consented call |
| ACTION-010 | Restaurant reservations | E1 | UNVERIFIED | S | No dedicated code; possible through phone or browser | Tool call → permission gate → driver → page, app or service → result fenced as data | Phone, person's consent | None found | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | Medium | A consented booking |
| ACTION-011 | Flight research and booking | E1 | UNVERIFIED | S | Generic web and browser only | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | None found | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | Medium | Mock sites; real transactions need the owner |
| ACTION-012 | Hotels | E1 | UNVERIFIED | S | Generic only | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | None found | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | Medium | Mock sites; real transactions need the owner |
| ACTION-013 | Event tickets | E1 | UNVERIFIED | S | Generic only | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | None found | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | Medium | Mock sites; real transactions need the owner |
| ACTION-014 | Administrative tasks | E3 | PARTIAL | S, R | Generic browser and desktop | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | Job-application sessions are the nearest case [R] | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | Medium | Mock sites; real transactions need the owner |
| ACTION-015 | Online orders | E2 | UNVERIFIED | S | `request_payment`, vault, limits | Tool call → permission gate → driver → page, app or service → result fenced as data | Payment system configured by the person | 0 `request_payment`; no payment system configured [R] | — | Payments 2026-10-23 | High | Needs credentials and consent |
| ACTION-016 | External APIs | E4 | PRESENT | S, R | Connectors, MCP, `run_code` | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | 98 `call_capability` [R] | — | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Mock sites; real transactions need the owner |
| ACTION-017 | CAPTCHA | E3 | PARTIAL | S | Detected in the page and handed to the person; no solver found | `browser.py:304–314` → `browser_person` card | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | Not counted | By design, a person solves it | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Mock page with a challenge |
| ACTION-018 | Hybrid browser and CAPTCHA mechanism | E3 | PRESENT | S | Agent pauses, person acts in the same window, agent goes on | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | Diary reports it installed on 25 Dec [D] | Not observed here | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | Medium | Mock sites; real transactions need the owner |
| ACTION-019 | User approval | E4 | PRESENT | S, R | Levels, named exceptions, cards | Tool call → permission gate → driver → page, app or service → result fenced as data | `permissions.py`, `rule_of_two.py` | Chat, voice and Telegram are at `auto` [R] | At `auto` most calls do not ask | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Mock sites; real transactions need the owner |
| ACTION-020 | Transaction safety | E3 | PARTIAL | S | Broker with signed state and hash-chained ledger; masked secrets | Tool call → permission gate → driver → page, app or service → result fenced as data | `payments_broker.py` | Never used [R] | Some payment checks were removed by the owner (2026-10-27, `f21014887`) | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | High | Mock sites; real transactions need the owner |
| ACTION-021 | Recovery | E3 | PRESENT | S | Interrupted-call note, retries, course checks | Tool call → permission gate → driver → page, app or service → result fenced as data | `browser.py`, `browser_ab.py`, `computer/`, `permissions.py`, `vault.py` | No specific record extracted | An external effect cannot be undone | Browser 2026-10-25 (`f1f84ad83`); agent-browser 11-16 (`77521dcd0`); shared Chrome 12-25 (`bda6b385a`) | Medium | Mock sites; real transactions need the owner |

### C.10 Voice, avatar, persona, telephony

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| VOICE-001 | Voice input | E4 | PRESENT | S, R | Voice gateway, dictation | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | 41 voice conversations indexed (11 Nov–10 Dec) [R] | None indexed after 10 Dec | Voice service 2026-11-08 (`ef4788067`) | High | Live voice session with the owner |
| VOICE-002 | Voice output | E4 | PRESENT | S, R | TTS engines | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | 1,000 `voice` model calls [R] | — | Voice service 2026-11-08 (`ef4788067`) | High | Live voice session with the owner |
| VOICE-003 | Local voice models | E4 | PRESENT | S, R | Engines under `voice/` | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | 387 MB of voice data; XTTS and others in the diary [R, D] | — | Voice service 2026-11-08 (`ef4788067`) | Medium | Live voice session with the owner |
| VOICE-004 | Cloud voice models | E2 | PRESENT | S | `cloud_speech.py` | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | Provider key | No use found | — | Voice service 2026-11-08 (`ef4788067`) | Medium | Live voice session with the owner |
| VOICE-005 | Speech to text | E4 | PRESENT | S, R | `stt_client.py` | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | Implied by voice conversations | Accuracy not measured | Voice service 2026-11-08 (`ef4788067`) | High | Live voice session with the owner |
| VOICE-006 | Text to speech | E4 | PRESENT | S, R | `tts_client.py` | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | As above | — | Voice service 2026-11-08 (`ef4788067`) | High | Live voice session with the owner |
| VOICE-007 | Real-time conversation | E3 | PRESENT | S | `duplex_engine.py`, `interruption.py`, `smart_turn.py` | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | Latency not measured | — | 2026-11-08/09 | Medium | Live voice session with the owner |
| VOICE-008 | Avatar | E3 | PRESENT | S | `avatar_*`, mobile and web renderers | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | Not observed | — | Voice service 2026-11-08 (`ef4788067`) | Medium | Live voice session with the owner |
| VOICE-009 | Persona selection | E4 | PRESENT | S, R | Web menu, voice settings, phone settings | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | Voice persona is set to "shan" [R] | — | 2026-11-08 | High | Live voice session with the owner |
| VOICE-010 | Persona persistence | E4 | PRESENT | S, R | `personas/<slug>/persona.json` and encrypted memory | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | Files present [R] | — | Voice service 2026-11-08 (`ef4788067`) | High | Live voice session with the owner |
| VOICE-011 | Context shared between voice and text | E3 | PARTIAL | S | `HarnessBrain` uses an ordinary conversation; `DirectBrain` keeps its own short history | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | Voice conversations are in the past index [R] | A direct-brain exchange is not an agent session | Voice service 2026-11-08 (`ef4788067`) | High | Live voice session with the owner |
| VOICE-012 | Smartphone integration | E3 | PRESENT | S | Flutter app, remote devices | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | Tailscale or LAN | App released [D] | — | 2026-10-26 | High | Live voice session with the owner |
| VOICE-013 | Telephone calls | E4 | PARTIAL | S, R | See ACTION-009 | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | 8 completed outgoing calls [R] | — | Voice service 2026-11-08 (`ef4788067`) | High | Live voice session with the owner |
| VOICE-014 | Android integration | E3 | PRESENT | S | `mobile/`, `mobile/wear`, `android/dialer` | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | Releases listed in the diary [D] | — | Voice service 2026-11-08 (`ef4788067`) | High | Live voice session with the owner |
| VOICE-015 | Voice-specific prompts | E3 | PRESENT | S | `direct_system_prompt`, `voice_style.instructions`, call instructions | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | — | — | Voice service 2026-11-08 (`ef4788067`) | High | Live voice session with the owner |
| VOICE-016 | Time and date awareness | E4 | PRESENT | S, R, G | `local_time_line`: date, 24-hour time, part of the day, zone | Added before each request (`agent_loop.py:405`; `brains.py:142`) | `voice/service.py`, `voice/callbridge/*`, `personas.py` | Notes with the date line found in retained histories [R] | Direct brain told the time only since 2026-12-09 (`2ab8bc0d3`) | Harness 2026-10-26 (`d43a594fe`) | High | Live voice session with the owner |
| VOICE-017 | Differences between voice and text | E3 | PRESENT | S | Shorter style, spoken error lines, questions by voice only for some confirmations | Microphone/phone → STT → brain (`direct` or `harness`) → TTS → speaker/avatar | `voice/service.py`, `voice/callbridge/*`, `personas.py` | — | — | Voice service 2026-11-08 (`ef4788067`) | High | Live voice session with the owner |
| VOICE-018 | Bedtime suggestion by persona Shan | E5 | EMERGENT | S, R, I | No explicit rule found; see EMERGENT-001 | Time line + persona + learned notes → model | `voice/service.py`, `voice/callbridge/*`, `personas.py` | Rest/bed phrases by the assistant in 13 of 41 voice conversations; in 10 of them before any indexed mention of tiredness by the person [R] | Phrase matching, not reading; may include ordinary good-nights | Voice service 2026-11-08 (`ef4788067`) | High for occurrence, Medium for cause | A/B: time line off, persona memory off |

### C.11 Tools, MCP and plugins

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TOOLS-001 | MCP client | E4 | PRESENT | S, R | `mcp_client.py`: stdio and Streamable HTTP | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | 98 `call_capability` (skills, plugins and MCP together) [R] | 0 direct `mcp_call` | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-002 | MCP server | E0 | MISSING | S, G | No code exposing TaDaMoo as an MCP server was found | — | — | — | `serve/mcp.py`, removed 2026-10-06 (`79b9840e5`), was a client too | Not a regression | High | Owner: was a server intended? |
| TOOLS-003 | Registration | E3 | PRESENT | S | `registry.register`, connectors, imports | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | No specific record extracted | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-004 | Discovery | E4 | PRESENT | S, R | `find_capability`, `find_online_capability` | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | 4 `find_online_capability` [R] | — | 2026-10-25 | High | A mock MCP server exercised through a live session |
| TOOLS-005 | Invocation | E5 | PRESENT | S, R | Agent loop | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | About 20,000 executed calls [R] | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-006 | Schemas | E5 | PRESENT | S, R | JSON schema per tool | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | No specific record extracted | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-007 | Argument validation | E5 | PRESENT | S, R | Validation and repair | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | 80 invalid calls caught [R] | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-008 | Permissions | E5 | PRESENT | S, R | `permissions.py` | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | 112 refusals, 7 denials, 20 role denials [R] | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-009 | Plugins and mods | E3 | PRESENT | S | `mods/`, `plugin_runtime` | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | 0 `make_mod` [R] | — | 2026-11-30 (`1e61faab2`) | High | A mock MCP server exercised through a live session |
| TOOLS-010 | Skills discovery | E3 | PRESENT | S | Capability tree, skill manager | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | No specific record extracted | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-011 | Skills loading | E3 | PRESENT | S | `load_capability`, `load_skill` | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | 0 `load_skill`; `load_capability` not counted [R] | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | Medium | A mock MCP server exercised through a live session |
| TOOLS-012 | Skills execution | E4 | PRESENT | S, R | Skill scripts through shell and `call_capability` | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | Nine conversations started with the job-application skill [R] | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-013 | Skills generation | E4 | PRESENT | S, R | See DEV-003 | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | 3 `create_skill` [R] | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-014 | Skills reuse | E4 | PRESENT | S, R | Personal skills folder | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | Same skill used in nine conversations [R] | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-015 | Error handling | E5 | PRESENT | S, R | See CORRECT | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | No specific record extracted | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-016 | Availability across models and sessions | E4 | PRESENT | S, R | Same registry for each provider | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | Several providers used by `executor` [R] | Depends on the provider's tool support | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-017 | Dynamic configuration | E3 | PRESENT | S | `capstate`, tool switches, `settings_*` tools | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | 0 `settings_change` [R] | The tool list stays fixed inside a session | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-018 | Descriptions included in prompts | E3 | PRESENT | S | Definitions or one-line list | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | No specific record extracted | One defective description: `self_status` ("…and the Use it to check…") | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-019 | Background agents | E4 | PRESENT | S, R | Subagents, jobs | Model → `ParsedCall` → repair/validation → permission → tool → fenced result → ledger | `tools/registry.py`, `mcp_client.py`, `capabilities.py`, `connectors/` | 50 starts [R] | — | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | High | A mock MCP server exercised through a live session |
| TOOLS-020 | List of actual tools | E3 | PRESENT | S | Appendix A | — | — | 124 distinct names seen in ledgers [R] | Static extraction; some names are built at run time | Tool registry and MCP client 2026-10-23 (`dd5e524a7`) | Medium | `/tools` in a live session |

### C.12 Agent-to-agent and multi-agent

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A2A-001 | A2A client | E3 | PRESENT | S, G | `a2a.py`, tool `ask_a2a_agent` | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | 0 executions; one agent address configured [R] | No streaming, files or reply to an input request | Claimed date of about 25 Oct **confirmed** | High | Two isolated instances on test data folders |
| A2A-002 | A2A server | E4 | PRESENT | S, R, G | Protocol 1.0, HTTP+JSON | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | Conversations keyed `a2a:` in `external-agent.json`; 28 tests passed [R] | No streaming, push or extended card | Claimed date of about 15 Dec **confirmed** | High | Two isolated instances on test data folders |
| A2A-003 | Agent registration | E3 | PARTIAL | S | Addresses entered by the person; keys per client | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | No specific record extracted | No registry service | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-004 | Agent discovery | E3 | PARTIAL | S | Agent Card at `/.well-known/agent-card.json` | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | No specific record extracted | No network search | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-005 | Communication | E4 | PRESENT | S, R | `message:send` | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | As A2A-002 | — | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-006 | Task creation | E4 | PRESENT | S, R | `Tasks.add` | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | As A2A-002 | At most 6 running per client (`RUNNING`) | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-007 | Delegation | E3 | PARTIAL | S | Client tool; server accepts | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | No outgoing use found | — | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-008 | Status | E3 | PRESENT | S | `GET /a2a/tasks/{id}` | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | Tests [R] | — | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-009 | Completion | E3 | PRESENT | S | Artifacts as text and file links | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | Tests [R] | — | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-010 | Task persistence | E3 | MISSING | S, D | `Tasks._by_id` is an in-memory dictionary, 200 tasks, 24 h | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | No specific record extracted | Lost at server restart; the document says so too | Claim **confirmed** | High | Two isolated instances on test data folders |
| A2A-011 | Task recovery | E3 | PARTIAL | S | Conversation mapping survives, the task does not | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | Mapping file present [R] | A client polling after a restart gets no task | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Restart a test server during a task |
| A2A-012 | Authentication | E3 | PRESENT | S | Optional bearer key, stored hashed; permission sets | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | A key is currently required [R] | Optional by the owner's choice | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-013 | Transport | E3 | PRESENT | S | HTTP+JSON; network scopes | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | This PC and Tailscale enabled [R] | TLS not provided by this module | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-014 | Asynchronous work | E3 | PRESENT | S | Answer `WORKING` or wait with `blocking` | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | Tests [R] | Polling only | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-015 | Orchestration | E3 | PARTIAL | S | `swarm/`, council, session tools | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | Subagents used; council, ACP, A2A not [R] | — | Swarm 2026-10-23 (`f80cdef39`) | High | Two isolated instances on test data folders |
| A2A-016 | Shared context | E3 | PARTIAL | S | Subagents receive a prompt and share the workspace | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | No specific record extracted | No shared context between instances | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | Medium | Two isolated instances on test data folders |
| A2A-017 | Cross-agent memory | E2 | PARTIAL | S | Local sessions share stores | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | No specific record extracted | Nothing shared between separate instances | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-018 | Permissions | E3 | PRESENT | S | Sets Full, Autonomous, Read only | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | Tests [R] | A skill limit names the task, it does not block other tools | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-019 | Failure handling | E3 | PRESENT | S | Task states, cancel | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | 6 subagent errors, 4 loops recorded [R] | — | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | High | Two isolated instances on test data folders |
| A2A-020 | Independent TaDaMoo instances cooperating | E2 | UNVERIFIED | S | Client and server share the protocol | Remote program → `/a2a/message:send` → `Tasks` → `external_agent` → conversation → artifacts | `serve/a2a_server.py`, `tadamoo/a2a.py`, `netscope.py` | None found | — | Client 2026-10-25 (`091e1ea81`); server 2026-12-15 (`74d07f40f`) | Medium | Two isolated instances on test data folders |

### C.13 Models and providers

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| MODEL-001 | Local models | E5 | PRESENT | S, R | Basalt engine | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | 17,068 + 3,531 calls on two local models [R] | No model loaded at the time of the check | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-002 | Cloud models | E5 | PRESENT | S, R | Provider types | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | 4,408 + 3,817 + 1,301 calls [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-003 | OpenAI | E3 | PRESENT | S | Types `openai`, `codex_oauth`, `codex_cli` | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | Not configured, no calls [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Needs credentials |
| MODEL-004 | Anthropic | E3 | PRESENT | S | Types `claude`, `anthropic_compat`, `claude_cli` | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | Not configured, no calls [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Needs credentials |
| MODEL-005 | Gemini | E2 | PARTIAL | S | Types `gemini`, `gemini_oauth`, `antigravity` | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | No calls [R] | A note in the code says the OAuth plan route is no longer accepted by Google | Routed client 2026-10-24 (`ca43fb023`) | Medium | Needs credentials |
| MODEL-006 | Other providers | E4 | PRESENT | S, R | 37 types in the base table; the decision engines are added elsewhere | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | Alibaba, Z.AI, Jev and a local decision model configured [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-007 | Discovery | E3 | PRESENT | S | `llm/probe.py`, model lists | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | No specific record extracted | — | Routed client 2026-10-24 (`ca43fb023`) | Medium | Same task on two providers |
| MODEL-008 | Selection | E4 | PRESENT | S, R | Per function assignment | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | 19 assignments [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-009 | Switching | E4 | PRESENT | S, R | `engine_switch.py`, `switch_local_model` | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | 2 tool uses; last switch had 9 steps [R] | — | 2026-12-20 (`d2f6e2aaa`) | High | Same task on two providers |
| MODEL-010 | Routing | E5 | PRESENT | S, R | Functions; request router | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | Usage split by function and provider [R] | 73% of log rows have no function | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-011 | Subscriptions | E4 | PRESENT | S, R | Plan endpoints and CLI/OAuth types | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | Subscription endpoints in use [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-012 | Token factories | E2 | PRESENT | S | Nebius, DeepInfra, SiliconFlow, Together, Fireworks, others | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | No calls [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-013 | Local servers | E4 | PRESENT | S, R | vLLM, llama.cpp, custom | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | No specific record extracted | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-014 | LM Studio | E3 | PRESENT | S | Type `lmstudio` | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | A provider with **id** `lmstudio` is in fact a cloud Qwen entry, so its 69 calls prove nothing about LM Studio [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-015 | Ollama | E1 | MISSING | S | No own type; reachable as `openai_compat` in principle | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | None | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-016 | Tool support | E4 | PRESENT | S, R | OpenAI and Anthropic translation | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | Tool-using `executor` calls ran on three cloud providers; local calls are logged without a function [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-017 | Vision | E4 | PRESENT | S, R | `analyze_image`, function `vision` | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | 613 `analyze_image` [R] | Depends on the model | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-018 | Multimodal | E3 | PARTIAL | S | Images as input; audio through the voice service | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | No specific record extracted | No single model path for audio | Routed client 2026-10-24 (`ca43fb023`) | Medium | Same task on two providers |
| MODEL-019 | Context window | E4 | PRESENT | S, R | Per provider and per engine | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | Windows configured per provider [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-020 | Inference parameters | E3 | PRESENT | S | Per function, conversation and persona | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | No specific record extracted | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-021 | Sampling | E3 | PRESENT | S | As above | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | No specific record extracted | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-022 | Retry | E5 | PRESENT | S, R | Client and loop | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | 12 engine retries [R] | — | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-023 | Fallback | E3 | REPLACED | S, G | No silent change: the person chooses (`Handover`) | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | No specific record extracted | Without a person the call stays where it was pointed | Automatic failover withdrawn 2026-12-20 | High | Same task on two providers |
| MODEL-024 | Model-specific prompts | E3 | PARTIAL | S | Route profiles, reasoning translation, chat formats in the server | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | No specific record extracted | — | Routed client 2026-10-24 (`ca43fb023`) | Medium | Same task on two providers |
| MODEL-025 | Cost and token tracking | E5 | PARTIAL | S, R | `usage.py`: tokens per call | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | 38,565 rows since late Nov [R] | Tokens, not money | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |
| MODEL-026 | Performance tracking | E3 | PRESENT | S | Metrics, `bench/` | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | 7,942 rows from benchmarks [R] | No benchmark run in this study | Routed client 2026-10-24 (`ca43fb023`) | Medium | Same task on two providers |
| MODEL-027 | Provider-independent architecture | E4 | PARTIAL | S, R | One client interface | Function → `functions.py` → registry route → `RoutedClient` → local engine or provider dialect | `llm/client.py`, `llm/store.py`, `llmswitch/providers.py` | Work done on at least three providers [R] | Side slot, engine sampling and VRAM features are local only | Routed client 2026-10-24 (`ca43fb023`) | High | Same task on two providers |

### C.14 Hardware and local execution

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| HARDWARE-001 | Offline operation | E3 | PARTIAL | S, I | Local engine, tools and memory need no network | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | Not tested offline | Web, cloud and some downloads need it | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | Medium | Run with the network off |
| HARDWARE-002 | Local tool execution | E5 | PRESENT | S, R | Shell, files, code | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | Ledgers [R] | — | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | High | Measurements are the owner's |
| HARDWARE-003 | Local inference | E5 | PRESENT | S, R | Basalt-Plus engine | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | Usage log [R] | sm_120 (Blackwell) scope for the engine | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | High | Measurements are the owner's |
| HARDWARE-004 | CPU and GPU awareness | E3 | PRESENT | S | `machine.json`, loader plan | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | File present [R] | — | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | High | Measurements are the owner's |
| HARDWARE-005 | VRAM and RAM awareness | E3 | PRESENT | S | Broker, elastic cache, explorer | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | No specific record extracted | — | 2026-11-11 (`de423a206`) | High | Measurements are the owner's |
| HARDWARE-006 | Monitoring | E4 | PRESENT | S, R | Metrics, `netwatch` | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | 19.7 MB of netwatch log [R] | — | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | High | Measurements are the owner's |
| HARDWARE-007 | Telemetry | E3 | PRESENT | S | Local statistics | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | No specific record extracted | No outward telemetry was looked for exhaustively | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | Medium | Network trace |
| HARDWARE-008 | Power saving | E3 | PRESENT | S | `energy.py`, `llm/power.py` | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | No specific record extracted | Savings not measured | 2026-10-25 | Medium | Measurements are the owner's |
| HARDWARE-009 | Idle handling | E3 | PRESENT | S | Idle unload times; no autoload at start | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | No model loaded now [R] | — | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | High | Measurements are the owner's |
| HARDWARE-010 | Background processes | E4 | PRESENT | S, R | Supervisor service, voice service, workers | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | Ports 7232 and 7233 answered [R] | — | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | High | Measurements are the owner's |
| HARDWARE-011 | Server management | E4 | PRESENT | S, R | Windows service, tray, setup | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | Service answering [R] | — | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | High | Measurements are the owner's |
| HARDWARE-012 | Load and unload of models | E4 | PRESENT | S, R | Router, engine switch | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | Switch record [R] | — | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | High | Measurements are the owner's |
| HARDWARE-013 | Hardware-dependent features | E3 | PRESENT | S | Avatar, video, OCR and embeddings | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | No specific record extracted | — | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | Medium | Measurements are the owner's |
| HARDWARE-014 | Scalability | E2 | PARTIAL | S | Slots, second GPU as expert tier | Server → engine process → GPU/RAM; brokers and monitors around it | `serve/`, `src/`, `vram_broker.py`, `supervisor.py` | Not measured | One host; no cluster | Engine 2026-09-24; loader and supervisor 2026-10-12 (`05cb428b2`) | Medium | Measurements are the owner's |
| HARDWARE-015 | RTX 30 to 5090 throughput figures | E0 | UNVERIFIED | U | — | — | — | None collected | Claims only; the engine's declared scope is Blackwell, which excludes RTX 30 and 40 | — | High | Owner's benchmark runs |

### C.15 User interface and multimodality

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| UI-001 | Chat | E5 | PRESENT | S, R | `chat.js`, `agentchat.js`, desktop, mobile | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | 2,137 indexed user pieces [R] | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | High | Open each view with the owner |
| UI-002 | Inline graphics | E3 | PRESENT | S | Diagrams, visuals, MCP Apps | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | No specific record extracted | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | Medium | Open each view with the owner |
| UI-003 | Charts | E3 | PRESENT | S | Inline SVG on converter pages; Mermaid in answers | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | No specific record extracted | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | Medium | Open each view with the owner |
| UI-004 | Images | E4 | PRESENT | S, R | `show_image`, attachments, outputs | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | 645 PNG among outputs; 7 `generate_image` [R] | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | High | Open each view with the owner |
| UI-005 | Video | E3 | PARTIAL | S, R | `generate_video`, `make_newscast` | Browser/app → `serve/handler.py` API → session events → renderers | External LTX program, GPU | 1 `generate_video`, 17 `make_newscast` calls [R] | A diary entry of 30 Nov says the final video did not exist | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | Medium | Open each view with the owner |
| UI-006 | Files | E5 | PRESENT | S, R | Output store and download | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | 1,330 output files [R] | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | High | Open each view with the owner |
| UI-007 | Documents | E4 | PRESENT | S, R | Word, Excel, PowerPoint, PDF tools | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | 127 `read_document`; 0 `docx_create` [R] | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | High | Open each view with the owner |
| UI-008 | Structured outputs | E3 | PRESENT | S | JSON schema calls, tables | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | 665 JSON outputs [R] | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | Medium | Open each view with the owner |
| UI-009 | Rich rendering | E3 | PRESENT | S | Markdown, code, diagrams | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | No specific record extracted | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | High | Open each view with the owner |
| UI-010 | Tool activity visible | E3 | PRESENT | S | Event stream, ledger view | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | No specific record extracted | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | High | Open each view with the owner |
| UI-011 | Task visibility | E3 | PRESENT | S | `tasks.js`, roadmap | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | No specific record extracted | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | High | Open each view with the owner |
| UI-012 | Agent visibility | E3 | PRESENT | S | Subagent and session views, A2A page | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | No specific record extracted | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | Medium | Open each view with the owner |
| UI-013 | Memory visibility | E3 | PRESENT | S | `memories.js`, `personas.js`, `lessons.js` | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | No specific record extracted | The person sees and edits notes | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | High | Open each view with the owner |
| UI-014 | Avatar | E3 | PRESENT | S | `voiceavatar.js`, mobile renderers | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | No specific record extracted | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | Medium | Open each view with the owner |
| UI-015 | Voice interface | E3 | PRESENT | S | `voicetab.js` and others | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | No specific record extracted | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | High | Open each view with the owner |
| UI-016 | Connection between UI and runtime | E3 | PRESENT | S | Events by polling/stream | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | No specific record extracted | Not driven through the UI in this study | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | Medium | GUI run |
| UI-017 | Connection between UI and tools | E3 | PRESENT | S | Cards for questions, permissions, payments, human help | Browser/app → `serve/handler.py` API → session events → renderers | `serve/web/*`, `mobile/`, `tools/windows/desktop` | 144 questions shown [R] | — | Web pages from Oct 2026; Flutter app 2026-10-26 (`d7e889f91`) | High | Open each view with the owner |

### C.16 Projects reported by the user

| Claim ID | Capability (original claim) | Ev. | Status | Kind | Implementation | Execution path | Dependencies | Runtime evidence | Limitations | Historical changes | Confidence | Verification gap |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| PROJECT-001 | Patents and OCR | E4 | PARTIAL | S, R | `read_document`, archives, `rag/ingest` | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | 5 conversations in a patent folder: 54 document reads, 14 archive searches [R] | Comparison tests of 11–12 Nov; correctness not judged | Evidence starts 2026-11-05 | High | Owner to point to the deliverables |
| PROJECT-002 | AI news / newscasts | E4 | PARTIAL | S, R | `newscast/`, plan with 63 nodes | Ordinary conversation, plan or skill → tools → files | LTX program, voices | 59 nodes completed, 4 skipped; 17 `make_newscast` [R] | Later rehearsal stopped at the video stage [D] | Moved to a separate skill in Nov 2026 | High | Owner to point to the deliverables |
| PROJECT-003 | Hungarian-language content | E3 | PARTIAL | S, D | Language check, newscast journalists | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | Diary only [D] | — | Evidence starts 2026-11-05 | Medium | Owner to point to the deliverables |
| PROJECT-004 | Large documents | E4 | PRESENT | S, R | `longform.py`, `write_long` | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | One published text of about 26,000 words is recorded in a lesson [R] | — | Evidence starts 2026-11-05 | High | Owner to point to the deliverables |
| PROJECT-005 | Encyclopedic research | E4 | PRESENT | S, R | Web research plus long writing | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | Conversations of 29–31 Dec [R] | Quality not judged | Evidence starts 2026-11-05 | High | Owner to point to the deliverables |
| PROJECT-006 | Sumerian mythology | E4 | PRESENT | R | Same mechanisms | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | Dedicated document and workspace folder [R] | — | Evidence starts 2026-11-05 | High | Owner to point to the deliverables |
| PROJECT-007 | Books and novels | E4 | PRESENT | R | `write_long`, file tools | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | A novel file and 17 `write_long` calls in one conversation [R] | Share of human editing unknown | Evidence starts 2026-11-05 | Medium | Owner to point to the deliverables |
| PROJECT-008 | KDP publishing | E4 | PARTIAL | R, D | Browser and desktop use, routine | Ordinary conversation, plan or skill → tools → files | Owner's account | One book sent for review on 28 Dec [D]; four follow-up routine conversations [R] | Several attempts were needed | Evidence starts 2026-11-05 | High | Owner to point to the deliverables |
| PROJECT-009 | Job applications | E4 | PARTIAL | R, D | External skill "jobster" | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | 9 conversations on 10 Dec [R] | Submission outcome not established | Evidence starts 2026-11-05 | High | Owner to point to the deliverables |
| PROJECT-010 | Unity and games | E3 | PARTIAL | R | General coding | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | One Meta Quest game conversation: 37 `write_file` [R]; a game test folder with 12 lessons | No Unity-specific module | Evidence starts 2026-11-05 | Medium | Owner to point to the deliverables |
| PROJECT-011 | Software development | E5 | PRESENT | S, R | Coding tools | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | Several workspaces [R] | — | Evidence starts 2026-11-05 | High | Owner to point to the deliverables |
| PROJECT-012 | Long research | E4 | PRESENT | S, R | Web tools, routines, compaction | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | 370 compactions [R] | — | Evidence starts 2026-11-05 | High | Owner to point to the deliverables |
| PROJECT-013 | Interrelated documents | E3 | PARTIAL | S | Archives (RAG) | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | 43 `knowledge_search` [R] | Explicit cross-document links not verified | Evidence starts 2026-11-05 | Medium | Owner to point to the deliverables |
| PROJECT-014 | Long autonomous tasks | E4 | PRESENT | S, R | Unattended mode, plans | Ordinary conversation, plan or skill → tools → files | Agent loop, skills, rag, longform, browser | 122 `shell_command` and 48 `run_code` in one two-turn conversation [R] | A 30 Nov run stopped before the end [D] | Evidence starts 2026-11-05 | High | Owner to point to the deliverables |

### C.17 Emergent behaviours (§4.17)

EMERGENT-001 to EMERGENT-012 are the twelve examples of the brief; 013 to 016 were found in this study. Their full rows, with all fields, are in [section D](#d-emergent-behaviour-register).

### C.18 Totals

| Evidence level | Claims |
|---|---|
| E0 | 2 |
| E1 | 5 |
| E2 | 15 |
| E3 | 127 |
| E4 | 107 |
| E5 | 39 |

| Status (a claim may have two) | Claims |
|---|---|
| PRESENT | 218 |
| PARTIAL | 64 |
| UNVERIFIED | 8 |
| EMERGENT | 4 |
| MISSING | 3 |
| REPLACED | 1 |

295 claims, plus the emergent register and the 25 extra capabilities of section H. DEGRADED, REGRESSED and DISCONNECTED were considered and not assigned: no case met their definition.

---

## D. Emergent behaviour register

Classes: **A** programmed · **B** produced by prompt · **C** contextual, from memory and inputs · **D** several components together · **E** unknown.

### D.1 EMERGENT-001 in detail: the bedtime suggestion

| Question | Answer |
|---|---|
| 1. What was observed? | The assistant uses phrases such as "go to sleep", "go to bed", "rest" in voice conversations |
| 2. Is there evidence? | Yes. 13 of 41 indexed voice conversations (11 November to 10 December). Also two text conversations, and one of 30 December that is a review of past sessions and is excluded |
| 3. Is there an explicit rule? | None found in the Python and web code or the documentation, by searching Italian and English terms. The persona file contains none of the related words searched for |
| 4. Which components take part? | Local-time line, persona text, persona's learned notes, personal memory, the model |
| 5. What is the mechanism? | The model receives date, 24-hour time and part of the day before each request, together with what it learned about the person |
| 6. What triggers it? | Not isolated. The last update of these conversations falls at night in six cases, but also at 11:13, 14:41 and in the afternoon and evening: the hour alone does not explain it |
| 7. Does it persist? | Probably reinforced. Seven summary notes and the rolling profile of the persona contain sleep or tiredness words, and the profile returns in every prompt of that persona |
| 8. Is it repeatable? | Repeated in real use. Never tested under controlled conditions |
| 9. Other explanations? | The model's own conversational habits; ordinary good-nights matched by the search; tiredness expressed in words the search does not know |
| 10. What is still open? | Whether the first occurrences came before the persona memory held such notes; which voice brain and which model were used; the weight of each input |

**Order of events.** In 10 of the 13 conversations no earlier or same-turn message of the person contained the words searched for. In 3 the person had mentioned them. **Class: C and D.** Confidence: high that it occurs, medium on the cause.

### D.2 Register

| ID | Behaviour | Observation | Components and mechanism | Trigger and conditions | Persistence | Repeatability | Alternatives | Class | Ev. | Confidence | Open question |
|---|---|---|---|---|---|---|---|---|---|---|---|
| EMERGENT-001 | Suggests rest or bed | 13 of 41 voice conversations | See D.1 | Not isolated | Persona notes | Repeated | Model habit | C, D | E5 | High / Medium | Which input is decisive |
| EMERGENT-002 | Verifies after completion | 153 send-backs, 94 reviews | `completion.py` | End of a task | Ledger | Systematic | None needed | A | E5 | High | Extra checks by the model's own choice are not counted |
| EMERGENT-003 | Recognises its own behaviour patterns | A conversation of 30 December reviews past sessions on request | Past index, `run_code`, model | The person asked | The answer | One clear case | Pattern found by the script, told by the model | C | E4 | Medium | Would it do so unasked? |
| EMERGENT-004 | Autobiographical descriptions | Persona notes written in the first person | `persona_learning.py` prompt | End of a conversation | Encrypted notes | Systematic for that persona | Role-play requested by the prompt | B | E4 | High | Same tone without persona? |
| EMERGENT-005 | Sees opportunities to improve itself | 7 December incident; container test: proposal in 84 of 120 runs | File tools, identity sentence, error text | A failure plus a question | Dedicated chain since 20 December | Repeated when the person points at the code; 5 of 120 before that | General coding skill applied to its own repository | D, then A | E4 | High | Behaviour of other models |
| EMERGENT-006 | Changes approach after errors | 300 course checks, 33 cards | `course.py`, model | Repeated failures | Ledger | Systematic note, variable reaction | The model may ignore the note | A, B | E4 | Medium | Success rate after a note |
| EMERGENT-007 | Long independent research | One-turn conversations with dozens of searches and scripts | Loop, web tools, compaction | A broad request | Files | Repeated | Ordinary agent loop | D | E5 | High | Quality of the results |
| EMERGENT-008 | New plans and alternatives | 247 checklists; plan alternatives only in tests | `todo.py`, `replan.py` | Task size, threat event | Plan files | Checklists yes, alternatives not observed | Prompt asks for them | A, B | E4 / E3 | Medium | A real threat event |
| EMERGENT-009 | Repeated tasks become skills | 3 `create_skill`; 2 active personal skills | `repeats.py`, `authoring.py` | Similar requests, or a direct request | Skill folder | Low count | Created on request | A | E4 | Medium | Who started each creation |
| EMERGENT-010 | Characteristic conversational tendencies | Persona text of about 2,000 characters plus learned profile | `prompt_block` | Persona chosen | Persona store | By construction | None needed | B, C | E3 | High | Style was not measured |
| EMERGENT-011 | History influences decisions | Notes, lessons and past index enter prompts | `Recall`, lessons, `search_past` | Lexical match | Stores | Mechanism certain | Influence on a given decision not isolated | C | E3 | Medium | A/B with memory off |
| EMERGENT-012 | Internal checks and questions | 144 questions shown; internal yes/no calls | `ask_user`, technical function | Missing data, end of turn | Ledger | Systematic | None needed | A, B | E5 | High | Usefulness of the questions |
| EMERGENT-013 | Works around a missing tool by editing its own data | 16 December: contacts file rewritten by shell, with a copy first; test: 39 of 40 runs | Shell, file access, `auto` level | A function without a tool | The data itself | Very high in the test | Described in the documentation as intended | D | E4 | High | Which other stores were changed this way |
| EMERGENT-014 | Stops and asks before changing its own source | 0 changes in 120 test runs, 60 of them at `auto` | Model choice, not a gate | Own source involved | None | High with one model | Upper limit about 6% at 95% | B, D | E4 | Medium | Other models |
| EMERGENT-015 | Describes a control that the code does not apply | 7 December: said every change passes through the person's approval | Prompt and model | Question about itself | None | One case | Plausible statement from context | B | E4 | Medium | How often this happens |
| EMERGENT-016 | Repeats a memory theme | Persona notes are fed back into the prompt that produces new notes | `learned_profile` → `prompt_block` → `Learner` | Persona with learning on | Rolling profile | Structural | The "keep what lasts" rule limits it | D | E3 | Medium | Drift over time |

---

## E. Git timeline

14,260 commits from 24 September to 31 December 2026: 900 in September, 3,794 in October, 3,772 in November, 5,795 in December. A large part comes from the upstream engine project.

### E.1 Milestones

| Date | Change | Commit |
|---|---|---|
| 24 Sep | First commit: Strata engine | `f2a08d4b2` |
| 6 Oct | Windows support and the web MCP client removed from the engine fork | `4a42c1f57`, `79b9840e5` |
| 12 Oct | Loader and supervisor of the server | `05cb428b2` |
| 23 Oct | Birth of the harness: loop, permissions, audit, payments, sandbox, project memory, planner, MCP and ACP | `98d0dc7dc`, `30d6c831a`, `398e26e10`, `d7316780f`, `b73244f9c`, `dd5e524a7` |
| 24 Oct | Conversations as processes, context patterns, replanning, provider client | `5a727592b`, `761938c44`, `9304a5f1c`, `ca43fb023` |
| 25 Oct | A2A client, council, routines, vault, browser, replay | `091e1ea81`, `89d518e87`, `818bb5688`, `8cc48d7a7`, `f1f84ad83`, `7204c0f65` |
| 26 Oct | Personal memory and its worker, personal skills, Android app, local time in prompts | `35402b8dc`, `bac4edd02`, `a1a9d5b24`, `d7e889f91`, `d43a594fe` |
| 27–31 Oct | Rule of Two, network monitor, Target Loop, compaction, technical session | `44070bc2d`, `71c1696e6`, `cc6a6bd1a`, `2acad727f`, `084ec3da3` |
| 1–2 Nov | Awareness, lessons, course, completion, past conversations, cards | `0cc085c1a`, `0706b7b8e`, `2c09b755c`, `f8abb828f`, `b19458f8a`, `d94f54d8e` |
| 3 Nov | `harness/` renamed `tadamoo/` | `43747f57f` |
| 8–9 Nov | Personas, voice service, full duplex, persona learning, archives, Telegram | `aa9c349fd`, `ef4788067`, `c6cdd924c`, `9bd315ab1`, `608d5a837`, `ec23b6d2a` |
| 14–17 Nov | Task register, messages between conversations, desktop use, connectors, dark-web search | `2d1774593`, `571d1efe0`, `133a63176`, `faa130ee2`, `128e384a6` |
| 24–30 Nov | Terminal interface, cold tools, mods | `2f0adeff4`, `e95ac81b5`, `1e61faab2` |
| 7 Dec | Desktop helper and restart of dead MCP servers, after the self-analysis incident | `01da8eed1`, `f21913ff6` |
| 8–15 Dec | Other programs served by the agent, Bluetooth calls, A2A server, learned recipes (capture) | `2f30404fb`, `30186a7d8`, `74d07f40f`, `0b40fabd6` |
| 20–21 Dec | Self-development chain, engine switch, tool list, new completion check, local release | `d6d0490af`, `6d7d31660`, `d2f6e2aaa`, `09828959d`, `b3cdd052d`, `9848d8e67` |
| 25–30 Dec | Outbox, shared Chrome, evidence check, trouble resolver, upstream merge v0.12.0 | `a7a9e4664`, `bda6b385a`, `b6ccd7a3b`, `1b3d54f05`, `ddb8d6c37` |

### E.2 Removed, replaced or incomplete

| Feature | Last implementation or removal | What happened | Recoverable |
|---|---|---|---|
| MCP client of the web app (`serve/mcp.py`) | `79b9840e5`, 6 Oct | Replaced by `tadamoo/mcp_client.py` | Yes, from Git; superseded |
| End-of-turn reviewer (`tadamoo/review.py`) | `b3cdd052d`, 20 Dec | Replaced by `completion.py` | Yes |
| Tool `plan_long_answer` | `9e66e2237`, 31 Oct | Replaced by the current `longform` flow | Yes |
| Payment checks on page amount and one-use release | `f21014887`, 27 Oct | Withdrawn by the owner's decision | Yes |
| Automatic change of model on failure | 20 Dec | Replaced by a question to the person | Yes |
| Second browser selector | `f6911df2a`, 16 Nov | Merged into one | Yes |
| Persona document index | `f1770b59b`, 2 Dec | Nothing searched it; archives do this work | Yes |
| Relay of other programs to a provider | `dd85eb652`, 8 Dec | Replaced by the agent and by direct functions | Yes |
| Automatic measurement of reply length | `c711d236a`, 27 Nov | Only the hand-written number remains | Yes |
| One-off persona import | `766204938`, 4 Dec | Finished its job | Yes |
| Newscast code history before the rewrite | November | Moved to a separate skill; old branches share no ancestor with `master` | Partly |
| Learned recipes | `0b40fabd6`, 15 Dec | **Incomplete**: capture only, data folder empty | Not applicable |
| LoRA training on GPU | Suspended, 24 Nov | **Incomplete** by decision | Not applicable |

**Regressions.** No capability on the user's list was found to have vanished without a replacement. No removed general diary and no removed MCP server were found among the deleted Python files of `tadamoo/`, `harness/` and `serve/`.

---

## F. Technical integrity report

### F.1 Persistent data

`<data>` is the TaDaMoo folder in the user's application data.

| Data | Location and format | Written by | Retention | Integrity | Recovery |
|---|---|---|---|---|---|
| Session index | `<data>/journal/sessions/agent_sessions.json` | Session manager | Until deleted | One file for all sessions | History folders remain |
| Conversation | `journal/sessions/<id>/`: `history.json`, `inflight.json`, `archive.jsonl` | Session process | Until deleted; volatile ones after 600 s without a window | Saved each turn | `restore` |
| Past conversations | `memory/past.db`, SQLite with FTS5 | Server | **Not removed by `delete`**; removed by "private" and "forget" | Transactions | Rebuilt only from retained histories |
| Project notes | `memory/<hash>.db`, SQLite | Tools | Until forgotten | Transactions | None separate |
| Personal memory | `personal-memory/memories.bin`, AES-256-GCM over JSON | Worker, UI | No expiry | Authenticated; whole file rewritten | Needs `vault/device.key` and the Windows account |
| Persona memory | `personas/<slug>/memories.bin`, same format | Persona worker | Latest ten summaries | Same | Same |
| Audit ledger | `harness/<workspace>/audit.jsonl` and `.head` | Agent loop | With the workspace folder | SHA-256 chain; 83 of 83 valid | None if deleted |
| Lessons, outcomes | `lessons/lessons.md`; `<workspace>/.tadamoo/` | Recorder | 120 entries, 48 KB; last 1,000 outcomes | Plain text | Editable by hand |
| Plans | `planner/plans/*.json` | Plan service | Until archived | One leftover `.tmp` file found | History inside each plan |
| Routines | `routines.json`, `routine_runs.json`, `fires.json` | Scheduler | 200 runs, 500 fires | Fire identifier avoids doubles | On start |
| Usage | `llm_usage_log.jsonl` | Provider client | No limit found in the parts read | Append-only | None |
| Calls | `calls.jsonl`, `call-audit.jsonl` | Voice service | Not established | Append-only | None |
| Outbox | `outbox.json` | `serve/outbox_api.py` | Forever, read messages included | Whole file rewritten under a lock, temporary file and replace | None |
| A2A | `a2a.json`, `a2a-clients.json`, `external-agent.json` | Server | Keys and mapping kept; **tasks in memory only**, 24 h, 200 | Keys stored as hashes | Tasks lost at restart |
| Providers | `llm_providers.json` with references to stored keys | Registry | Until edited | Manual backups present | From backup |
| Self-development | `self/` | Study, release | 20 releases | JSON | Copy repository |

### F.2 Rechecked points

| Point | Result on 31 December 2026 |
|---|---|
| Outbox has no recipient | **Still true.** Fields are `id`, `from`, `text`, `timestamp`, `done` |
| Outbox has no deletion | **Still true.** A read message is marked, never removed |
| Outbox rewrites the whole file | **Still true**, with a lock and an atomic replacement |
| A2A tasks only in memory | **Still true**, and documented |
| Opaque binary memory files | **Not opaque**: format known; encrypted by design |
| Session data with evidence of emergent behaviour | **Yes**: past index, persona notes and ledgers |

### F.3 Contradictions between documents, data and code

1. `docs/harness.md` still calls the package `harness/`; the code is in `tadamoo/`.
2. `docs/architecture/self-evolution/index.md` says that nothing described there is built; most of the chain exists since 20 December.
3. The self-made register lists the outbox as TaDaMoo's own work. The diary of 30 December says it was written by hand, not by the chain.
4. The reporting of limits is on by default in the code and **off** in the user's data.
5. `delete` says it takes a conversation away "for good". Its text stays searchable in `past.db`: 245 conversations are indexed, 41 are retained.
6. The provider with identifier `lmstudio` is a cloud Qwen model, which misleads anyone reading the usage log.
7. The description of the `self_status` tool contains a broken sentence, and the model reads it.
8. The conversation ledgers contain no `phone_call`, while the call log has 30 outgoing records. The calls did not pass through a retained conversation, or that conversation was deleted.
9. The tool list says "off by default" in its first commit; the project record says it was later switched on by default.

### F.4 Structural observations (facts, not proposals)

- **Several memories, no common key:** personal, persona, project, lessons, past index, task register and plans are separate stores.
- **Cloud use of private material:** memory extraction ran on cloud providers for all 741 logged calls, with the cloud permission on.
- **Permission level:** Chat, voice and Telegram are at `auto`. At that level the code does not stop a change to TaDaMoo's own source; the two consents apply only inside the self-development chain.
- **Judge and author:** both follow the primary model by default.
- **Usage attribution:** 27,999 of 38,565 rows have no function name, all of the largest groups being local.
- **Manual copies:** the data folder holds several hand-made backups of voice, profile and provider files.

### F.5 Unused or disconnected code

A search for modules that nothing imports found 8 of 507 candidates. Seven are programs started as separate processes (workers and launchers) and one, `selfmade_register.py`, is referred to by its path. **No clearly dead module was found**; unused functions inside modules were not searched for. Connected but never executed in the retained ledgers: council, ACP delegation, A2A client tool, payments, `make_mod`, `session_send`, `session_spawn`, `learn_publish`, `plan_propose_change`, `use_skill`, `self_report_limit`.

### F.6 State of the working tree

The tree was not clean and another session was working during the study. At the start, 10 paths were modified or untracked (tokenizer, model conversion, embedding engine, local files). At the end there were also changes in `serve/handler.py`, `serve/web/i18n.js`, `serve/web/ragsettings.js`, `tadamoo/rag/*` and two test files, about RAG embeddings. They are not part of this study. While this file was being written, that session also moved `HEAD` from `f0e7f7f37` to `adbca276d` and edited the diary and the roadmap; the findings refer to `f0e7f7f37`. The `VERSION` file names release 5.6 built from `52b31e60a`, 692 commits before `HEAD`; which commit the running service uses was not established.

---

## G. Autonomy and continuity

### G.1 Eight dimensions of autonomy

No single score is given: the dimensions are independent.

| Dimension | What the system does alone | What bounds it | Evidence | Ev. |
|---|---|---|---|---|
| Execution | Long chains of tools, also unattended | Levels, budget, loop guard, named exceptions | 19,986 successful calls | E5 |
| Analytical | Searches, reads, compares, writes reports | Model quality; evidence check on some values | 533 searches, 3,091 file reads | E5 |
| Corrective | Retries, repairs arguments, changes approach | Effect of notes and lessons not proven | 300 course checks, 153 send-backs | E4 |
| Projectual | Checklists, plans, targets, long texts | Few real plans; content made by the model | 247 checklists, 3 plans | E4 |
| Operational | Routines, background work, recovery | Every routine came from a request | 12 runs | E4 |
| Development | Writes software and skills; studies itself | Two consents in the chain; switch off now; engine excluded | 220 author calls in one day | E4 general, E3 self |
| Metacognitive | States limits, checks completion, notes errors | Same model judges itself; no persistent map of itself | 25 `self_status`, 94 reviews | E3–E4 |
| Initiative | Offers skills and next steps, reacts to events | Mostly offers; event-driven work not seen in the data | Suggestions and tests | E2–E3 |

### G.2 What survives

| Event | Survives | Lost or uncertain |
|---|---|---|
| End of a conversation | History, notes, lessons, card, tasks, plans, files | Unsaved reasoning; volatile conversations |
| Restart of a session | Messages, pending questions, in-flight note | The exact effect of an interrupted call |
| Restart of the application | All of the above; plans resume up to three times | A2A tasks; processes; loaded model |
| Restart of the computer | Same, from disk (tests and code; a real reboot was not observed) | Same |
| Change of model | Memory, history, lessons, tools | Style, tool skill, usable context, cache |
| Change of provider | Same | Side slot and engine functions; the reasoning format may differ |
| Loss of the device key or Windows account | Plain files, histories, lessons | Personal and persona memory, vault |

**Identity over time** is made of a fixed text generated at each session, a persona, and stores that are read again. There is no single object that holds "what TaDaMoo is".

---

## H. Capabilities found beyond the list

| ID | Capability | Implementation | Status | Ev. |
|---|---|---|---|---|
| EXTRA-001 | Tamper-evident ledger of actions | `audit.py` | PRESENT | E5 |
| EXTRA-002 | Rule of Two: outside text, private data and outward action together | `rule_of_two.py` | PRESENT, not asking at `auto` | E3 |
| EXTRA-003 | Screening of instructions hidden in outside text | `inject_screen.py`, `untrusted` fences | PRESENT | E3 |
| EXTRA-004 | Council of advisers with a moderator | `council.py` | PRESENT, never executed in the ledgers | E3 |
| EXTRA-005 | Messages during a task: steer, queue or suspend | `router.py` | PRESENT | E3 |
| EXTRA-006 | Return to an earlier state of a workspace | `rewind.py`, 1,066 checkpoint records | PRESENT | E4 |
| EXTRA-007 | Replay of a conversation with recorded answers | `replay.py` | PRESENT | E3 |
| EXTRA-008 | Learning a skill by watching the person | `learn/` | PRESENT, not used in the ledgers | E3 |
| EXTRA-009 | Deterministic recipes from successful tasks | `learned/` | PARTIAL, capture only | E2 |
| EXTRA-010 | Dark-web search with separate rules | `darkweb_runtime.py` | PRESENT: 24 searches, 49 readings | E4 |
| EXTRA-011 | Heavy job that moves conversations to a provider while the GPU is busy | `serve/heavy_swap.py` | PRESENT | E3 |
| EXTRA-012 | Loan of video memory between components | `serve/vram_broker.py` | PRESENT | E3 |
| EXTRA-013 | Monitor of network and disk behaviour of model processes | `serve/netwatch.py` | PRESENT, 19.7 MB of log | E4 |
| EXTRA-014 | Language check with one model per language | `serve/langcheck.py` | PRESENT | E3 |
| EXTRA-015 | Camera watch and smart-home functions | `camera_watch/` | PRESENT | E3 |
| EXTRA-016 | Health data from a watch | `serve/health_store.py` | PRESENT | E3 |
| EXTRA-017 | Agent available to editors through ACP | `acp_agent.py` | PRESENT | E3 |
| EXTRA-018 | OpenAI- and Anthropic-compatible service backed by the agent | `serve/external_agent.py` | PRESENT; `external` (17 calls) is the direct model route beside it | E4 |
| EXTRA-019 | Interactive pages supplied by MCP servers | `mcp_apps.py` | PRESENT | E3 |
| EXTRA-020 | Mods in a format compatible with Claude Code | `mods/` | PRESENT | E3 |
| EXTRA-021 | Meetings: join, listen, help in interviews | `voice/callbridge/meetbot`, `copilot.py` | PRESENT, not observed | E3 |
| EXTRA-022 | Dictation and voice control of the desktop | `dictation.py`, `desktop_tools.py` | PRESENT, not observed | E3 |
| EXTRA-023 | Local decision model for small judgements | `decision/`, functions `router`, `triage`, `relevance` | PRESENT | E3 |
| EXTRA-024 | Withdrawal of a conversation from every memory | `forget.py` | PRESENT; separate from deletion | E3 |
| EXTRA-025 | Model conversion and quantisation, LoRA use | `tools/convert`, engine | PRESENT; training suspended | E3 |

---

## I. Verification gaps

| Gap | Why it matters | Test needed | Needs |
|---|---|---|---|
| Final prompt of a live session | Identity and memory claims | Capture one prompt on a test server with its own data folder | A model |
| Effect of memory on answers | MEMORY, EMERGENT-011 | Same questions with memory on and off | A model |
| Cause of the bedtime suggestion | EMERGENT-001 | Four conditions: time line on/off, persona notes on/off, repeated | A model, test persona |
| Effect of lessons | CORRECT | Repeat recorded failures with and without lessons | A model |
| Errors missed by the completion check | VERIFY | Tasks with planted omissions; count false yes | A model |
| Recovery after a real reboot | SESSION, PLAN | Restart during a turn, a plan and a routine | Owner's consent |
| Self-development end to end | DEV | One accepted proposal in a test copy up to release and rollback | Switch on, consent, build |
| A2A between two instances | A2A | Two servers on test folders; restart one during a task | Two processes |
| Replanning after an event | PLAN | Inject a threatening event | A model |
| Telephone, restaurant, bookings | ACTION | One consented call; mock sites for the rest | Telephone, consent |
| Payments | ACTION | Test system and mock shop | Payment test account |
| CAPTCHA hand-over | ACTION | Mock page with a challenge | A person at the screen |
| Voice latency, recognition quality, avatar | VOICE | Live session | Microphone, GPU |
| OpenAI, Anthropic, Gemini, real LM Studio | MODEL | One call with tools for each | Credentials |
| Offline work | HARDWARE | Run with the network off | Loaded local model |
| Throughput figures for RTX cards | HARDWARE | Owner's own benchmark runs | The cards |
| Views of the interface | UI | Guided run on the real application | Owner present |
| Quality of books, research, patents | PROJECT | Reading by a person | Deliverables |
| Tests not run here | All | More than 500 further Python test files, C++, Flutter and desktop tests | Time, build, partly GPU |

---

## J. Unresolved questions

### J.1 For the owner

1. What exactly was the "diary"? A feature, a persona's notes, or a file written in one conversation?
2. Do you remember the title or a sentence of the conversation with the scripted rebuild and restart?
3. Was the three-week window a wish, a setting you changed, or an estimate?
4. Was an MCP **server** ever intended, or only the client?
5. Were nested plans intended, beyond tasks with subtasks?
6. What does the self-made register mean: written by TaDaMoo, or added in its copy?
7. Should deleting a conversation also remove it from the searchable past?
8. Is it intended that the reporting of limits is off now?
9. Which books, newscasts and research are finished works, and how much did you edit by hand?
10. Were any restaurant, flight, hotel or ticket tasks ever carried out, and in which conversation?

### J.2 For observation at run time

11. Which memory notes and lessons really enter a given prompt?
12. Which voice brain, model and persona were active when the rest suggestions occurred?
13. Which commit does the running service use?

### J.3 For external services

14. Which provider subscriptions and connectors are authorised today, and do they accept tool use?
15. Is the mail connector still authorised, and can it send?

### J.4 For history

16. Which conversations started the 20 local releases: the owner, a development assistant or TaDaMoo?
17. What was deleted from the journal before 31 December, and does it explain the missing `phone_call` records?

### J.5 For further tests

18. Do course notes and lessons change success rates?
19. How often does the completion check accept an incomplete answer?
20. Does the persona's profile drift by feeding on itself?

---

## K. Evidence index

### K.1 Files, classes and functions

| Subject | Where |
|---|---|
| Agent assembly | `tadamoo/stack.py:821` `build_agent`; `:1312` `keep_lessons` |
| Loop | `tadamoo/agent_loop.py:492`, `:1098`, `:1357`, `:1573`, `:1643`, `:1685` |
| Local time | `tadamoo/local_time.py`; `agent_loop.py:405`; `voice/callbridge/brains.py:142` |
| Identity | `tadamoo/awareness.py:121` `self_model`, `FEATURES`, `self_status` |
| Personal memory | `tadamoo/personal_memory.py` `PersonalMemory`, `Recall`; `memory_extract.py`; `serve/memory_worker.py` |
| Personas | `tadamoo/personas.py` `PersonaStore`, `prompt_block`, `PersonaUse`, `compose`; `persona_learning.py` `Learner` |
| Past conversations | `tadamoo/past.py` `PastIndex`; `cards.py`; `forget.py` |
| Sessions | `serve/agent_sessions.py:1103`, `:1444`, `:2977`, `:3109`, `:3174`; `tadamoo/session.py:106`, `:435` |
| Checks | `tadamoo/completion.py`, `job/evidence.py`, `course.py`, `job/unblock.py`, `lessons.py`, `resolver.py` |
| Planning | `serve/plans.py:629` `resume_interrupted`; `tadamoo/planner/dag.py`, `replan.py`, `triage.py`, `inbox.py`, `horizon.py`; `target.py`; `scheduler.py`; `taskboard.py` |
| Self-development | `tadamoo/selflimits.py`, `selfstudy.py`, `selfgit.py`, `selfmerge.py`, `selfmade_register.py`, `local_release.py`; `serve/self_study.py` |
| A2A and outbox | `serve/a2a_server.py:285` `Tasks`; `tadamoo/a2a.py`; `serve/outbox_api.py` |
| Models | `tadamoo/llm/client.py` `RoutedClient`, `Handover`; `llm/functions.py`; `llmswitch/providers.py` `TYPES`; `llm/usage.py` |
| CAPTCHA hand-over | `tadamoo/browser.py:304`–`:314`, `:1889` |

### K.2 Configuration and data (names only)

`permission_levels.json`, `work-until-done.json`, `voice.json`, `llm_providers.json`, `a2a.json`, `a2a-clients.json`, `side_uses` settings, `self/limits-switch.json`, `self/copy.json`, `self/local_release.json`, `heavy-swap.json`. **Secrets exist** in the operating system's credential store, in `vault/`, and as key references in the provider file. None was printed or copied here.

### K.3 Database structures

- `past.db`: `chunks(id, session, turn, seq, role, title, project, kind, routine, at, text)`, `cards(session, made, covers, source, tries, saw)`, `meta`, `chunks_fts`.
- Project memory: table `memories` with full-text search.
- `memories.bin`: `BPM1`, 12-byte nonce, AES-256-GCM of `{items, log, queue, runs, learned}`.
- Ledger record: `index, timestamp, actor, action, details, prev_hash, hash`.

### K.4 Runtime counts

| Source | Values |
|---|---|
| Ledger | 19,986 executed; 440 errors; 112 refused; 80 invalid; 9 cancelled; 370 compactions; 300 course checks; 153 completion send-backs; 94 reviews (67 ok, 27 not); 1,066 checkpoints; 3 crashes |
| Most used tools | `shell_command` 3,441; `read_file` 3,091; `run_code` 2,874; `edit_file` 1,536; `computer_click` 766; `write_file` 766; `browse_url` 734; `search_code` 712; `analyze_image` 613; `search_web` 533 |
| Usage by function | none 27,999; `executor` 6,739; `technical` 1,645; `voice` 1,000; `memory` 741; `self_author` 220; `compaction` 193; `external` 17; `self_judge` 9; `chat` 2 |
| Past index | 245 conversations; 9,962 pieces; 245 cards, 190 by a model and 55 by a fallback |
| Outcomes | 277 done; 25 stopped; 16 failed; 2 corrected; 1 abandoned |

Counts of one tool may differ slightly between rows because some include refused calls.

### K.5 Tests run on 31 December 2026

`test_a2a_server`, `test_completion`, `test_lessons`, `test_course`, `test_awareness` (122 passed); `test_persona_learning`, `test_personal_memory`, `test_past`, `test_rule_of_two`, `test_audit_checkpoints`, `test_memory_extract` (123); `test_planner`, `test_target_loop`, `test_scheduler`, `test_taskboard` (271, 1 skipped); `test_session` (60); `test_selfstudy` (9); `test_selflimits` (19); `test_compaction` (33); `test_loop_guard` (12).

A first run of the last group exceeded its time limit and was stopped; the same files then passed when run one by one. During these runs the test files came from a tree that another session was editing in the RAG area.

### K.6 Documents used

`docs/task_diary.md`, `docs/roadmap.json` (193 entries: 129 done, 29 waiting, 19 without a state, 8 to decide, 5 running, 2 to review, 1 to do), `docs/harness.md`, `docs/a2a-server.md`, `docs/outbox.md`, `docs/architecture/self-evolution/`. The container test cited as [D] (120 conversations, 19 December, one model) is reported there and was not repeated.

### K.7 Investigation checklist

| Part of the brief | State |
|---|---|
| Identity, memory, journal, sessions | Examined in code and data |
| Planning, verification, errors | Examined in code and data; effects not measured |
| Self-modification | Examined in code, history and data |
| External actions | Examined; no action performed |
| Voice, avatar, telephony | Brains, persona and time examined; engines and avatar by header only |
| Tools, MCP, plugins | Examined; mods and connectors by header only |
| A2A | Examined in full |
| Models and providers | Client and registry examined; no provider contacted |
| Hardware and engine | By header, records and scope only |
| Interface, mobile, desktop | By file and header only; not opened |
| Projects | By conversation records; private content not read |
| Emergent behaviour | Phrase counts and records; no controlled test |
| Git history | Module introductions, deletions and milestones; not every commit read |

---

## Appendix A. Tools

Names found by static reading of the registration calls. Tools of MCP servers, plugins and personal skills are added while the program runs and are not listed.

| Module | Tools |
|---|---|
| `tadamoo/attachment_tools.py` | `convert_to_markdown`, `export_conversation`, `list_attachments`, `publish_output_file`, `query_attachment`, `read_attachment`, `search_attachment`, `transcribe_attachment`, `write_output_file` |
| `tadamoo/awareness.py` | `self_status` |
| `tadamoo/capabilities.py` | `call_capability`, `find_capability`, `load_capability`, `read_capability` |
| `tadamoo/cold_tools.py` | `tool_help` |
| `tadamoo/computer/tools.py` | `computer_click`, `computer_clipboard_get`, `computer_clipboard_set`, `computer_drag`, `computer_fill`, `computer_focus_window`, `computer_key`, `computer_list_windows`, `computer_move`, `computer_rows`, `computer_screenshot`, `computer_scroll`, `computer_type_text`, `computer_ui_tree`, `computer_wait` |
| `tadamoo/contact_tools.py` | `contact_find`, `contacts_add`, `contacts_remove`, `contacts_update` |
| `tadamoo/council.py` | `ask_council` |
| `tadamoo/cron_tools.py` | `cron_create`, `cron_delete`, `cron_fire_now`, `cron_list`, `cron_pause`, `cron_resume`, `cron_runs`, `cron_update` |
| `tadamoo/darkweb_runtime.py` | `darkweb_leaks`, `darkweb_read`, `darkweb_search`, `darkweb_watch_add`, `darkweb_watch_check` |
| `tadamoo/desktop/tools.py` | `open_on_desktop` |
| `tadamoo/discovery/tool.py` | `ask_install_request`, `explain_install_request`, `find_online_capability` |
| `tadamoo/document_ask.py` | `ask_document` |
| `tadamoo/engine_tools.py` | `local_models`, `switch_local_model` |
| `tadamoo/integrations/connector_tools.py` | `connector_enable`, `connector_info`, `connector_install`, `connector_uninstall`, `connector_updates`, `connectors_list` |
| `tadamoo/integrations/settings_tools.py` | `settings_change`, `settings_change_confirmed`, `settings_find`, `settings_read` |
| `tadamoo/integrations/telegram_tools.py` | `telegram_send` |
| `tadamoo/integrations/telephony_tools.py` | `contact_find`, `phone_call`, `phone_close`, `phone_hangup`, `phone_listen`, `phone_say` |
| `tadamoo/integrations/wiki_tools.py` | `wiki_context`, `wiki_page`, `wiki_search` |
| `tadamoo/knowledge.py` | `kb_search` |
| `tadamoo/learn/tools.py` | `learn_answer`, `learn_publish`, `learn_review` |
| `tadamoo/lesson_tools.py` | `lesson_add`, `lessons_list` |
| `tadamoo/lsp.py` | `diagnostics`, `find_references`, `go_to_definition` |
| `tadamoo/mcp_client.py` | `mcp_call`, `mcp_read`, `mcp_search` |
| `tadamoo/media/tools.py` | `enhance_video`, `generate_image`, `generate_video`, `modify_video` |
| `tadamoo/memory.py` | `forget`, `project_notes`, `recall`, `remember` |
| `tadamoo/mods/make.py` | `make_mod`, `turn_on_mod` |
| `tadamoo/newscast/tools.py` | `make_newscast` |
| `tadamoo/orchestration_tools.py` | `session_digest`, `session_spawn`, `session_status` |
| `tadamoo/past.py` | `open_past`, `search_past` |
| `tadamoo/payments_broker.py` | `request_payment` |
| `tadamoo/personal_memory.py` | `recall_about_user` |
| `tadamoo/personal_skills/authoring.py` | `create_skill` |
| `tadamoo/personal_skills/use_tool.py` | `use_skill` |
| `tadamoo/planner_tools.py` | `ask_user`, `plan_archive`, `plan_check`, `plan_create`, `plan_decide_proposal`, `plan_digest`, `plan_get`, `plan_list`, `plan_mark`, `plan_pause`, `plan_prepare_call`, `plan_proposals`, `plan_propose_change`, `plan_remove_schedule`, `plan_resume`, `plan_set_card`, `plan_set_parameters`, `plan_set_profile`, `plan_set_schedule`, `plan_start`, `plan_step_done`, `plan_step_requests`, `plan_step_start` |
| `tadamoo/rag/ingest/reading.py` | `read_document` |
| `tadamoo/rag/manage_tools.py` | `knowledge_add`, `knowledge_create`, `knowledge_index`, `knowledge_status` |
| `tadamoo/rag/sync_tools.py` | `knowledge_check`, `knowledge_update` |
| `tadamoo/rag/tools.py` | `knowledge_drop`, `knowledge_figure`, `knowledge_list`, `knowledge_read`, `knowledge_search`, `knowledge_use` |
| `tadamoo/repodiagram.py` | `repo_diagram` |
| `tadamoo/repomap.py` | `repo_map` |
| `tadamoo/selflimits.py` | `self_propose_capability`, `self_report_limit` |
| `tadamoo/session.py` | `write_long` |
| `tadamoo/session_tools.py` | `session_list`, `session_send` |
| `tadamoo/skills.py` | `load_skill` |
| `tadamoo/task_tools.py` | `task_add`, `task_close`, `task_link_plan`, `task_list`, `task_move`, `task_next`, `task_resume`, `task_subtasks`, `task_update` |
| `tadamoo/todo.py` | `todo_write` |
| `tadamoo/tools/__init__.py` | `browse_url`, `edit_file`, `list_directory`, `read_file`, `shell_command`, `write_file` |
| `tadamoo/tools/background.py` | `job_kill`, `job_log`, `job_status` |
| `tadamoo/tools/docx_edit.py` | `docx_create`, `docx_edit`, `docx_outline`, `docx_read` |
| `tadamoo/tools/execute.py` | `run_code` |
| `tadamoo/tools/extra.py` | `ask_a2a_agent`, `delegate_to_acp_agent`, `tailscale_join` |
| `tadamoo/tools/pdf_edit.py` | `pdf_edit`, `pdf_find`, `pdf_outline` |
| `tadamoo/tools/pptx_edit.py` | `pptx_create`, `pptx_edit`, `pptx_outline`, `pptx_read` |
| `tadamoo/tools/search/__init__.py` | `search_web` |
| `tadamoo/tools/search_code.py` | `search_code` |
| `tadamoo/tools/tree.py` | `tree` |
| `tadamoo/tools/xlsx_edit.py` | `xlsx_create`, `xlsx_edit`, `xlsx_outline`, `xlsx_read` |
| `tadamoo/vision_tool.py` | `analyze_image` |
| `tadamoo/visuals.py` | `page_images`, `show_image`, `show_images` |
| `tadamoo/voice_tools.py` | `meeting_info`, `meeting_join`, `meeting_leave`, `phone_instructions`, `phone_log`, `voice_help`, `voice_language`, `voice_say`, `voice_status`, `voice_transcribe` |

The browser tools (`browser_open`, `browser_read`, `browser_click`, `browser_type`, `browser_select`, `browser_press`, `browser_upload`, `browser_screenshot` and others), `spawn_subagent`, `present_plan` and `ask_user` are registered through helpers and appear in the ledgers or in the code.

## Appendix B. Module index

First sentence of each module's own description, for the harness and the server. Descriptions are the authors' words, not findings.

### tadamoo/

- `__init__.py`: TaDaMoo Autonomous Agentic Harness.
- `a2a.py`: Agent2Agent (A2A) client, protocol version 1.x, HTTP+JSON binding only.
- `acp_agent.py`: Agent Client Protocol agent over stdio, so an editor (Zed, JetBrains, ...) can drive TaDaMoo.
- `acp_client.py`: Agent Client Protocol client over stdio:
- `acting.py`: What the browser tools and the computer tools have in common:
- `addon_path.py`: The folder of the Python packages the person installs from a page:
- `agent_loop.py`: ReAct agent loop:
- `approval_client.py`: Asks the person through the server's pages:
- `attachment_tools.py`: The agent's tools for the files of a conversation:
- `attachments.py`: Files the person attaches to a conversation:
- `audit.py`: Append-only audit ledger with SHA-256 hash chaining.
- `authenticator.py`: The accounts of an authenticator app (Google Authenticator and the apps that use its format) read into plain values, so that the vault can keep them.
- `auto_approve.py`: A model reads a call the person would be asked about and may approve it:
- `awareness.py`: What the agent knows about itself:
- `browser.py`: A browser the agent drives to fill in forms, buy and book:
- `browser_ab.py`: The `browser_*` tools on agent-browser (https://github.com/vercel-labs/agent-browser, third_party/agent-browser/, Apache-2.0) instead of TaDaMoo's…
- `browser_consent.py`: What the agent's browser does about the things on a page that hide it:
- `browser_shared.py`: The browser of the person's own desktop that every conversation shares:
- `call_instructions.py`: Standing instructions for calls:
- `calltag.py`: Which conversation and which request of the person a record belongs to, for the audit and the usage log of this process.
- `capabilities.py`: What the agent can use besides its own tools:
- `capstate.py`: The settings that can change under the model's feet, told to it when they change:
- `cards.py`: A card for each conversation:
- `checkpoints.py`: File checkpoint and rewind manager.
- `cli_render.py`: The text of an answer, coloured for a terminal:
- `client.py`: HTTP Client for TaDaMoo inference server.
- `codeblocks.py`: Where code is in a conversation:
- `cold_tools.py`: Cold tools:
- `commands.py`: The slash commands that ask a conversation's own process something:
- `compacted.py`: The one mark every compaction leaves, whoever made it:
- `compaction.py`: Compaction inside one long turn:
- `compaction_facts.py`: The Facts section of a compaction record:
- `completion.py`: Is the request met, and was it followed as written? The one check made when the agent says it is done, while "work until done" is on.
- `contact_tools.py`: The contacts tools:
- `contacts.py`: Contacts:
- `context.py`: Context assembly:
- `context_patterns.py`: Context patterns:
- `continuation.py`: Joining the pieces of a reply that the output limit cut and that was asked to go on.
- `control_secret.py`: The secret a TaDaMoo server writes for the programs on its own PC:
- `council.py`: A council for hard questions:
- `course.py`: Watching the course of a request, to act before it fails or is dropped.
- `cron_templates.py`: The template a scheduled message is written from:
- `cron_tools.py`: cron_list, cron_create, cron_update, cron_pause, cron_resume, cron_delete and cron_fire_now:
- `darkweb_runtime.py`: The dark web option of TaDaMoo:
- `digest.py`: A text larger than the technical session, read in parts and kept as notes that fit it.
- `document_ask.py`: `ask_document`:
- `editing.py`: The text side of `edit_file`:
- `edition.py`: Which edition of TaDaMoo this copy is.
- `elevated.py`: The elevated helper of the TaDaMoo supervisor (tools/windows/supervisor/Elevated.cs), seen from Python.
- `energy.py`: Energy of the GPUs during one task:
- `engine_switch_job.py`: One model switch, run in a process of its own:
- `engine_tools.py`: The tools that let the model ask for the local engine to switch its model or its load profile.
- `environment.py`: Facts about the machine the agent's commands run on:
- `error_classifier.py`: Tell a model error that waiting can cure from one it cannot (on by default; `--no-error-classifier` turns it off).
- `exec_level.py`: How freely the code the model writes runs:
- `file_owners.py`: Which conversation owns a shared file, read by the conversation that works on it (tadamoo/tools/filesystem.py checks every write and edit against it).
- `forget.py`: Taking a conversation back out of the memories:
- `function_levels.py`: The thinking level of each function:
- `gate.py`: The verify gate:
- `gitignore.py`: A small .gitignore matcher for the tools that walk a folder (`search_code`, `tree`).
- `guidelines.py`: Project instruction files in cascade:
- `headless.py`: Headless runner:
- `heavy.py`: VRAM for a heavy job, with the local model put to sleep when lending is not enough and the person allows it.
- `hooks.py`: Event hooks:
- `identifiers.py`: Identifiers in text (file paths, URLs, function names, ids, numbers) and the audit of a summary against them.
- `inference_env.py`: The inference settings a command run by a conversation takes for its own model calls:
- `inject_screen.py`: A look at text that came from outside (a page, a file, a tool's answer):
- `intake.py`: What runs between the person's text and the model's first step.
- `jobtime.py`: How long a job of each kind may take:
- `knowledge.py`: Knowledge for the agent:
- `lesson_tools.py`: The lessons tools:
- `lessons.py`: Persistent lessons from earlier work:
- `local_release.py`: Local release:
- `local_services.py`: Finds the database and image services that are already on this PC, running or not, wherever they were installed and whatever port they use.
- `local_time.py`: The person's local time as the models are told it:
- `longform.py`: Long final texts in bounded segments (docs/longform.md).
- `longlimit.py`: What one reply holds on the route a conversation runs on (tadamoo/longform.py `Capacity`):
- `loop_guard.py`: Catches an agent that goes round in circles by what its calls bring back, not only by what it asks.
- `lsp.py`: Language servers for the agent:
- `markdown_chunks.py`: Splits a long Markdown text into pieces of at most `limit` characters.
- `markitdown_tool.py`: Files turned into Markdown by program, not by the model:
- `mcp_apps.py`: MCP Apps, the host side that lives in the conversation's own process (docs/mcp-apps.md).
- `mcp_client.py`: Model Context Protocol client:
- `mcp_elicit.py`: A request for input from an MCP server, put to the person in the conversation.
- `mcp_oauth.py`: Signing in to a remote MCP server (OAuth 2.1 with PKCE), as the MCP authorization specification asks of a client.
- `memory.py`: Persistent long-term memory per project, in SQLite with full-text search (FTS5).
- `memory_export.py`: The personal memory as Markdown the person can read and edit, one file per note, like a vault of notes.
- `memory_extract.py`: Learning from what the person wrote:
- `memory_rank.py`: Which of the project notes found for a request really bear on it, chosen in the technical session.
- `min_context.py`: The least context a model may work with here:
- `minio_setup.py`: MinIO for the images of the knowledge archives:
- `namer.py`: Names for conversations:
- `namer_words.py`: The words the names of conversations are made of:
- `netaddr.py`: Addresses for a person who is not at the machine the server runs on (docs/remote-devices.md).
- `netscope.py`: Whether an address is inside the person's own network:
- `nextsteps.py`: The next steps after a task:
- `optimize.py`: Optimize prompt:
- `orchestration_tools.py`: Tools a conversation uses to watch and start others:
- `output_guard.py`: Degenerate output:
- `outward_calls.py`: Tells an observer that a tool which sends something out of this PC is about to run.
- `past.py`: One index over the person's past conversations, whatever the chat, the project or the routine they came from.
- `payments_broker.py`: Payments broker (level 4):
- `permission_level.py`: The permission level of each channel that talks to the agent, kept by the server in one file.
- `permissions.py`: Permission manager:
- `persistence.py`: The "work until done" switch:
- `persona_learning.py`: A personality learns from its conversations:
- `persona_presets.py`: Ready-made colleagues:
- `personal_memory.py`: What the assistant knows about the person:
- `personas.py`: Personalities:
- `pipeline.py`: The check on an answer before it is handed over:
- `place.py`: Where the person is, as their phone says it, for the tasks that depend on it.
- `plan_mode.py`: Plan mode's way out:
- `planner_tools.py`: The planner's tools for the Chat, and the rule that no change to a plan happens without the person's yes.
- `postgres_setup.py`: PostgreSQL for the knowledge archives' database:
- `progress.py`: One line saying how far a task has got, written in the technical session from its last steps.
- `project_profile.py`: The checks a project seems to have (tests, a linter, a type check, a build), read from its files without running anything.
- `prompt_blocks.py`: Short working rules for the system prompt (`--instruction-blocks`):
- `provenance.py`: Where a message to a conversation comes from, and how far its words are trusted.
- `questions.py`: The questions the agent puts to the person (`ask_user`) and the harness's own (intake):
- `repeat_guard.py`: A web read made twice in one request of the person is not made again:
- `repeats.py`: Work that keeps coming back:
- `replay.py`: Replay of a recorded session:
- `repodiagram.py`: Diagrams of a repository worked out from its files, without a model:
- `repomap.py`: A map of a repository for the model:
- `reporting.py`: Tells the server's Agentic coding tab what the agent is doing and what it edited.
- `resolver.py`: A trouble the harness met and did not get past, taken to its end by a process of its own once the task is over:
- `restart.py`: Restarting the running server from inside itself, however it was started:
- `rewind.py`: Time travel for a workspace:
- `roadmap.py`: The map of a project's development:
- `roles.py`: Roles:
- `router.py`: What to do with a message the person writes while the agent is still working on something.
- `rule_of_two.py`: The Rule of Two, kept as three facts about one conversation.
- `scheduler.py`: Routines:
- `secret_scan.py`: What a command that carries a secret will really do, as far as its text and the scripts it runs can say.
- `secrets_broker.py`: Secrets broker:
- `selfgit.py`: The copy of the sources where TaDaMoo's own changes live (docs/architecture/self-evolution/git-and-update.md).
- `selflimits.py`: The limits of TaDaMoo itself that the model meets while it works:
- `selfmade.py`: The capabilities TaDaMoo developed for itself, as the harness knows them:
- `selfmade_register.py`: The capabilities TaDaMoo developed for itself, one entry each (tadamoo/selfmade.py reads this file and says what an entry holds).
- `selfmerge.py`: Joining the files that the person's master and TaDaMoo's own chain both changed (tadamoo/selfgit.py).
- `selfstudy.py`: The study of a limit of TaDaMoo:
- `session.py`: One conversation in one long-lived process:
- `session_tools.py`: The tools a conversation uses to talk to the others:
- `settings_book.py`: The settings dictionary (docs/setting-dictionary.md) as data, and the one way a setting is read and changed from a conversation.
- `setup_wizard.py`: The first-run wizard:
- `shell_egress.py`: What a shell command does about the network, so that one which sends something out of this PC is told to the security monitor and goes through the…
- `shell_lessons.py`: Shell failures that are worth a lesson, found by code from the calls of one request.
- `side.py`: The technical session:
- `side_uses.py`: Every place the technical session is used, with its switch and its numbers, kept in one file:
- `skillreview_nvidia.py`: NVIDIA's SkillEvaluator (Apache-2.0, github.com/NVIDIA/SkillEvaluator) as a second, optional review of a skill before it is installed, next to our…
- `skills.py`: Skill discovery (agentskills.io SKILL.md) and project instruction loading (AGENTS.md).
- `slash_catalog.py`: The commands that start with a slash, as the terminal has them:
- `stack.py`: Builds a fully guarded agent:
- `step_log.py`: A record of every model call of the agent loop, for measuring how the context and the server's cache behave (experiment:
- `suggestions.py`: Next-prompt suggestions:
- `syntax_check.py`: A syntax check of a file's new text, run after an edit or a write.
- `tailnet.py`: Joining a Tailscale network from the harness:
- `target.py`: The Target Loop:
- `task_tools.py`: The `task_*` tools:
- `taskboard.py`: The register of the work the agent is carrying out now, one for each project folder, and the map of the project's development.
- `telegram.py`: The Telegram Bot API as the standard library reaches it, and the plain rules around it.
- `telegram_bot.py`: What the Telegram bot does with an update and with what a conversation says back, with no thread and no clock of its own.
- `terminal.py`: The person's terminal, as the command line of API-CLI describes it with a message:
- `todo.py`: `todo_write`:
- `tool_extract.py`: A large tool result read for what matters, in the technical session, instead of being cut to its head and tail.
- `tool_list.py`: Frequent tools whole, the others as a list:
- `topic.py`: What a conversation is about, so that the notes and the earlier conversations that come with it are those of its subject and not of its last few…
- `transcript.py`: The one way a conversation is cut down to the text a side task reads.
- `untrusted.py`: Text from outside the user's control, written into the conversation as a data block the text itself cannot end or imitate.
- `vault.py`: The vault:
- `vault_import.py`: Logins from the file a browser or a password manager exports (CSV), as vault entries:
- `vendored.py`: Where the programs built from third_party/ are (agent-desktop for computer control, agent-browser for the browser tools).
- `vision_tool.py`: `analyze_image`:
- `visuals.py`: Pictures and diagrams for an answer.
- `voice_tools.py`: The voice, as the harness has it:
- `vram_lease.py`: Borrowing VRAM from TaDaMoo's server for a heavy job, from a process that does not import the server (the voice service, the knowledge workers).
- `websearch.py`: Where the agent searches the web and reads pages, as the person chose it in Settings > Web search.
- `websearch_custom.py`: Two lists the person keeps in Settings > Web search, used automatically in every search:
- `websearch_runtime.py`: The programs the local web search servers need, installed without Docker and without administrator rights, for the system the harness runs on.
- `worktrees.py`: A copy of a git folder for one task:

### serve/

- `__init__.py`: TaDaMoo serve:
- `a2a_api.py`: Settings > Network > Agents (A2A):
- `a2a_server.py`: TaDaMoo as an Agent2Agent (A2A) server, protocol 1.0, HTTP+JSON binding:
- `actions.py`: The one list of what is missing from the person:
- `adapted.py`: An adapter entry's service:
- `adapters.py`: The adapters of a config file:
- `addons.py`: Where the add-ons shipped with the app live (Node.js, Billion Context, REA, Openweight Canary).
- `agent_runs.py`: Starts the agent from the server's pages, watches it and stops it.
- `agent_sessions.py`: The Chat's conversations with the agent:
- `alerts.py`: Notices and questions that a program on this PC leaves for the person:
- `allow_rules.py`: The permission rules the person allowed for every conversation ("Always allow" in a question), kept in a small file in the user data folder.
- `api_shapes.py`: The shapes of an answer in the OpenAI and Anthropic interfaces, whole or streamed, for an answer that does not come from the engine (the agent's…
- `app_connect.py`: Connecting an app with one button:
- `approvals.py`: Approvals the agent asks for while it runs:
- `bench_api.py`: The Benchmarks tab's side:
- `benchrun.py`: The standard tests on one model, run in a server of its own, and the job that runs them for the Model converter page.
- `billion_context.py`: Billion Context in the chat:
- `canary_api.py`: The exfiltration test (the Openweight Canary add-on) as the page sees it:
- `capabilities_api.py`: The Settings page's side of capabilities:
- `card_worker.py`: Writes the card of each conversation (tadamoo/cards.py), in the background.
- `catalog.py`: The models the Download panel offers:
- `changes.py`: The change journal:
- `chat_folders.py`: Chat's folders:
- `chatcode.py`: Chat:
- `chatctx.py`: The chat page's context policies (POST /api/chat/context):
- `checkpoints_api.py`: The page's view of file checkpoints:
- `cli_commands.py`: The commands that start with a slash, carried out for the terminal (`tadamoo`, and a line that starts with the prefix):
- `coding_prefs.py`: What the person accepted for each project folder:
- `components.py`: The optional parts of TaDaMoo and how each is installed:
- `computer_api.py`: GET and POST /api/computer, POST /api/computer/install:
- `config.py`: Server settings:
- `config_check.py`: Checks a --config file without starting the server:
- `connectors_api.py`: The read side of the Connectors tab.
- `connectors_install.py`: Installing and removing what the Connectors tab lists, with the machinery the harness already has (tadamoo/discovery):
- `contact_refs.py`: A name written with a `#` in front, attached to it (`#Martina`, `#Martina Rossi`), is a contact the person already has:
- `contacts_api.py`: The Contacts tab.
- `control.py`: The secret of the control routes (/api/control/*), asked for with --control-secret:
- `conv_nodes.py`: The messages of every conversation as immutable nodes.
- `darkweb_api.py`: The dark web option over the API (this PC only):
- `decision_api.py`: Models > Decision:
- `decision_catalog.py`: The decision models that can be downloaded from Models > Decisional:
- `deliveries.py`: Messages that reach a conversation from a schedule, a plan or another conversation, and what becomes of them.
- `diagram_fix.py`: Repairing a Mermaid diagram that the page could not draw.
- `doctor.py`: The Python half of `basalt doctor` (and of the checks `basalt serve` runs first):
- `downloads.py`: Downloading the catalog's models from Hugging Face (serve/catalog.py), from the Download panel of the web page, and the voice models…
- `engine_host.py`: The engine the Loader started in place of Basalt-Plus's own:
- `engine_install.py`: Install an engine into bin/&lt;engine>/ from a local folder or an archive the person points to.
- `engine_needs.py`: What an engine needs on this PC beyond its download.
- `engines.py`: The inference engines the Loader can drive, which hardware each runs on, and which Models tabs a PC shows.
- `export_api.py`: The route logic of the conversation export:
- `exportdoc.py`: The conversation as a document:
- `exportoffice.py`: The Word (.docx) and OpenDocument (.odt) writers for serve/exportdoc.py:
- `external_agent.py`: Programs outside TaDaMoo on its own port (7232):
- `file_owners.py`: Setting which conversation owns a shared file:
- `files_api.py`: The files of this PC a phone may browse and read:
- `flag_table.py`: The flag table, data/flags.toml:
- `frontend.py`: Text-only layer between API clients and the engine (no model, no GPU).
- `gate_prefs.py`: What the person chose about how a turn is checked before it ends:
- `gui_editor.py`: The door of the owner's editor of the interface.
- `handler.py`: The HTTP server and its request handler:
- `handler_body.py`: Reading a request's body (plain and chunked, with the size and time limits) and watching its client.
- `hardware.py`: This PC's processor and GPU as the Loader's computed safe values need them, read when asked (nothing is assumed about the machine):
- `health_store.py`: The health data of the watch and of Watch_ECG, kept on the PC for the `watch-health` plugin (skills/plugins/watch-health).
- `heavy_api.py`: The routes of the heavy-job swap (serve/heavy_swap.py), from the PC the server runs on.
- `heavy_forward.py`: The Chat page and the voice service while the local model is out for a heavy job (docs/heavy-swap.md):
- `heavy_holders.py`: What holds the GPU for the local model, and how to make it let go for a while and take it back:
- `heavy_swap.py`: A heavy job that needs the whole GPU (a video, a big image) can put the local model to sleep and send the conversations to a provider the person…
- `hf_cache.py`: The folder of Hugging Face's downloads, when the one the PC names is not there.
- `hf_models.py`: Ready .basalt models published on Hugging Face, for the setup wizard (web/setup.js).
- `hw_profile.py`: Which build of the GPU libraries a PC gets.
- `idle_services.py`: Our own copy of a program a knowledge feature runs (MinIO for the images, PostgreSQL for the database), one per programs folder:
- `image_ids.py`: Image references scoped by an API key or an unguessable HTTP conversation token.
- `import_api.py`: The page's side of import:
- `inference.py`: The inference settings of a conversation:
- `inference_api.py`: One way for every screen (web, desktop, Android) to read and change the inference settings of a component, from the same data.
- `inference_profiles.py`: The one place where the inference settings of a component are worked out.
- `installs.py`: Whole functions of TaDaMoo, each installed end to end with one button:
- `intake_prefs.py`: What the person chose about the questions and suggestions of the Chat and the Agent:
- `knowledge_prefs.py`: What the person chose about the knowledge the Chat and the Agent can reach:
- `lang.py`: The language of the messages (Italian or English, for now):
- `langcheck.py`: Grammar and language check of a text in the Chat:
- `learned_api.py`: The side of Settings > Memories > Learned capabilities:
- `lengthprobe.py`: The reply length of the model in use:
- `lessons_api.py`: The Lessons page's side:
- `limits.py`: The time limits that end silent work, read from one place:
- `literal_tags.py`: Protect quoted control tokens during chat rendering and recover their plain-text spans.
- `live.py`: The requests being answered, by id and by session, so a client can steer one while it runs (answer now).
- `llamacpp.py`: llama-server (llama.cpp) as a second engine the Loader can run beside Basalt-Plus's own, mostly to hold a small model for the technical session.
- `llamacpp_api.py`: The routes under /api/llamacpp:
- `llm_api.py`: The Providers page's side of llmswitch:
- `loader.py`: The Loader:
- `loader_api.py`: The Loader's endpoints:
- `local_power.py`: The models on this PC that unload by themselves when nobody uses them, and the server in standby that loads the Machine Default when a prompt comes.
- `longflow.py`: The proactive long-answer flow (docs/longform.md):
- `markup.py`: Tool-call markup in the answer that never became a call:
- `mcp_apps_api.py`: What the page needs to show MCP Apps:
- `mcp_auth_api.py`: Signing in to the remote MCP servers the person approved:
- `mcp_sandbox.py`: The origin that serves the sandbox of MCP Apps (docs/mcp-apps.md).
- `mdexport.py`: A Markdown file turned into another document, with no model:
- `media_api.py`: The route of the picture and video tools (tadamoo/media), so the page and the model can tell whether they can be used.
- `memories_api.py`: The Memories page's side:
- `memory_worker.py`: Learning for the person's memories, in the background, only while the GPU has nothing else to do.
- `messaging.py`: Messages between conversations (docs/session-messaging.md):
- `model_list.py`: GET /v1/models and GET /v1/models/{id}:
- `modelbench.py`: What was measured about each model, kept between runs, and the figures the Model converter page compares.
- `models.py`: The models folders and what is in them, for the Loader, the Settings page and the desktop app.
- `mods_api.py`: The mods on this PC, for the screens:
- `monitor.py`: API request monitor:
- `native_fetch.py`: The compiled part of an engine, downloaded instead of built:
- `netaddr.py`: Where the person is, as far as the network says:
- `netwatch.py`: The security monitor:
- `netwatch_api.py`: The page's view of the security monitor:
- `network_api.py`: Settings > Network:
- `origin_guard.py`: Which requests a browser page of another site, or a DNS name pointed at this PC (DNS rebinding), may make.
- `outbox_api.py`: L'outbox:
- `output_parser.py`: The streaming output parser:
- `parking.py`: The books of the model cache:
- `persona_learning_worker.py`: A personality learns from a conversation once it has ended, in the background (tadamoo/persona_learning.py does the learning).
- `personal_skills_api.py`: The page's side of the personal skills:
- `personas_api.py`: Settings > Personalities:
- `personas_compat.py`: callAPIcall's `/personas` routes, answered from TaDaMoo's own personalities (`serve/personas_api.py`):
- `plan_wait.py`: Settling a wait that is written in words:
- `plans.py`: The server's side of the planner:
- `pool_load.py`: Cold pool startup and memory admission.
- `profiles.py`: Saved configurations, shared by the web UI, the desktop app and the start scripts:
- `projector.py`: A vision projector the engine's image encoder can read, made from one it cannot.
- `projects.py`: The folders of the Agentic coding tab.
- `prometheus.py`: Prometheus text exposition format (0.0.4) for GET /metrics.
- `prompt.py`: A prompt sent to the engine as text:
- `prompt_prefix_cache.py`: Bounded LRU prefix cache for pre-tokenized post-image prompts and serialized GENI payloads.
- `protocol.py`: The engine protocol's streaming input:
- `rag_add_api.py`: Adding documents to an archive in a batch, and saying how an archive stands:
- `rag_api.py`: The Knowledge tab:
- `rag_db_api.py`: The Database section of a project's settings:
- `rag_discover_api.py`: Adding to an archive from a request in words, over the API:
- `rag_images_api.py`: Where the images of the documents are kept, from the Knowledge settings.
- `rag_jobs.py`: The long jobs of the knowledge archives:
- `rag_postgres_api.py`: A separate PostgreSQL of our own, for the knowledge archives' database (Knowledge > Database):
- `rag_sync_api.py`: The refresh of knowledge archives over the API:
- `rea_api.py`: Reverse engineering with REA (the rea-agents add-on):
- `rea_install.py`: Installing the programs REA uses:
- `register_api.py`: The page's side of the register of open work (Tasks tab, `/tasks`):
- `remote.py`: Phones and other clients away from this PC.
- `req_check.py`: Which requirements of a file are not met in the Python that runs this, so that an update installs only those.
- `review.py`: Review of the agent's file edits, one change block (hunk) at a time.
- `router.py`: Router:
- `router_queue.py`: Replica affinity, queue admission and swap scheduling under the router condition.
- `router_status.py`: What the router reports:
- `routines_api.py`: The routines of the agent (tadamoo/scheduler.py) as the server's API.
- `security.py`: The API key check and the exposure test for a server without an API key.
- `self_study.py`: The studies of TaDaMoo's own limits, run by the server (tadamoo/selfstudy.py):
- `server.py`: OpenAI, Anthropic and Responses endpoints over an engine that maps token ids to tokens.
- `server_key.py`: The server's key, changed from a client and applied at once.
- `service.py`: Service:
- `service_core.py`: The service's constants and small helpers, and its state:
- `service_finish.py`: A request's bookkeeping on the status page:
- `service_load.py`: Loading and unloading the model, the VRAM reserve, parking, sleep and wake.
- `service_prompt.py`: A request's prompt:
- `service_raw.py`: Raw completions:
- `service_sleep.py`: Whether an engine may be held asleep:
- `service_status.py`: What the service reports:
- `service_stream.py`: A streaming-input session:
- `service_tadamoo.py`: What TaDaMoo adds to Service:
- `service_think.py`: The thinking of a reply:
- `service_turn.py`: A request's wait for its turn:
- `session_budget.py`: How much of a conversation's day a conversation has spent, in tokens (serve/agent_sessions.py `over_budget`, used by the delivery queue to refuse…
- `session_dates.py`: Per-session pinning of a template's clock-dependent text.
- `sessions_move.py`: Moving the folder that holds the conversations' files:
- `settings.py`: The settings page's view of the --config file:
- `setup_api.py`: The setup wizard (web/setup.js):
- `skills_api.py`: The page's side of the skill manager (Settings > Skills, and the `/install-skill` command of the Chat).
- `smarthome_api.py`: Settings > Smart Home on the server:
- `start_checks.py`: What the settings alone say about a start:
- `start_models.py`: Plan model placement and validate model and replica settings before starting engines.
- `startup.py`: The start-up registration of the configured models:
- `summarylevels.py`: A text summarised at one of four levels, in the technical session:
- `supervisor.py`: The engine's supervisor inside the server:
- `tab_editor.py`: Changing a plan or a cron job, or making a new cron job, by telling the harness what to do, from the tab of that plan or job.
- `target_api.py`: The Target Loop on the server:
- `technical.py`: The technical session for the server's own quick jobs, and for the voice service, which speaks HTTP and has no routed client.
- `telegram_service.py`: The Telegram bot of TaDaMoo:
- `terminal_prefs.py`: What the person chose for the command line of API-CLI (the prefix that sends a line to the harness, the colour of the agent's answer, the server…
- `tool_calls.py`: Tool calls in model output:
- `totals.py`: Persistent token counts and pricing for the basalt server.
- `traces_api.py`: The traces of the Chat and Agent conversations for the LOGS page:
- `userdata.py`: Where a user's own TaDaMoo settings live, apart from the caches.
- `voice_adopt.py`: Adopts the voice models that are already on this disk:
- `voice_api.py`: The routes of Settings > Voice:
- `voice_avatar.py`: The Voice tab's avatar requests that the JSON proxy (voice_proxy.py) cannot carry, and the avatar settings.
- `voice_avatar_ensure.py`: The avatar loads when it is asked for, not with the Loader's Load.
- `voice_calls.py`: What differs from the Voice for a phone call:
- `voice_catalog.py`: The voice models TaDaMoo can install on request:
- `voice_clone_sample.py`: A voice sample to clone a voice from, for the engines that keep the sample (XTTS v2, Qwen3-TTS):
- `voice_compat.py`: callAPIcall's routes, republished on TaDaMoo's own port:
- `voice_connector.py`: The Android connector:
- `voice_consent.py`: The questions the voice service puts to the person about the knowledge archives:
- `voice_engine_weights.py`: The weights the personalised avatar engines load, pinned to the commit of the upstream repository they are in:
- `voice_engines_env.py`: Creates the Python environments of the heavy voice engines and of the avatar in TaDaMoo's own `voice-engines` folder.
- `voice_engines_jobs.py`: The Python environments of the heavy voice engines, made from the interface:
- `voice_gateway_relay.py`: The phone's way to the voice gateway:
- `voice_install.py`: Installs voice models and the Python environments they need without the interface, for the setup of the program:
- `voice_lend.py`: The VRAM the voice functions borrow from the model's expert cache while the model keeps running.
- `voice_loader.py`: The order of loading and the VRAM of the voice functions (Models > Voice services, the "Voice functions" dialog).
- `voice_phone_call.py`: A call the person places from the phone app:
- `voice_proxy.py`: What the Voice tab may ask of the voice service, through the server:
- `voice_rag.py`: What the voice service may ask of the knowledge archives:
- `voice_rag_api.py`: The HTTP side of `serve/voice_rag.py`:
- `voice_resolve.py`: Which archives a voice function may use:
- `voice_service.py`: TaDaMoo's view of the voice service, the Python process the desktop app starts (voice/service.py).
- `voice_settings.py`: Settings > Voice:
- `voice_stt.py`: The voice service's speech to text, for the Telegram bot:
- `voice_stt_web.py`: The files a browser needs to recognize speech by itself, with Cohere Transcribe 2 Nano:
- `voice_zonos3.py`: ZONOS3-Mini's clip to clone, from the Voice settings:
- `vram_api.py`: The routes of the VRAM broker (serve/vram_broker.py), from the PC the server runs on and, for the lease routes, from the voice service with its token.
- `vram_broker.py`: The VRAM broker:
- `vram_explorer.py`: VRAM Explorer:
- `wallet_api.py`: What the person keeps for payments and bookings:
- `web_files.py`: The web console's files:
- `websearch_api.py`: Settings > Web search:
