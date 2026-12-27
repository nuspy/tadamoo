<p align="center"><a href="#get"><img src="docs/assets/readme/light/header.webp" width="100%" alt="TaDaMoo. Say it once. Ta-da, it's done."></a></p>

<p align="center"><b>The model thinks. The harness acts.</b></p>

A language model on its own receives text and returns text. To work, it needs hands — tools that touch files, sites and programs. It needs memory, to know what happened yesterday. It needs rules about what it may do alone and what it must ask, and a record of what it actually did.

That set of things is called a **harness**. TaDaMoo builds it around the model you choose: an engine on your own graphics card, a subscription you already pay for, a cloud service. The result of a request is a changed file, a made booking, a ready summary — not just text to copy. Memory, plans and skills belong to the harness, so you can change model and find everything where you left it. And the risk is yours to set, from "ask always" to "automatic". It even has a real phone line — inbound and outbound calls, run locally through an Android phone and a €4 Bluetooth dongle. Its avatar joins your Zoom, Teams and Google Meet meetings — presenting, answering, or whispering answers only to you. It controls your desktop by voice or chat. And almost everything is configured by telling it in chat what to change, not by hunting checkboxes in a settings maze.

TaDaMoo — *ta da moon… to the moon*.

<p align="center">
  <a href="https://github.com/nuspy/tadamoo/releases/tag/windows-harness-v5.5"><img src="https://img.shields.io/badge/Download-Windows-ff8a1f?style=for-the-badge&logoColor=white" height="42" alt="Download Windows"></a>
  <a href="https://github.com/nuspy/tadamoo/releases/tag/linux-complete-v5.5"><img src="https://img.shields.io/badge/Download-Linux-6f5cff?style=for-the-badge" height="42" alt="Download Linux"></a>
  <a href="https://github.com/nuspy/tadamoo/releases/tag/android-v5.4"><img src="https://img.shields.io/badge/Download-Android-19b6d8?style=for-the-badge" height="42" alt="Download Android"></a>
</p>

<p align="center"><a href="https://tadamoo.com">tadamoo.com</a> · English · <a href="README.it.md">Italiano</a> · <a href="#andrea">Andrea Taini</a><br><sub>⭐ Like it? A star helps other people find it.</sub></p>

<p align="center"><a href="docs/assets/readme/video/shan.mp4"><img src="docs/assets/readme/video/shan.webp" width="640" alt="Shan"></a><br><sub><b>This is Shan.</b> Voice and lips are made by TaDaMoo, on the PC. Press to hear her.</sub></p>

## TaDaMoo vs the famous harnesses

![TaDaMoo vs the famous harnesses](docs/assets/readme/light/harness-comparison.webp)

| Mechanism | **TaDaMoo** | ChatGPT | Gemini | Claude | Muse | OpenClaw | Hermes | OpenHuman |
|---|---|---|---|---|---|---|---|---|
| Model on your hardware | ✅ local, holistic profiles | — cloud | — cloud | — cloud | — cloud | ✅ any/local | ✅ any/local | ✅ local |
| VRAM arbitration model/avatar/voice | ✅ lease broker | — | — | — | — | — | — | — |
| Context: originals kept, identifier audit | ✅ 6 layers | ◐ compact | ◐ 1M window | ✅ auto-compact | ◐ compact | ◐ compact | ◐ snapshot | ◐ pack |
| Memory segregated per project (RAG) | ✅ per-project | ◐ memory | ◐ notes | ◐ project notes | ◐ memory | ◐ markdown | ◐ bounded | ◐ hosted default |
| Approvals per channel, Rule of Two | ✅ 4 levels | ◐ confirm | ◐ confirm | ✅ modes/hooks | ✅ approval cards | ◐ permissive default | ◐ gate | ✅ gate |
| Done verified, not declared | ✅ Target Loop | ◐ tests | ◐ tests | ◐ hooks | ◐ verify | ◐ heartbeat | ◐ budget | ◐ breaker |
| Desktop control by structure | ✅ UIA/DOM tree | ◐ cloud VM | — | ◐ computer use | ◐ browser | ◐ paired | ◐ browser | ✅ desktop |
| Real phone calls, own line | ✅ Android + €4 dongle | — | — | — | — | ◐ messaging | ◐ gateways | — |
| Meeting copilot, invisible window | ✅ Zoom/Teams/Meet | — | ◐ Meet notes | ◐ visible Meet | — | ◐ channels | ◐ Teams gateway | — removed |
| Personality / avatar / cloned voice | ✅ multiple | ◐ voice | ◐ voice | — | ✅ avatar | ◐ identity | ◐ voice | ◐ mascot |
| War Room council debate | ✅ 200 advisers | ◐ agents | ◐ agents | ◐ subagents | ◐ subagents | ◐ sessions | ◐ delegation | ◐ graphs |
| REA + weights canary + dark web | ✅ integrated | — | — | — | — | — | — | — |
| Benchmarks integrated | ✅ BFCL/SWE/Terminal-Bench | — | — | — | — | — | — | — |
| Voice timbre recognition | ✅ WavLM | — | — | — | — | — | — | — |
| Price / licence | Free under US$10M, source-available | $20/mo, closed | paid, closed | $20/mo, closed | free/paid, closed | free, MIT | free, MIT | GPL, beta |

