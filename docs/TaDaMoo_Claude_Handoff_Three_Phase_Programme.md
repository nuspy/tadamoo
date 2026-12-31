# TADAMOO — HANDOFF TO CLAUDE CODE
## Three-phase controlled programme: integrity, product evolution, synthetic cognition

**Document type:** execution handoff and operating contract  
**Source investigation:** `state_of_art_4_GPT.md`  
**Investigation date stated in source:** 31 December 2026  
**Repository state stated in source:** `master`, commit `f0e7f7f37`, with uncommitted changes; the report also records that `HEAD` moved to `adbca276d` while the investigation was being written.  
**Important:** this handoff is a working basis, not a final specification and not authorization to modify anything.

---

# 0. Your assignment and the division of responsibility

You are Claude Code, the implementation and repository-execution agent for TaDaMoo. You are receiving an investigation report produced by a previous analysis pass. That report is valuable and unusually detailed, but it is **not a definitive or infallible description of the current system**.

Your job is to work through three distinct development phases, in sequence, under the owner's direct review and approval. You must not collapse the phases into one large implementation, and you must not decide unilaterally what should be built.

The architectural interpretation, selection of objectives, trade-offs and approval of the development direction belong to the owner and the independent reviewer coordinating this programme. Your role is to:

1. validate the relevant facts against the current repository and runtime evidence;
2. prepare a precise, bounded plan for the current phase;
3. stop and wait for the owner's review, corrections and explicit approval;
4. implement only the approved plan;
5. validate and document the implementation;
6. only after that phase is complete, prepare the plan for the next phase and again wait for approval.

**Do not begin implementation now. Your first deliverable is a Phase 1 plan only.**

The required control loop is:

`Investigate current state → propose one phase plan → STOP for owner review → receive explicit approval/corrections → implement approved scope → test and report → propose next phase plan → STOP again.`

No approval for one phase implies approval for any later phase. Approval of a plan is not permission to exceed its scope.

# 1. The three phases and their distinct purposes

## Phase 1 — Restoration, Integrity and Capability Reconciliation

**Purpose:** establish a trustworthy, coherent and dependable baseline for the TaDaMoo that already exists.

This phase is not a redesign and not a feature-expansion exercise. It should address verified defects, broken or disconnected execution paths, data-integrity risks, regressions, misleading system descriptions and incomplete capabilities that are already part of TaDaMoo's intended/current functionality.

Potential work areas, subject to validation and approval:

- persistence and recovery defects;
- A2A task durability and lifecycle problems;
- Outbox data model and operations;
- memory, session, conversation deletion and privacy consistency;
- completion verification and false-positive completion decisions;
- error/lesson/course mechanisms and whether they actually improve subsequent execution;
- permission boundaries, particularly source-code modification and actions performed at `auto` permission;
- stale or misleading capability/self-description information;
- inaccurate provider identity and usage attribution;
- documentation/code/configuration discrepancies;
- incomplete or disconnected capabilities that should already work;
- tests and observability needed to establish that the restored behaviour works.

Do not treat every item above as an automatic fix. First confirm that it is still present, understand its intended semantics, identify dependencies and assess risk. Some behaviours may be deliberate owner decisions, not defects. Preserve intentional decisions.

**Phase 1 exit condition:** the agreed baseline defects and regressions are either corrected and validated, explicitly deferred with reasons, or confirmed not to be defects. The owner receives an accurate current-state report and a reliable test baseline.

## Phase 2 — Product Evolution: TaDaMoo as a top-tier autonomous harness

**Purpose:** add and integrate new capabilities beyond restoring the existing system, turning TaDaMoo into a more capable, reliable, extensible and genuinely useful autonomous harness.

This phase may consider improvements to:

- goal and project orchestration;
- long-running work, durable task state and resumption;
- agent and sub-agent coordination;
- tools, MCP, connectors, skills and deterministic task recipes;
- external actions and secretary workflows;
- memory retrieval, coordination and lifecycle;
- quality assurance and independent verification;
- multimodal, voice, desktop and browser workflows;
- local/cloud model routing and resource management;
- observability, safety, permissions and user control;
- product UX and operational reliability.

These are candidate domains, not a predetermined feature list. Build the phase plan from the validated Phase 1 baseline, the owner's product goals and the leverage of each architectural change. Identify dependencies and avoid duplicating capabilities already present.

**Phase 2 exit condition:** the owner-approved product evolution scope is implemented, integrated, tested and documented, with measurable acceptance criteria for each delivered capability.

