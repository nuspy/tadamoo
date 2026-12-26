<p align="center"><a href="#get"><img src="docs/assets/readme/banner.webp" width="100%" alt="TaDaMoo. Say it once. Ta-da, it's done."></a></p>

<p align="center"><b>The model thinks. The harness acts.</b></p>

A language model on its own receives text and returns text. To work, it needs hands — tools that touch files, sites and programs. It needs memory, to know what happened yesterday. It needs rules about what it may do alone and what it must ask, and a record of what it actually did.

That set of things is called a **harness**. TaDaMoo builds it around the model you choose: an engine on your own graphics card, a subscription you already pay for, a cloud service. The result of a request is a changed file, a made booking, a ready summary — not just text to copy. Memory, plans and skills belong to the harness, so you can change model and find everything where you left it. And the risk is yours to set, from "ask always" to "automatic". It even has a real phone line — inbound and outbound calls, run locally through an Android phone and a €4 Bluetooth dongle,. Its avatar joins your Zoom, Teams and Google Meet meetings — presenting, answering, or whispering answers only to you. It controls your desktop by voice or chat — "open that window, take this, write the other thing, copy it there, bring it into Paint". And almost everything is configured by telling it in chat what to change, not by hunting checkboxes in a settings maze.

TaDaMoo — *ta da moon… to the moon*.

<p align="center">
  <a href="https://github.com/nuspy/tadamoo/releases/tag/windows-harness-v5.5"><img src="https://img.shields.io/badge/Download-Windows-ff8a1f?style=for-the-badge&logoColor=white" height="42" alt="Download Windows"></a>
  <a href="https://github.com/nuspy/tadamoo/releases/tag/linux-complete-v5.5"><img src="https://img.shields.io/badge/Download-Linux-6f5cff?style=for-the-badge" height="42" alt="Download Linux"></a>
  <a href="https://github.com/nuspy/tadamoo/releases/tag/android-v5.4"><img src="https://img.shields.io/badge/Download-Android-19b6d8?style=for-the-badge" height="42" alt="Download Android"></a>
</p>

<p align="center"><a href="https://tadamoo.com">tadamoo.com</a> · English · <a href="README.it.md">Italiano</a> · <a href="#andrea">Andrea Taini</a><br><sub>⭐ Like it? A star helps other people find it.</sub></p>

<p align="center"><a href="docs/assets/readme/video/shan.mp4"><img src="docs/assets/readme/video/shan.webp" width="640" alt="Shan"></a><br><sub><b>This is Shan.</b> Voice and lips are made by TaDaMoo, on the PC. Press to hear her.</sub></p>

<br clear="right">

## Six ideas that are not in a chat

<br clear="right">

### 1. Skills distilled into deterministic scripts

<img align="right" src="docs/assets/readme/art/skill.webp" width="180" alt="">

A task the agent repeats with the model is observed: inputs, tool calls, results. The steps that do not change from one run to the next become code, with written preconditions and postconditions. The model stays only where the input genuinely varies — where language must be understood. Generated tests are compared against the original executions; if a precondition stops holding, the skill falls back to the model instead of failing silently.

The cost of a frequent task drops from minutes of model time to a function call, and the result is reproducible. You can also force it by hand: press *Make a skill* under a request, mark what changes, and the conversation becomes a button — one `.pskill` file you can run on this PC or another. Or press record and do the job yourself: it learns the steps, finds what changes each time, and repeats it alone.

<br clear="right">

### 2. Goals with constraints, plans that rewrite themselves

<img align="right" src="docs/assets/readme/art/plans.webp" width="180" alt="">

Give a goal and constraints — budget, deadline, what not to do. The agent builds a graph of steps with dependencies: actions, sensors, decisions, merges, tasks handed to you. It executes and monitors. If a step fails for a real impossibility, the change propagates to the steps that depend on it, alternatives are searched, and the consequences are reported to you. Every rewrite is a revision with history and restore; rules prevent oscillation between two equivalent plans. Steps that involve other people or bookings wait for your yes without stopping independent branches. Every external input carries provenance, time and reliability, and never changes your goals by itself.