*● native · ◐ partial / cloud add-on · — not native. Checked 27 December 2026.*

## Six ideas that are not in a chat — and everything around them



<table>
<tr>
<td width="62%" valign="top">
<h3>1. Skills distilled into deterministic scripts</h3>
<p>A task the agent repeats with the model is observed: inputs, tool calls, results. The steps that do not change from one run to the next become <b>code</b>, with written preconditions and postconditions. The model stays only where the input genuinely varies — where language must be understood. Generated tests are compared against the original executions; if a precondition stops holding, the skill falls back to the model instead of failing silently.</p>
<p>The cost of a frequent task drops from minutes of model time to a function call, and the result is reproducible: same input, same steps, same outcome — auditable like software, not sampled like a chat. You can also force it by hand: press <i>Make a skill</i> under a request, mark what changes, and the conversation becomes a button — one <code>.pskill</code> file you can run on this PC or another. This is how an agent stops being a recurring expense and starts being an asset that compounds.</p>
</td><td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/skill.webp" width="100%" alt="Robot turning chat into a deterministic skill"></td>
</tr>
</table>

<table>
<tr>
<td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/plans.webp" width="100%" alt="Robot following a branching goal plan"></td><td width="62%" valign="top">
<h3>2. Goals with constraints, plans that rewrite themselves</h3>
<p>Give a goal and constraints — budget, deadline, what not to do. The agent builds a <b>graph of steps with dependencies</b>: actions, sensors, decisions, merges, tasks handed to you. It executes and monitors. If a step fails for a real impossibility, the change propagates to the steps that depend on it, alternatives are searched, and the consequences are reported to you — not discovered by you three days later.</p>
<p>Every rewrite is a revision with history and restore; rules prevent oscillation between two equivalent plans. Steps that involve other people or bookings wait for your yes without stopping independent branches. Every external input carries provenance, time and reliability, and never changes your goals by itself. Underneath sits a register of tasks per project — subtasks ten levels deep, what is done and what is missing — that survives context compaction and that you and the agent edit as the same list.</p>
</td>
</tr>
</table>

<table>
<tr>
<td width="62%" valign="top">
<h3>3. Real phone calls — local, inbound and outbound, for the price of a €4 dongle</h3>
<p>TaDaMoo telephones <b>locally, with an Android phone and a €4 USB Bluetooth dongle</b> — no telephony device to buy, no voice-platform subscription, no cloud provider, no per-minute bill. The phone does not have to be old; the point is that the drawer phone you were about to throw away, even a 15-year-old one, becomes your agent's line instead of e-waste. A real phone line, on your own hardware, with no cloud in the middle.</p>
<p><b>Outbound:</b> the agent calls suppliers, offices, restaurants. Before dialling it prepares a context matrix — what it knows, what it may say, what it must not say, and which outcome it must bring home. It says on whose behalf it calls, and real calls start only with your explicit yes. Transcript and audio stay in the case record.</p>
<p><b>Inbound:</b> who gets what is decided by an <b>authorization matrix tied to your address book</b>: contacts in groups, each group with its own permissions. Before any detail is given, the caller is verified two ways at once: the <b>radio wave</b> itself and the <b>caller number</b>. Calls work, inbound and outbound, and have been used with real people — many of them.</p>
</td><td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/phone.webp" width="100%" alt="Robot making a real local phone call"></td>
</tr>
</table>