## Phase 3 — Synthetic Cognition Research Track

**Purpose:** conduct a controlled architectural experiment into synthetic cognition and emergent system-level properties. The goal is to investigate functional prerequisites and mechanisms that may contribute to continuity, self-modeling, metacognition, self-regulation, initiative and integrated cognition. This is a research track, not a claim that the system is or will be conscious.

This phase must be isolated from the production/mainline system:

- use a dedicated branch, proposed name `experimental/synthetic-cognition` unless the owner approves another;
- keep the experiment disabled by default;
- do not silently alter production prompts, memory, permissions or execution behaviour;
- make experimental state and telemetry separable from ordinary user data;
- provide reproducible experiments, controls and comparison conditions;
- distinguish explicit rules, prompt effects, memory effects, model-generated behaviour and cross-component emergence;
- operationalize hypotheses and define observable indicators before interpreting results;
- record negative results and alternative explanations;
- never label a behaviour as evidence of subjective experience merely because it looks human-like.

Candidate research areas include continuity of self-representation across sessions, autobiographical reconstruction, stable and changing identity variables, internal goal maintenance, autonomous question generation, metacognitive monitoring, prediction and self-regulation loops, memory feedback, controlled internal activity and attractor-like dynamics. The latter must be given operational definitions and measurable state variables; do not use “attractor” as a metaphor presented as a mathematical finding.

**Phase 3 exit condition:** a reproducible experimental architecture and evaluation report exist, with clearly stated results, limitations and open questions. A negative or inconclusive result is a valid outcome.

---

# 2. How to treat `state_of_art_4_GPT.md`

The report is a substantial source of leads and evidence. It is not ground truth. Treat every conclusion as a **provisional finding that must be checked before it becomes an implementation requirement**.

## 2.1 What the report is useful for

It provides:

- a broad architecture map and execution-flow diagrams;
- a 295-row claim matrix, with evidence levels and statuses;
- a register of 16 candidate emergent behaviours;
- a Git milestone timeline;
- a description of persistent stores and data structures;
- a list of technical-integrity observations;
- an autonomy and continuity assessment;
- 25 additional capabilities not in the original claim inventory;
- a list of verification gaps, owner questions and evidence locations;
- a tool inventory and module index.

Use these as an investigation index. Do not mechanically convert report rows into tickets.

## 2.2 Important limitations explicitly acknowledged by the report

The report itself states that:

- the investigation read the agent loop, session, stack, awareness, memory extraction, personas, lessons, completion, self-study, A2A server, outbox, permissions, provider client and voice brains closely;
- much of the planner, media, newscast, RAG, connectors, mods, mobile, desktop and C++ engine was inspected mainly by header, interface and callers;
- no live model call, GUI test, GPU benchmark, browser test, telephone test or external action was performed;
- the report did not read private note contents;
- more than 500 Python test files, plus C++, Flutter and desktop tests, were not run;
- not every Git commit was read;
- unused functions inside modules were not searched for;
- the working tree was not clean and another session was editing it during the investigation;
- the inspected commit and the current/running service commit were not conclusively reconciled.

Therefore, broad claims about areas inspected only superficially must remain provisional. A code path being present is not proof of end-to-end operation. A missing ledger event is not proof that a feature was never used. A test passing in isolation is not proof that the real deployment behaves identically.

## 2.3 Evidence levels are not confidence in correctness

The report's E0–E5 scale is a useful description of evidence type and repetition. Preserve the distinction between:

- source code exists;
- the code is connected to an execution path;
- logs or persisted records show use;
- repeated real-world observations exist;
- the behaviour is correct, safe and meets its intended purpose.

E4/E5 usage evidence does not establish correctness. High confidence in a report's description does not mean the underlying feature is well designed. A feature can be operational and still be defective.

For each finding you rely on, record separately:

1. whether the report's factual observation is confirmed;
2. whether the current code still has the same implementation;
3. whether the behaviour is intended;
4. whether the behaviour is correct;
5. whether the issue is in scope for the current phase.

## 2.4 False positives, false negatives and interpretive errors

Actively look for all of the following:

- **False positive:** the report calls something broken, absent, disconnected or unsafe, but current code or intended semantics show otherwise.
- **False negative:** the report says a feature is present or no regression exists, but an unexamined path, runtime condition or integration defect disproves that.
- **Stale finding:** the code changed after the inspected commit.
- **Wrong attribution:** a behaviour is attributed to the wrong module, model, persona, provider or trigger.
- **Incomplete causal explanation:** observed behaviour is real but the proposed mechanism is only one possible explanation.
- **Overgeneralization:** a result from one model, one environment, one persona or one test is treated as universal.
- **Missing context:** a deliberate owner choice, an external service constraint or an unindexed/deleted session changes the interpretation.
- **Metric ambiguity:** a count is correct but its denominator, time window, definition or data-retention bias makes the conclusion misleading.
- **Test contamination:** tests ran while another session was editing related files; verify that test results correspond to a stable tree.

Do not assume the report's claims about “no regressions”, “no clearly dead modules”, or any feature's operational status are exhaustive. The report explicitly says some searches were not done.

## 2.5 Conflicts and uncertainty must remain visible

Do not silently choose one account when report, code, Git history, runtime records and owner recollection disagree. Maintain a discrepancy register with:

- report statement;
- current observation;
- evidence source and commit;
- competing explanations;
- confidence;
- what would resolve the disagreement.

Do not rewrite historical facts to make the architecture look consistent.

---

# 3. Initial findings from the report that deserve particular attention

These are the most consequential findings identified in the report. They are **investigation priorities, not approved changes**. Verify each against the current repository and owner intent.

## 3.1 Repository and baseline integrity

- The report examined `f0e7f7f37`, but says `HEAD` moved to `adbca276d` during the investigation.
- It reports uncommitted and untracked changes at both the start and end, including RAG-related work and other local changes.
- It says the running service's exact commit was not established and the `VERSION` file pointed to a much earlier commit.

This is a critical baseline issue. Before any code change, establish the actual current branch, HEAD, worktree state, running process/version if safely observable, and whether concurrent work is still in progress. Never reset, clean, stash, checkout over, overwrite or “tidy” pre-existing work. Do not assume the report's repository state is still current.

## 3.2 Memory scope and lifecycle

- The report says the short-term memory retrieval window is 14 days, not the previously described three weeks.
- It says the 14-day window filters retrieval rather than expiring old notes; older short notes remain stored.
- Personal memory is encrypted, using AES-256-GCM and a device key; the report says the binary format is known to the program and is not intrinsically opaque.
- The technical session makes extraction decisions, but the quality of those decisions was not evaluated.
- Several memory systems are separate: personal, persona, project, lessons, past conversation index, task register and plans.
- The report says memory extraction calls in the inspected usage log went to cloud providers, with cloud permission enabled.

Do not change the retention window or storage semantics just because the original description differs. Establish the owner's intended policy, privacy expectations, current settings and actual prompt injection path first. Treat cloud transmission of personal memory as a privacy and consent question, not simply a performance issue.

## 3.3 Completion verification

- The report records 153 send-backs from the completion mechanism.
- It says the judge is normally the same model as the author and that uncertainty resolves to “yes”.
- It says the check before 20 December did not inspect the actual result in the way the later mechanism does.
- It identifies false-positive completion as an unmeasured risk.

This is a high-leverage issue. Verify the current implementation, acceptance criteria, timeout behaviour, false-positive/false-negative behaviour and whether the system can distinguish “attempted”, “produced”, “checked” and “verified complete”. Do not replace the mechanism before establishing its contract and compatibility.

## 3.4 Lessons and error correction

- Lessons and outcomes are persisted and scoped.
- The report finds no evidence that lessons reduce repeated errors.
- It records invalid tool calls and argument repair, including an example of repeated use of the wrong argument name.

The existence of a lesson store is not evidence of learning. Establish whether lessons are retrieved at the right time, are specific enough, are applied, and measurably change future outcomes. Do not equate prompt injection with successful behavioural correction.

## 3.5 Self-development and source modification

- A self-development chain exists in code, including study, proposal, judge, Git and local release components.
- The report says the chain was built around 20–21 December and no accepted change was found to have travelled through the entire chain.
- The reporting switch is off in the user's data, even though the code default differs.
- The 7 December self-analysis incident is only partially confirmed: source inspection, diagnosis, code proposal and permission request are supported; the scripted rebuild and restart were not found in indexed conversations.
- The report states that ordinary `auto` permission does not itself prevent source modification; the two-consent policy applies within the self-development chain.