Underneath sits a register of tasks per project — subtasks ten levels deep, what is done and what is missing — that survives context compaction and that you and the agent edit as the same list. Routines run a prompt on a schedule, in your own words ("every morning at 8, read me the news"). Everything that truly needs you waits in one list, on the PC, in the browser and as a notification on the phone.

<br clear="right">

### 3. Real phone calls — local, inbound and outbound, for the price of a €4 dongle

<img align="right" src="docs/assets/readme/art/phone.webp" width="180" alt="">

TaDaMoo telephones **locally, with an Android phone and a €4 USB Bluetooth dongle** — no telephony device to buy, no voice-platform subscription, no cloud provider, no per-minute bill. The phone does not have to be old — the newest model works too; the point is that the drawer phone you were about to throw away, even a 15-year-old one, becomes your agent's line instead of e-waste. Your agent has a real phone line, on your own hardware, with no cloud in the middle.

**Outbound.** The agent calls suppliers, offices, restaurants. Before dialling it prepares a context matrix: what it knows, what it may say, what it must not say, and which outcome it must bring home. It greets as soon as the other side answers, says on whose behalf it calls, and speaks with the voice of a personality. Real calls start only with your explicit yes. A missing or uncertain answer is recorded as a result, not hidden as an error; transcript and audio stay in the case record.

**Inbound.** It also answers. Who gets what is decided by an **authorization matrix tied to your address book**: contacts organized in groups, each group with its own permissions — who may be told what, who gets a message taken, who is put through to you. And before any detail is given, the caller is verified two ways at once: the **radio wave** itself and the **caller number** — security that does not rest on a name spoken into the phone.

It also answers on Telegram. Speech recognition and synthesis run with the rest of the system, on your machine.

*State: calls work, inbound and outbound, and have been used with real people — many of them. The telephony path is young and keeps improving, but the hard part, a local line for €4, is done.*

<br clear="right">

### 4. It sits in your meetings

<!-- placeholder for dedicated robot image: docs/assets/readme/art/meetings.webp (council.webp used meanwhile) -->
<img align="right" src="docs/assets/readme/art/council.webp" width="180" alt="">

More than a note-taker: the avatar — with its figure, or voice only — joins a **Zoom, Teams or Google Meet** call as a declared participant. It can present the content of your project archive (RAG), answer questions out loud in the meeting, and follow who is speaking by voice recognition.

Or it can stay silent for everyone else and work **privately on one person's device**, as a copilot: a topic comes up out of nowhere, and it suggests the answer in real time, drawing on company information and general knowledge together — so nobody has to say "let me check and we'll reconvene". The meeting does not get postponed. Its window is invisible during screen sharing: share your screen and the copilot does not appear in it.

Afterwards it produces the full record and sends it to the participants: a resume of the meeting, the decisions taken, the action points with their owners, a summary, and a corrected transcript — multilingual, with who said what. Activate the right project first and its archive is what the avatar knows; other projects' documents stay segregated, so one client's meeting never sees another client's papers.

<sub>Meeting copilot and invisible window were committed in the companion repo in June 2026.</sub>

<br clear="right">

### 5. It controls your desktop

<img align="right" src="docs/assets/readme/art/desktop.webp" width="180" alt="">

Tell it to open a window, take this, do that, write the other thing, copy it there, bring it into Paint — by voice or by chat.

The mechanism is concrete, not a screen-sharing trick. TaDaMoo reads the **accessibility/DOM tree of the desktop and the browser** — every control, row and field as structured objects, seen directly, not interpreted from a picture. It acts with **mouse, keyboard, scroll and drag**, on the screen you choose, with an instant stop when you move the mouse to a corner. Because it can act by element and not only by pixels, it works even with **models that have no vision at all**: the model reads the window's structure and says which element to press, what to type, where to copy. Old Windows programs, thousand-row lists, dialogs with no API — if you can operate it with a mouse, TaDaMoo can be told to operate it for you, under the same permission levels as everything else: ask first, or automatic, your choice per conversation.