<table>
<tr>
<td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/meetings.webp" width="100%" alt="Robot avatar joining a video meeting"></td><td width="62%" valign="top">
<h3>4. It sits in your meetings</h3>
<p>More than a note-taker: the avatar — with its figure, or voice only — joins a <b>Zoom, Teams or Google Meet</b> call as a declared participant. It can present the content of your project archive (RAG), answer questions out loud in the meeting, and follow who is speaking by voice recognition.</p>
<p>Or it stays silent for everyone else and works <b>privately on one person's device</b>, as a copilot: a topic comes up out of nowhere, and it suggests the answer in real time, drawing on company information and general knowledge together — so nobody has to say “let me check and we'll reconvene”. Its window is invisible during screen sharing.</p>
<p>Afterwards it produces the full record and sends it to the participants: resume, decisions, action points with owners, summary, and a corrected multilingual transcript with who said what. Activate the right project first and its archive is what the avatar knows; other projects stay segregated, so one client's meeting never sees another client's papers. <sub>Meeting copilot and invisible window were committed in the companion repo in June 2026.</sub></p>
</td>
</tr>
</table>

<table>
<tr>
<td width="62%" valign="top">
<h3>5. It controls your desktop</h3>
<p>Tell it to open a window, take this, do that, write the other thing, copy it there, bring it into Paint — by voice or by chat. The mechanism is concrete, not a screen-sharing trick: TaDaMoo reads the <b>accessibility/DOM tree of the desktop and the browser</b> — every control, row and field as structured objects, seen directly, not interpreted from a picture.</p>
<p>It acts with <b>mouse, keyboard, scroll and drag</b>, on the screen you choose, with an instant stop when you move the mouse to a corner. Because it acts by element and not only by pixels, it works even with <b>models that have no vision at all</b>. Old Windows programs, thousand-row lists, dialogs with no API — if you can operate it with a mouse, TaDaMoo can be told to operate it for you, under the same permission levels as everything else. <sub>Desktop control shipped in this repo in November 2026.</sub></p>
</td><td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/desktop.webp" width="100%" alt="Robot controlling desktop windows by voice"></td>
</tr>
</table>

<table>
<tr>
<td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/settings.webp" width="100%" alt="Robot configuring itself through chat"></td><td width="62%" valign="top">
<h3>6. Configured by talking, not by settings</h3>
<p>Almost everything in TaDaMoo is configured the way you would ask a colleague: in chat. No pilgrimage through settings pages, checkboxes and dropdowns to find the one toggle that does what you want. You say what to change, and the harness changes it:</p>
<p>“<i>From now on, answer me in English and keep it short.</i>” · “<i>Add Anna to the family group, and let her calls through even at night.</i>” · “<i>Use the big model for planning and the fast one for chat.</i>” · “<i>Every morning at 8, read me the news and my first three tasks.</i>” · “<i>Connect Notion.</i>” — found, compared, installed with your yes. · “<i>In meetings, suggest answers only to me; never speak unless I ask.</i>”</p>
<p>Models, voices, contacts and their groups, permissions, routines, connectors, memory: <b>the configuration surface is the conversation itself</b>. Settings screens exist where a picture is clearer than a sentence, but they are the exception, not the toll you pay before the product works. Everything that can be changed this way, with limits and defaults, is in the <a href="docs/setting-dictionary.md">setting dictionary</a>.</p>
</td>
</tr>
</table>