Treat this as a high-risk boundary. Do not enable, expand or exercise self-modification during Phase 1 unless a separately approved test plan explicitly authorizes a disposable test copy. Clarify the relationship between general file-editing tools, permission levels and the dedicated self-development chain. The user's approval gate in this programme always overrides any autonomous agent behaviour.

## 3.6 A2A durability

- A2A client and server are present and have evidence of use.
- A2A tasks are reportedly held in memory and lost on restart, while some conversation state and mappings persist.

Verify task lifecycle, status, artifacts, deduplication, expiry, recovery and the consequences of restart. This is a strong Phase 1 candidate if confirmed, but do not assume the right persistence semantics without checking the protocol and owner's expectations.

## 3.7 Outbox integrity and semantics

The report says the Outbox:

- has fields `id`, `from`, `text`, `timestamp`, `done`;
- has no recipient field;
- has no deletion operation, only a read/done marker;
- rewrites the complete JSON file under a lock with temporary-file replacement;
- was manually written rather than generated by TaDaMoo's self-development chain.

The atomic replacement is a protective measure, not necessarily a defect. Missing recipient/deletion may or may not violate the intended contract. Verify actual callers, data ownership, concurrent access, delivery semantics and the owner's intention before proposing changes.

## 3.8 Deletion, privacy and retention mismatch

- The report says deleting a conversation removes its folder and ledger, but its text remains searchable in `past.db`.
- It distinguishes ordinary deletion from a separate `forget` operation.
- It notes a discrepancy between the UI/API wording (“for good”) and retained searchable content.

This is a potentially serious semantic/privacy mismatch. Determine exactly what delete, private, forget, archive and retention each mean, what is removed from every store, what is recoverable, and what the UI promises. Do not delete user data or run destructive tests. Use synthetic data in isolated test directories.

## 3.9 Permission and Rule-of-Two behaviour

- Chat, voice and Telegram were reported at `auto` permission.
- The report says the Rule of Two exists but may not ask for confirmation at `auto`.
- It notes that ordinary `auto` permission may allow source modifications outside the dedicated self-development chain.

Verify the effective permission model end-to-end, including browser, desktop, shell, files, payments, external actions, source changes, connectors and voice. Do not assume a named safety mechanism enforces a policy in every route. Treat permission changes as security-sensitive and require explicit owner approval.

## 3.10 Model/provider identity and observability

- The provider ID `lmstudio` was reportedly associated with a cloud Qwen model, making logs misleading.
- Usage attribution reportedly lacks a function name in a large share of rows.
- The actual running service commit was not known.

Verify provider identity, model identity, route selection and usage attribution. Avoid renaming or migrating provider configuration without checking backward compatibility and user-owned settings.

## 3.11 Emergent behaviour findings

The report records 16 candidate emergent behaviours. Particularly important examples include:

- bedtime/rest suggestions across voice conversations, with no explicit rule found; persona notes and local time may contribute, but the cause is not isolated;
- self-inspection of repository/source code, with a reported 115/120 result in one-model tests documented elsewhere, not repeated in this investigation;
- a workaround in which the model edits a data file using shell when a dedicated tool is missing;
- the model stopping and asking before changing its own source in a particular test set, despite no universal code gate being identified;
- a model describing a control that the code did not actually enforce;
- persona learning feeding a rolling profile back into future prompts, creating a possible feedback loop.

Do not collapse these into “emergent consciousness” or dismiss them as mere LLM text. For each behaviour, separate the observation from the causal hypothesis. Preserve small behaviours and feedback loops as first-class evidence. Phase 3 research must build on controlled, reproducible mechanisms, not on narrative interpretation alone.

## 3.12 Additional capabilities found

The report lists 25 capabilities beyond the initial inventory, including:

- tamper-evident audit ledger;
- Rule of Two and untrusted-input screening;
- council of advisers;
- steering/queueing/suspending messages during tasks;
- workspace checkpoints and rewind;
- conversation replay;
- learning by observing the user;
- deterministic recipes (capture exists, implementation incomplete);
- dark-web search;
- heavy-job model swap and VRAM broker;
- network/disk monitor;
- language checks;
- camera/smart-home and watch-health interfaces;
- ACP editor integration;
- OpenAI/Anthropic-compatible agent endpoints;
- MCP Apps;
- Claude Code-compatible mods;
- meeting assistance and desktop dictation;
- local decision model;
- conversation forgetting;
- model conversion/quantisation and LoRA support, with training suspended.

Do not overlook these in future architecture planning. However, the report marks several as code-present but unobserved, so verify their actual integration and readiness before relying on them.