*"Open the folder, copy the pictures into Paint, save it as the cover."* One sentence, spoken or typed. There is a recording of exactly that further down this page.

<sub>Desktop control (computer_* tools, agent-desktop backend) shipped in this repo in November 2026.</sub>

<br clear="right">

### 6. Configured by talking, not by settings

<img align="right" src="docs/assets/readme/art/settings.webp" width="180" alt="">

Almost everything in TaDaMoo is configured the way you would ask a colleague: in chat. There is no pilgrimage through settings pages, checkboxes and dropdowns to find the one toggle that does what you want. You say what to change, and the harness changes it:

- *"From now on, answer me in English and keep it short."*
- *"Add Anna to the family group, and let her calls through even at night."*
- *"Use the big model for planning and the fast one for chat."*
- *"Every morning at 8, read me the news and my first three tasks."*
- *"Connect Notion."* — found, compared, installed with your yes.
- *"In meetings, suggest answers only to me; never speak unless I ask."*

Models, voices, contacts and their groups, permissions, routines, connectors, memory: the configuration surface is the conversation itself. Settings screens exist where a picture is clearer than a sentence, but they are the exception, not the toll you pay before the product works.

<br clear="right">

## Approval is the architecture, not an option

<!-- placeholder for dedicated robot image: docs/assets/readme/art/approval.webp (vault.webp used meanwhile) -->

<img align="right" src="docs/assets/readme/art/vault.webp" width="180" alt="">

Most agent tools bolt a confirmation dialog onto an autonomous loop. TaDaMoo is built the other way round: the permission level is a property of each conversation — *Plan only*, *Read only*, *Ask first*, *Automatic* — switchable mid-task, with rules you can write as hooks and a class of safe verification commands. When the agent is about to do something that affects the machine, you have three answers: this call, this conversation, from now on. Unattended runs never wait for you; the only exceptions are of merit, not prudence — plans involving other people, bookings, resources the agent does not control. Those stay queued as questions. Everything else continues.

Untrusted text stays text: pages, files and tool results are fenced as data, an instruction gate and a Rule of Two check watch for prompt injection, and what a stored lesson says is never obeyed as an order.

<br clear="right">

## It improves itself — and can always go back

<img align="right" src="docs/assets/readme/art/evolve.webp" width="180" alt="">

When a tool is missing, the agent can study its own code, write the tool, test it, and show you the change; you say yes or no. It creates its own skills, lessons and connectors — the structural engine is not self-modified. Its changes live in a git copy of their own, and every file it edits for you has a checkpoint taken before the edit: one click undoes it, block by block, and a rewind takes a safety snapshot first. Every action lands in an append-only, hash-chained log you can verify, so "what did it do, and why" always has an answer.

*State: self-improvement is in active development and already produces skills and lessons; code changes need a git copy of the source and your approval.*

<table>
<tr>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/evolve.webp" width="230" alt="It improves itself"><h3>It improves itself</h3>Missing tool? It studies its code, writes the tool, tests it, shows you the diff. You decide.</td>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/rewind.webp" width="230" alt="And it can always go back"><h3>And it can always go back</h3>Checkpoints before every edit, hash-chained log of every action. One click undoes it.</td>
</tr>
<tr>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/connectors.webp" width="230" alt="“Connect Notion.” Connected."><h3>“Connect Notion.” Connected.</h3>Skills, MCP servers, apps and plugins, found and installed from the chat — with your yes, and an install never runs a package's scripts.</td>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/settings.webp" width="230" alt="Set it up by talking"><h3>Set it up by talking</h3>“Switch to the big model for planning.” “Let Anna's calls through at night.” Almost everything is configured in chat — no checkbox pilgrimage.</td></tr>
<tr>
<td colspan="2" align="center" valign="top"><h3>It sits in your meetings</h3>Avatar or voice-only on Zoom, Teams and Google Meet: presents your project archive, answers aloud, or whispers answers only to you — invisible while you share your screen. Resume, decisions, action points and a corrected multilingual transcript, sent to the participants.</td>
</tr>
<tr>
<td colspan="2" align="center" valign="top"><h3>It controls your desktop</h3>By voice or chat: open the window, take this, copy it there, bring it into Paint. Accessibility/DOM tree of desktop and browser, mouse and keyboard — even with a model that has no vision.</td>
</tr>
</table>