<table>
<tr>
<td width="62%" valign="top">
<h3>Approval is the architecture, not an option</h3>
<p>Most agent tools bolt a confirmation dialog onto an autonomous loop. TaDaMoo is built the other way round: the permission level is a property of each conversation — <i>Plan only</i>, <i>Read only</i>, <i>Ask first</i>, <i>Automatic</i> — switchable mid-task, with rules you can write as hooks and a class of safe verification commands. When the agent is about to do something that affects the machine, you have three answers: <b>this call, this conversation, from now on</b>.</p>
<p>Unattended runs never wait for you; the only exceptions are of merit, not prudence — plans involving other people, bookings, resources the agent does not control. Those stay queued as questions while everything else continues. Untrusted text stays text: pages, files and tool results are fenced as data, an instruction gate and a Rule of Two check watch for prompt injection, and what a stored lesson says is never obeyed as an order.</p>
</td><td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/approval.webp" width="100%" alt="Robot gatekeeper asking approval"></td>
</tr>
</table>

<h3>It improves itself — and can always go back</h3>

<p align="center"><img src="docs/assets/readme/light/evolve.webp" width="420" alt="It improves itself"></p>

<p>When a tool is missing, the agent can study its own code, write the tool, test it, and show you the change; you say yes or no. It creates its own <b>skills, lessons and connectors</b> — the structural engine is not self-modified, so evolution has a fence around it. Its changes live in a git copy of their own, separate from yours. Self-improvement is in active development and already produces skills and lessons; code changes need a git copy of the source and your approval.</p>

<p>Every file it edits for you has a <b>checkpoint taken before the edit</b>: one click undoes it, block by block, and a rewind takes a safety snapshot first — so even going back is reversible. Every action lands in an <b>append-only, hash-chained log</b> you can verify, so “what did it do, and why” always has an answer. An agent that improves itself is only useful if you can always return to the version that worked. Here, you can.</p>

<p align="center"><img src="docs/assets/readme/light/rewind.webp" width="420" alt="And it can always go back"></p>

<h2>What else it does while you have a coffee</h2>

<table>
<tr>
<td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/coding.webp" width="100%" alt="Robot coding and working with files and web"></td><td width="62%" valign="top">
<h3>Hands: files, web, desktop, code</h3>
<p><b>Computer control:</b> fifteen tools — the accessibility/DOM tree of any window and of the browser, every row of a long list, mouse, keyboard, scroll and drag, instant stop in the corner. <b>The web:</b> search, read, and drive Edge or Chrome for forms, bookings and purchases, in a browser built around the vault; lists are gathered whole, through scrolling and pagination; when a page asks for a person, it calls you.</p>
<p><b>Files and documents:</b> Word, Excel, PowerPoint, PDF, CSV, images — read in pieces and checked before being offered back. Long texts are planned in parts, each written, checked and corrected, then the whole checked again. <b>Agentic coding:</b> a role per conversation, your project's checks, a worktree of its own, blocks of changes you keep or undo; diffs are staged changes, never a commit you did not make. <b>Tools that grow:</b> any MCP server's tools, skills and plugins searched online and proposed with a comparison when you are away.</p>
</td>
</tr>
</table>


<h2 align="center">Talk to your desktop</h2>
<p align="center"><a href="docs/assets/readme/video/desktop.mp4"><img src="docs/assets/readme/video/desktop.webp" width="760" alt="Talk to your desktop"></a><br>One sentence, spoken or typed. It opens the folder, copies the pictures, starts Paint. Real recording, waits cut and sped up.</p>

<h2 align="center">“Publish my book.”</h2>
<p align="center"><a href="docs/assets/readme/video/book.mp4"><img src="docs/assets/readme/video/book.webp" width="760" alt="“Publish my book.”"></a><br>It converts the manuscript, rebuilds the cover to size, fills in every page and presses publish. Real recording on a test site, sped up.</p>