---

# 4. Mandatory operating protocol — plan, approval, implementation, review

This protocol applies independently to each phase.

## 4.1 Before preparing a plan

For the current phase only:

1. Re-read the relevant report sections and trace each important finding to current code.
2. Check the current repository baseline and any concurrent work.
3. Identify owner decisions or missing information that materially affect the plan.
4. Separate confirmed defects from hypotheses and opportunities.
5. Map dependencies and shared components that could be affected.
6. Identify tests that can run safely and tests that require explicit authorization.
7. Estimate risk, reversibility, migration needs and rollback strategy.

You may do read-only inspection to prepare the plan. Do not modify code, configuration, databases, memory, prompts, branches or runtime state.

## 4.2 Required contents of every phase plan

Every plan must contain:

1. **Objective and non-goals** — exactly what the phase will and will not do.
2. **Validated findings** — report claims confirmed against current code/runtime, with file and symbol references and current commit.
3. **Rejected or corrected findings** — false positives, stale observations, wrong interpretations and why they were rejected.
4. **Unresolved findings** — evidence still missing and how it will be obtained.
5. **Scope** — concrete deliverables and explicitly excluded areas.
6. **Architecture impact** — components, execution paths, data stores, APIs, prompts, UI and integrations affected.
7. **Implementation sequence** — small, reviewable steps with dependencies.
8. **Data and migration impact** — schema, persistence, retention, backward compatibility, backups and recovery.
9. **Security and permissions** — trust boundaries, approvals, secrets, external actions and potential privilege changes.
10. **Tests and validation** — unit, integration, regression, end-to-end, failure/recovery and manual tests as appropriate.
11. **Acceptance criteria** — objective, measurable pass conditions for each deliverable.
12. **Rollback plan** — how to revert safely without destroying user work or data.
13. **Risks and alternatives** — including the option not to change something.
14. **Files likely to change** — and files that must not be touched.
15. **Owner decisions required** — ask only questions that cannot be resolved from evidence.
16. **Estimated work breakdown** — do not invent false precision; identify uncertainty.
17. **Post-implementation evidence** — what report, test output and diff will prove completion.

## 4.3 Approval gate

After presenting the plan, stop. Do not start implementation, create a branch, edit a file, change a setting, migrate data, install dependencies or perform external actions.

Wait for the owner's explicit review and approval. The owner may correct, remove, reorder or add items. Incorporate those corrections and present the revised plan if necessary.

Only an unambiguous approval of the current plan authorizes implementation of that plan.

Silence, an ambiguous acknowledgement, approval of a different phase, or an earlier approval does not count.

## 4.4 Implementation after approval

Once approved:

- implement only the approved scope;
- preserve unrelated and pre-existing changes;
- work in small steps and maintain a clear diff;
- do not opportunistically refactor adjacent code;
- do not silently change APIs, data formats, prompts, permission levels or user settings;
- do not use real external services or real user data for tests unless explicitly approved;
- create backups/migrations only as specified in the approved plan;
- stop and report if new evidence materially changes the plan, reveals a safety issue, or requires out-of-scope work;
- request approval for a plan amendment before proceeding with the changed scope.

## 4.5 Completion report for each phase

After implementation, provide:

- approved plan versus actual work;
- files and symbols changed;
- concise explanation of each change;
- tests run and exact results;
- tests not run and why;
- acceptance criteria passed/failed;
- migration and data effects;
- security/permission effects;
- known limitations and remaining risks;
- Git diff/commit references (only if commits were authorized);
- rollback instructions;
- outstanding work.

Do not describe a feature as complete merely because code was written. State whether it is implemented, integrated, tested, operationally observed and repeatable.

Only after the owner accepts the phase completion report may you prepare the next phase plan.

---

# 5. Phase-specific instructions

## 5.1 Phase 1 plan — what to prioritize

The first plan must be a **validation and integrity plan**, not a broad wish list. Start with the report's highest-impact issues and any current-state changes since the report's inspected commit.

At minimum, assess these workstreams and recommend which belong in Phase 1:

A. Repository baseline, concurrent edits, current service version and test reproducibility.  
B. Conversation deletion / forget / privacy semantics and persistence consistency.  
C. Completion verification correctness and false-positive risk.  
D. Permission boundaries and source-modification safety.  
E. A2A task durability and recovery.  
F. Outbox semantics and data integrity.  
G. Memory retention, retrieval and cloud-processing policy.  
H. Lessons/course effectiveness and repeated tool-call errors.  
I. Provider/model identity and usage attribution.  
J. Documentation and capability self-description discrepancies.  
K. Any additional verified regression or integrity issue found during current inspection.