<br clear="right">

## Hands: files, web, desktop, code

<img align="right" src="docs/assets/readme/art/coding.webp" width="180" alt="">

- **Computer control.** Fifteen tools: the accessibility/DOM tree of any window and of the browser — objects seen directly, so even a model with no vision acts by element — every row of a long list, mouse, keyboard, scroll and drag, on the screen you choose, with an instant stop when you move the mouse to a corner. Old Windows programs and thousand-row lists included: it reads to the last row.
- **The web.** Search, read, and drive Edge or Chrome for forms, bookings and purchases, in a browser built around the vault (below). Lists are gathered whole, through scrolling and pagination; when a page asks for a person, it calls you.
- **Files and documents.** Read, edit and write files; Word, Excel, PowerPoint, PDF, CSV, images, read in pieces and checked before being offered back to you. Long texts — a chapter, a report, a translation — are planned in parts, each written, checked and corrected, then the whole checked again.
- **Agentic coding.** A role per conversation, the checks your project seems to have, a worktree of its own on a git folder, and blocks of changes you keep or undo. Diffs are applied as staged changes, never as a commit you did not make.
- **Tools that grow.** Any MCP server's tools, MCP apps shown beside the conversation, skills and plugins searched online and proposed with a comparison when you are away. Every skill is also a command.

<h2 align="center">Talk to your desktop</h2>
<p align="center"><a href="docs/assets/readme/video/desktop.mp4"><img src="docs/assets/readme/video/desktop.webp" width="760" alt="Talk to your desktop"></a><br>One sentence, spoken or typed. It opens the folder, copies the pictures, starts Paint. Real recording, waits cut and sped up.</p>

<h2 align="center">“Publish my book.”</h2>
<p align="center"><a href="docs/assets/readme/video/book.mp4"><img src="docs/assets/readme/video/book.webp" width="760" alt="“Publish my book.”"></a><br>It converts the manuscript, rebuilds the cover to size, fills in every page and presses publish. Real recording on a test site, sped up.</p>

<br clear="right">

## Memory, context, and a head that stays clear

<img align="right" src="docs/assets/readme/art/library.webp" width="180" alt="">

Long work fails in chats because the context fills and the thread is lost. TaDaMoo runs six layers of reduction as the context fills — limits on tool output, masking of old results, compaction of older steps even inside a single turn of hundreds of tool calls, a policy for a full chat, short records for old long replies, and a Billion Context proxy. A technical session on the side — its own slot, or a small second model — does the housekeeping: compacting, checking answers, rewriting prompts, judging relevance. The main conversation stays clean and little VRAM is spent.

Memory is short and long term: who you are, where you live, the people in your life, your tastes, what you worked on lately — encrypted on disk, readable and editable by you, with a switch for what may go to a cloud model. Lessons from past tasks — what failed, what worked, how to avoid the mistake — are Markdown you can correct. Knowledge archives (RAG) are per project: documents split by structure, embedded, searched by meaning and by words, with figures and sources, and active only where you allow them — so a meeting about one project never sees another project's documents.

<br clear="right">

## Personalities, voice, avatar

<img align="right" src="docs/assets/readme/art/voices.webp" width="180" alt="">