<table>
<tr>
<td width="62%" valign="top">
<h3>Memory, context, and a head that stays clear</h3>
<p>Long work fails in chats because the context fills and the thread is lost. TaDaMoo runs <b>six layers of reduction</b> as the context fills — limits on tool output, masking of old results, compaction of older steps even inside a single turn of hundreds of tool calls, a policy for a full chat, short records for old long replies, and a Billion Context proxy.</p>
<p>Memory is short and long term: who you are, the people in your life, your tastes, what you worked on lately — encrypted on disk, readable and editable by you, with a switch for what may go to a cloud model. Lessons from past tasks are Markdown you can correct. Knowledge archives (RAG) are <b>per project</b>: documents split by structure, embedded, searched by meaning and by words, with figures and sources, active only where you allow them.</p>
</td><td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/library.webp" width="100%" alt="Robot in a bright per-project library"></td>
</tr>
</table>

<table>
<tr>
<td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/voices.webp" width="100%" alt="Robot with voices and avatar personalities"></td><td width="62%" valign="top">
<h3>Personalities, voice, avatar</h3>
<p>A personality is a name, a way of talking, a standing prompt, a language, a voice, an avatar, and a memory of its own that learns from each conversation. Six colleagues are one button away — the Critic, the Analyst, the Exact one, the Sceptic, the Pragmatist, the Brief one.</p>
<p>Voice is <b>full-duplex</b>: you can interrupt, it lowers its voice and remembers what it had not yet said; it follows the language you speak. Seven speech engines, cloned voices kept on your PC, recognition that runs locally. Avatars load on request — a face costs VRAM, so it is your decision, every time.</p>
</td>
</tr>
</table>

<table>
<tr>
<td width="62%" valign="top">
<h3>Many minds, and agents that meet agents</h3>
<p><b>The war room:</b> advisers with roles — proposer, critic, engineer — and a moderator debate a hard question round by round until they agree, each possibly on a different model and personality; the cost is shown first. <b>Sessions that write to each other:</b> type <code>@</code>, choose a session — it receives your text, wakes if idle, and works.</p>
<p><b>A2A, with trust rings:</b> another agent can delegate tasks to TaDaMoo over the A2A protocol, on networks, keys and permissions you choose. Your memory is for you and your data, not for other agents: a known agent gets a scoped, expiring session; an unknown one may <b>propose, never dispose</b> — suggest an appointment, not book it — and its input never enters long-term memory.</p>
</td><td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/handshake.webp" width="100%" alt="Robots debating and shaking hands"></td>
</tr>
</table>


<h2 align="center">The war room</h2>
<p align="center"><a href="docs/assets/readme/video/war-room.mp4"><img src="docs/assets/readme/video/war-room.webp" width="760" alt="The war room"></a><br>Several agents, each with its own model if you like, and one hard question.</p>

<h2 align="center">Answers you can see</h2>
<p align="center"><img src="docs/assets/readme/video/chat.webp" width="760" alt="Answers you can see"><br>Charts, diagrams, pictures and files, right in the chat, with sources named.</p>


<table>
<tr>
<td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/vault.webp" width="100%" alt="Robot guarding an encrypted vault"></td><td width="62%" valign="top">
<h3>Your cards stay yours</h3>
<p>Passwords, cards and personal data sit in an <b>encrypted vault</b>. The model never sees them: it writes a placeholder, and the real value is filled at the last step, only on the site the entry names. The agent can pay on the web within limits you set — useful, bounded, and never with your card number in a prompt.</p>
<p>A secrets broker keeps API keys away from the model, and a security monitor watches the network connections and disk writes of the model processes. Convenience without handing your wallet to a language model.</p>
</td>
</tr>
</table>

<table>
<tr>
<td width="62%" valign="top">
<h3>Any model, any way — profiles, not swaps</h3>
<p>TaDaMoo is not tied to one engine or vendor, and each function — chat, agent loop, voice, planner, compaction, checks — can use a different model. You also say what is allowed to leave your PC.</p>
<p>On your own GPU, switching model is not a swap: a <b>profile</b> is a holistic preset — context length, KV-cache management, memory loading, active experts, SSD/RAM offload — tuned as a whole, because VRAM is the binding constraint across weights, cache, voice and avatar. <b>Basalt-Plus</b> for NVIDIA Blackwell (RTX 50), with a Loader that predicts memory and speed before anything loads; <b>Strata</b> for RTX 20/30/40, AMD, Intel, Apple and unified-memory machines. Or skip the GPU: Claude through your subscription, OpenAI through Codex, token factories, makers' APIs, or a local llama.cpp/vLLM/LM Studio server.</p>
</td><td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/models.webp" width="100%" alt="Robot choosing model profiles around a GPU"></td>
</tr>
</table>

