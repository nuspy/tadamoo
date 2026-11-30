# Inference settings: profiles, and what each component changes in its own

How the model answers (thinking level, sampling, the most a reply may write, steps per answer, end-of-turn bias, where the context is masked and folded, stop
strings, system prompt, structured output, context patterns) is set by a **profile**, and a component keeps only the profile it follows and its own differences.

## Profiles

A profile is an inference preset of `presets.json` (`serve/profiles.py`): a name, an id, a version and the settings. It is complete: every setting is in it, and
a setting with no value (`null`) is left to the model or the provider. A preset saved before presets had ids gets one fixed by its name; the id stays when it is
saved again or renamed, and the version grows with each save.

**Machine Default** is the profile a component follows when it has chosen no other (id `machine-default`, the same on every PC). It is never deleted: deleting it
puts the program's own values back. Without it the program's own values apply (`serve/inference_profiles.py` `BUILTIN`).

## What a component keeps

`{"profile": "<id>", "overrides": {...}}`, or `{"plan": "<id>", "overrides": {...}}` for a conversation that carries a plan out. A key missing from the
overrides is taken from the profile; a key whose value is `null` is set to "no value", which removes what the profile gives; any other value is the
component's own. The settings in force are worked out at every call, from the program's own values, the profile (of the plan), then the overrides
(`inference_profiles.resolve`), so saving a profile reaches every component that follows it, running ones included. A profile that is gone gives way to Machine
Default and the overrides stay. Changing the profile of a component keeps its overrides.

| component | kept in | notes |
|---|---|---|
| conversation (Chat with tools, Agentic coding) | record `inference_ref` (`agent_sessions.json`) | the record also holds what the process runs with (`effort`, `temperature`, `sampling`...), worked out again from the reference at every start and every change |
| plan | `profile.inference` of the plan | a conversation that carries the plan out follows it; a step may have its own thinking level (`effort`), on top of everything |
| personal skill | `inference` in its definition | the skill's `ai()` calls; none: Machine Default. The skill is written at the highest level the route offers |
| RAG archive | `inference_build` and `inference_use` in its metadata | building (enrichment, discovery) and using it are two profiles |
| model-only Chat | nothing | it takes the settings on the page |

Documents, pictures, the council and the long rewrite take the settings of the conversation that asks. The technical session (summaries, quick jobs) is always
`none`, outside this.

## Thinking levels

The levels are the seven of `llmswitch/reasoning.py` (`none` to `max`). A provider may declare the ones its model offers (`reasoning_levels`); the pages show only
those. A level the route does not offer goes to the nearest one it offers, and when two are as near, to the higher (`reasoning.nearest`); the level kept is
never changed, only the one sent. The screens show the level kept, the one used and the ones offered.

## The API

`GET /api/inference/profiles`, and `GET`|`POST /api/inference/component/<kind>/<id>` with kind `session`, `plan`, `skill`, `rag_build` or `rag_use`
(`serve/inference_api.py`). The answer has the settings in force, the differences, and for each of the main settings where its value comes from (`profile`,
`override` or `cleared`); a change is `{"set": {...}, "clear": [...], "reset": [...], "profile": "<id>"}` or the whole panel as `{"settings": {...}}`. The web
panel and the Android screen draw from it; a difference is drawn in red with a label and a way back.

## Commands a conversation runs

A command (a skill, a production, a workflow) gets the whole profile of its conversation in `TADAMOO_INFERENCE` when it starts, and reads it again before each
model call (`GET /api/agent/sessions/<id>/inference-now`, with the conversation's id and token): `tadamoo/inference_env.py`.

## Changing a conversation's settings

The panel is bound to the open conversation. A change is saved a moment later with `POST /api/agent/sessions/<id>/inference` (`{settings: {...}}`, the whole
panel; the server keeps what differs from the profile); the running process hears only what changed, from its next model call (thinking level, steps, bias,
temperature, reply limit, sampling, and where the context is folded); the context patterns apply from the next start. `/effort` and the header's Thinking list
change the same setting. A wrong value is refused with the reason and nothing changes.

## The summary call

The compaction's summary call is asked with thinking off (`client_for("compaction", ..., level="none")`): a route that thinks by default used the whole reply
limit on thinking and the summary was cut off twice. The reason a summary was not written (`summary_error`, `summary_cuts`) is kept in the conversation's audit.

## Mobile

The web panel is one column from 360 px, every control is 44 px or taller and nothing needs hover. The Android app has its own screen for the open conversation
(profile, the main settings, differences in red); it uses no compaction settings.

## The thinking level of each function

The small jobs the program does for a conversation (summaries, memory, routing, checks, writing a skill or a mod) each have a level, a setting `fx_<name>` of the profile like the others
(`tadamoo/function_levels.py`): the program's own value (`none` for all, `max` for writing skills and mods), the profile's, then the component's own difference. A function with no value is
left to the provider. The settings panel has a Functions section and the Android screen a list; `/settings` in the terminal prints them. A conversation's process is given the levels in force
(`--function-levels`, and `function_levels` in a `settings` command when a profile or the conversation changes); a job of the server with no conversation behind it reads Machine Default.
The API gives them as `functions` (`name`, `key`, `label`, `default`, `value`, `from`, `profile_value`) in `GET /api/inference/component/<kind>/<id>` and in the profiles, takes
`{"functions": {name: level or null}}`, and lists the catalogue as `catalog` in `GET /api/inference/profiles`.