A personality is a name, a way of talking, a standing prompt, a language, a voice, an avatar, and a memory of its own that learns from each conversation. Six colleagues are one button away — the Critic, the Analyst, the Exact one, the Sceptic, the Pragmatist, the Brief one. Voice is full-duplex: you can interrupt, it lowers its voice and remembers what it had not yet said; it follows the language you speak. Seven speech engines, cloned voices kept on your PC, recognition that runs locally. Avatars load on request — a face costs VRAM, so it is your decision, every time.

<br clear="right">

## Many minds, and agents that meet agents

<img align="right" src="docs/assets/readme/art/handshake.webp" width="180" alt="">

**The war room.** Advisers with roles — proposer, critic, engineer — and a moderator debate a hard question round by round until they agree. Each adviser can run a different model and personality, so several LLMs argue the same problem; the cost is shown first.

**Sessions that write to each other.** Type `@`, choose a session: it receives your text, wakes if idle, and works. Both conversations show the exchange.

**A2A, with trust rings.** Another agent — yours on another machine, or a friend's — can delegate tasks to TaDaMoo over the A2A protocol. You choose the networks, the keys and the permissions it gets. The design principle: your memory is for you and your data, not for other agents. A known agent gets a scoped, expiring session; an unknown one may propose, never dispose — it can suggest an appointment, not book it — and its input never enters long-term memory. External agent input is untrusted data until a trusted source promotes it.

<h2 align="center">The war room</h2>
<p align="center"><a href="docs/assets/readme/video/war-room.mp4"><img src="docs/assets/readme/video/war-room.webp" width="760" alt="The war room"></a><br>Several agents, each with its own model if you like, and one hard question.</p>

<h2 align="center">Answers you can see</h2>
<p align="center"><img src="docs/assets/readme/video/chat.webp" width="760" alt="Answers you can see"><br>Charts, diagrams, pictures and files, right in the chat, with sources named.</p>

<br clear="right">

## Your cards stay yours

<img align="right" src="docs/assets/readme/art/vault.webp" width="180" alt="">

Passwords, cards and personal data sit in an encrypted vault. The model never sees them: it writes a placeholder, and the real value is filled at the last step, only on the site the entry names. The agent can pay on the web within limits you set. A secrets broker keeps API keys away from the model, and a security monitor watches the network connections and disk writes of the model processes.

<br clear="right">

## Any model, any way — profiles, not swaps

<img align="right" src="docs/assets/readme/art/models.webp" width="180" alt="">

TaDaMoo is not tied to one engine or vendor, and each function — chat, agent loop, voice, planner, compaction, checks — can use a different model. You also say what is allowed to leave your PC.

On your own GPU, switching model is not a swap: a **profile** is a holistic preset — context length, KV-cache management, memory loading, active experts, SSD/RAM offload — tuned as a whole, because on one card VRAM is the binding constraint across weights, cache, voice and avatar. Two engines, one active at a time, run by the same server: **Basalt-Plus** for NVIDIA Blackwell (RTX 50), with a Loader that predicts memory and speed before anything is loaded; **Strata** for RTX 20/30/40, AMD, Intel, Apple and unified-memory machines. Or skip the GPU entirely: Claude through your Claude Code subscription, OpenAI through Codex, token factories, the makers' APIs, or a local llama.cpp/vLLM/LM Studio server.

The server also speaks outward: one port serves the bare loaded model for editors and tools; another serves the **agent**, with tools and memory, one conversation per program.

<br clear="right">

## What else it does while you have a coffee