<table>
<tr>
<td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/record.webp" width="100%" alt="Robot recording a demonstration and replaying it"></td><td width="62%" valign="top">
<h3>Show it once</h3>
<p>Record yourself doing the job once. TaDaMoo learns the steps, marks what changes from one run to the next, and repeats it alone — the fastest way to teach an agent a procedure that lives in your hands and in an old program with no API.</p>
<p>Combined with distilled skills, a demonstration becomes deterministic software: observed, tested, reproducible, and still able to fall back to the model when reality changes the preconditions.</p>
</td>
</tr>
</table>

<table>
<tr>
<td width="62%" valign="top">
<h3>It works at night</h3>
<p>Routines run a prompt on a schedule, in your own words: “<i>every morning at 8, read me the news</i>”, “<i>on Friday, collect the week's invoices and draft the summary</i>”. While you have a coffee — or sleep — the harness works the list.</p>
<p>Everything that truly needs you waits in <b>one list</b>, on the PC, in the browser and as a notification on the phone. Not twenty dialogs, not a silent failure: one queue of decisions that are actually yours.</p>
</td><td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/cron.webp" width="100%" alt="Robot running scheduled routines"></td>
</tr>
</table>

<table>
<tr>
<td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/lists.webp" width="100%" alt="Robot reading a long list to the end"></td><td width="62%" valign="top">
<h3>It reads to the last row</h3>
<p>Long lists, many pages, old Windows programs: gathered <b>whole, not sampled</b>. Because TaDaMoo reads structured objects instead of screenshots, a thousand-row list is data it can walk to the end, row by row, without guessing what a picture might contain.</p>
<p>That is the difference between an agent that demos well and one that finishes the boring job: pagination, scrolling, dialogs with no API — handled, checked, and reported.</p>
</td>
</tr>
</table>

<table>
<tr>
<td width="62%" valign="top">
<h3>It keeps its head clear</h3>
<p>A technical session on the side — its own slot, or a small second model — does the housekeeping: compacting, checking answers, rewriting prompts, judging relevance. The main conversation stays clean and little VRAM is spent on janitorial work.</p>
<p>Long jobs stay on track because somebody is watching the context while the agent works — the unglamorous machinery that separates a harness from a chat window.</p>
</td><td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/sidekick.webp" width="100%" alt="Helper robot compacting context beside the main robot"></td>
</tr>
</table>

<table>
<tr>
<td width="38%" align="center" valign="top"><img src="docs/assets/readme/light/android.webp" width="100%" alt="Robot in a smartphone app"></td><td width="62%" valign="top">
<h3>In your pocket</h3>
<p>The Android app puts chat, voice and avatars in your pocket, with a tap to approve what waits for you. Start a job at your desk, approve the one decision that needs you from the train, read the result when it lands.</p>
<p>Your harness stays on your machine; your phone is the remote control — and, with a €4 dongle, also its phone line.</p>
</td>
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

One person, more than 5,000 hours. Write to me at **[a.taini@gmail.com](mailto:a.taini@gmail.com)** if you want to:

- **use it in a company** with US$10 million or more in yearly revenue (you need a licence, and I answer fast);
- **hire me** or build something together;
- **buy the project** or invest in it.

Free for people, and for organisations under US$10 million in yearly revenue. The source is open to read; the terms are in the [LICENSE](LICENSE).

**Want to know how it works?** The [technical README](README.technical.md) has every function, the models and the benchmarks. There is also a [manual](docs/harness-manual.md), and [tadamoo.com](https://tadamoo.com) tells the same story in 120 languages.