Do not automatically implement all A–K. Explain severity, evidence, owner intent needed, dependencies and recommended sequencing. Some items may be deferred to Phase 2 if they are new capabilities rather than restoration/integrity work.

The first response after receiving this handoff must be the Phase 1 plan and any essential questions. Do not provide Phase 2 or Phase 3 implementation plans yet. A brief outline of their purpose is already provided here; their detailed plans must be based on the completed preceding phase.

## 5.2 Phase 2 plan — product evolution

Do not start this plan until Phase 1 implementation and validation are complete and the owner has accepted the Phase 1 completion report.

Use the Phase 1 baseline to identify the highest-leverage product improvements. Prioritize coherent capabilities and complete user workflows rather than accumulating disconnected features. Consider whether existing modules can be integrated or completed before creating new architecture.

For each proposed capability, define the user problem, end-to-end workflow, dependencies, failure handling, permission model, observability and measurable acceptance criteria.

## 5.3 Phase 3 plan — synthetic cognition

Do not start this plan until Phase 2 is complete and accepted, unless the owner explicitly changes the sequence.

The plan must be a separate research design, not a production feature roadmap. Define hypotheses, state variables, experimental conditions, baselines, controls, logging, reproducibility, safety boundaries and criteria that could falsify each hypothesis. Keep the experiment isolated in its own branch and disabled by default. Include comparisons that distinguish prompt conditioning, memory effects, model priors and genuine cross-component dynamics.

---

# 6. Cross-cutting engineering rules

These rules apply to all phases:

- **Preserve user work.** Never discard uncommitted changes or untracked files. Do not use destructive Git commands as a shortcut.
- **Establish the baseline.** Record branch, HEAD, status and relevant running version before each phase and before implementation.
- **No scope creep.** New findings discovered during implementation go into a change proposal; they do not automatically enter the current phase.
- **No unapproved external side effects.** No purchases, bookings, calls, emails, messages, account changes or production operations without explicit authorization.
- **No unapproved security changes.** Permission defaults, approval gates, credentials, data exposure and source modification require explicit review.
- **Protect personal data.** Use synthetic fixtures for destructive, privacy, retention and recovery tests. Do not print secrets or private memory content in reports.
- **Tests must be attributable.** Record exact commit/tree, commands, environment and results. Do not claim a test validates files that changed concurrently.
- **Test beyond the happy path.** Include malformed inputs, timeouts, restarts, duplicate events, partial writes, concurrent operations and recovery where relevant.
- **Maintain backward compatibility** unless the owner approves a breaking change and migration.
- **Document observable behaviour.** Update documentation only within approved scope and ensure it matches implementation.
- **Keep hypotheses separate from facts.** Especially for emergent behaviour and cognition-related work.
- **Do not equate autonomy with safety or correctness.** Greater autonomy requires stronger observability, permissions and recovery.
- **Do not equate a human-like output with an internal capability.** Trace the mechanism and evaluate it.

---

# 7. Required first response from Claude Code

Your first response must contain only the following:

1. A concise acknowledgement that you understand the three-phase sequence and the mandatory approval gates.
2. The current repository baseline you have observed through read-only inspection (branch, HEAD, worktree status, and whether concurrent edits or running-version ambiguity remain). If you cannot inspect it, say so plainly.
3. A Phase 1 plan, with the required contents from section 4.2.
4. A short list of essential owner decisions/questions that cannot be resolved from the repository.
5. An explicit statement that **no files, code, configuration, data, branches or runtime state have been modified** and that you are waiting for review and approval.

Do not implement anything in this first response. Do not prepare detailed Phase 2 or Phase 3 plans. Do not create the experimental branch. Do not make commits.

---

# 8. Final instruction

The purpose of this programme is not to make TaDaMoo change as quickly as possible. It is to make changes in a way that preserves what already works, reveals what is actually true, corrects what is genuinely broken, and evolves the system deliberately.

The investigation report is a map, not the territory. Verify it. Challenge it. Extend it where incomplete. Correct it where wrong. Preserve uncertainty where evidence is insufficient.

The owner must remain in control of every phase. **Plan first. Wait for review and explicit approval. Implement only what was approved. Validate. Then plan the next phase.**