<table>
<tr>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/record.webp" width="150" alt="Show it once"><br><b>Show it once</b><br>Record yourself doing the job. It learns the steps, marks what changes, repeats it alone.</td>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/skill.webp" width="150" alt="Or keep what it did"><br><b>Or keep what it did</b><br><i>Make a skill</i> turns a conversation into a deterministic script with preconditions — a button.</td>
</tr>
<tr>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/phone.webp" width="150" alt="It makes phone calls"><br><b>It makes — and takes — phone calls</b><br>Local telephony via an old Android and a €4 Bluetooth dongle. Context matrix, your yes before dialling, authorization matrix per contact group, transcript in the record.</td>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/desktop.webp" width="150" alt="It talks, you interrupt"><br><b>It talks, you interrupt</b><br>Full-duplex voice and avatars; it stops, lowers its voice, remembers the unsaid.</td>
</tr>
<tr>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/coding.webp" width="150" alt="It writes code"><br><b>It writes code</b><br>Own worktree, project checks, changes kept or undone block by block.</td>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/plans.webp" width="150" alt="Plans that fix themselves"><br><b>Plans that fix themselves</b><br>A goal becomes a graph; a failed step propagates, alternatives are searched, you are told.</td>
</tr>
<tr>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/cron.webp" width="150" alt="It works at night"><br><b>It works at night</b><br>Routines in your own words; what needs you waits in one list, with a phone notification.</td>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/lists.webp" width="150" alt="It reads to the last row"><br><b>It reads to the last row</b><br>Long lists, many pages, old Windows programs — gathered whole, not sampled.</td>
</tr>
<tr>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/sidekick.webp" width="150" alt="It keeps its head clear"><br><b>It keeps its head clear</b><br>A technical session compacts and checks on the side, so long jobs stay on track.</td>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/library.webp" width="150" alt="It knows your documents"><br><b>It knows your documents</b><br>Per-project archives, searched by meaning and words, active only where you allow.</td>
</tr>
<tr>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/handshake.webp" width="150" alt="Agents that meet agents"><br><b>Agents that meet agents</b><br>A2A with trust rings: known agents scoped, unknown ones propose, never dispose.</td>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/voices.webp" width="150" alt="Pick a voice"><br><b>Pick a voice</b><br>Seven speech engines, cloned voices, recognition on your PC.</td>
</tr>
<tr>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/vault.webp" width="150" alt="Your cards stay yours"><br><b>Your cards stay yours</b><br>Encrypted vault; the model sees placeholders, filled only on the named site.</td>
<td width="50%" align="center" valign="top"><img src="docs/assets/readme/art/models.webp" width="150" alt="Any model"><br><b>Any model</b><br>Local profiles, subscriptions, APIs — a different model per function if you like.</td>
</tr>
<tr>
<td colspan="2" width="100%" align="center" valign="top"><img src="docs/assets/readme/art/android.webp" width="150" alt="In your pocket"><br><b>In your pocket</b><br>Android app: chat, voice, avatars, and a tap to approve what waits for you.</td>
</tr>
</table>

<h2 align="center" id="get">Get it</h2>

| | | |
|---|---|---|
| **Windows** | the harness: no graphics card needed, it answers through your provider | [**Download**](https://github.com/nuspy/tadamoo/releases/tag/windows-harness-v5.5) |
| **Windows, RTX 50** | everything, with the Basalt engine for RTX 50 cards | [**Download**](https://github.com/nuspy/tadamoo/releases/tag/windows-v5.5) |
| **Linux** | with the engine | [**Download**](https://github.com/nuspy/tadamoo/releases/tag/linux-complete-v5.5) |
| **Linux server** | without the engine | [**Download**](https://github.com/nuspy/tadamoo/releases/tag/server-linux-v5.5) |
| **Android** | the phone app | [**Download**](https://github.com/nuspy/tadamoo/releases/tag/android-v5.4) |

Run the setup, open TaDaMoo, say hello.

<h2 id="andrea">Built by Andrea Taini</h2>

One person, about 5000 hours. Write to me at **[a.taini@gmail.com](mailto:a.taini@gmail.com)** if you want to:

- **use it in a company** with US$10 million or more in yearly revenue (you need a licence, and I answer fast);
- **hire me** or build something together;
- **buy the project** or invest in it.

Free for people, and for organisations under US$10 million in yearly revenue. The source is open to read; the terms are in the [LICENSE](LICENSE).

**Want to know how it works?** The [technical README](README.technical.md) has every function, the models and the benchmarks. There is also a [manual](docs/harness-manual.md), and [tadamoo.com](https://tadamoo.com) tells the same story in 120 languages.
