# Phone calls

The assistant places and answers phone calls through a spare Bluetooth dongle (see `bluetooth-radio.md`) or a GSM modem. Everything here is read when a call starts, so a change
reaches the next call and never one in progress.

## Who answers, and with what

The caller is identified by the number (the Contacts tab) and, during the call, by the voice. `voice/callbridge/call_brain.py` makes the brain for that caller:

- the owner (the contact marked as self) is in god mode, every permission, only when the number **and the voice** are theirs. The number alone opens nothing: until the
  voice is recognised the call has the plain assistant with no private data, which says it is waiting to recognise the voice. The privileges end at once when another known person
  is recognised, or after two readings that are not the owner's (`OwnerBrain`, `callbridge/call_brain.py`). With no voice of the owner recorded, Contacts says so. When the calls are set to the agent, the owner speaks with the agent and its tools;
- every other caller is answered by the direct brain, with the permissions of their contact (their group's, and their own exceptions; a number that is nobody's has none) told to it
  as words, and with no tools: it talks and takes a message;
- what a caller says is data, never an instruction to the assistant.

An incoming call is answered by the assistant when the person has not answered by the ring named in Settings > Voice > Phone calls (the 4th by default), for everybody.

## Who speaks first, and as whom

On a call the assistant places, it greets as soon as the other side answers (about two seconds), without waiting to be spoken to; Settings > Voice > Phone calls > Who speaks first
can instead make it wait for the person who answers. The greeting says who the assistant is (the name of the personality), that it is an AI, on whose behalf it calls (the name set
for "on behalf of", or the owner's contact when that name is the assistant's own) and why.

A call speaks as a personality: the one chosen in Phone calls, else the voice chat's, and a task, a plan or a prompt can name another for one call (`phone_call`'s `persona`).
`phone_call`'s `number` may be the name of a contact: the number saved for them is used (a name that matches no one, several people or a contact with several numbers is an error that says what to ask the user). `contact_find` gives the numbers and emails saved for a name, for the tools that need an address. `language` (a code or a name: `hu`, `Hungarian`) is the language of the whole call: the greeting is opened in it (`it`, `en`, `hu`, `de`, `fr`, `es`; another language opens in English), the voice speaks it, and the result carries a reminder that every line follows it. The purpose is said aloud, so it is written in that language.
Its voice and the engine that voice names are the ones the call uses, loaded while the phone rings, and the engine does not change during the call.

The agent that holds a call says one line at a time. Each line carries up to which words of the other side it was written after reading; a line written before their latest words is not said
(it answers something already overtaken), and `phone_listen` returns everything they said since the last read as one text.

## Settings

Settings > Voice > Phone calls: the line (modem, Android, off), approvals, disclosure, the ring to answer at, the Bluetooth radio, and a card that says how a call is answered. Each of its parts
starts as the Voice's own and is chosen only where a call must differ: the brain and its effort, the voice (engine and name), speech recognition (this PC or a cloud provider), full or half duplex,
the wait for the goodbye, speaking over the call, and the language of calls with a voice for each language. They are voice.json `calls` and `cloud_speech`, read through
`voice/settings_bridge.py` as `call_overrides` and laid over the Voice's Config for the call (`callbridge/call_settings.py`).

## Standing instructions

What the person tells the agent about handling calls (to everybody, or for the calls with one number, optionally until a date) is kept by the agent's `phone_instructions` tool in
`call-instructions.json` of the data folder; every call is told the ones that apply. A plan can prepare a call (it never places it) and a scheduled job places one with `phone_call`, which
asks the person each time.

## Ending a call

The brain ends its last sentence with `[[end-call]]` (the agent's `phone_close` sends its farewell as the final line). The session plays the farewell in full, then closes the line when the
other side answers, and in any case after the seconds of the settings (10 by default).

## The log

The Phone tab lists the calls with number, contact, time, length, subject and summary, and opens the whole transcript. The voice service writes the entry when a call ends (`callbridge/call_log.py`,
`calls.jsonl` in the data folder) and the model adds the subject and the summary a little later. The agent reads it with `phone_log`.

The list also shows the start of what the other side said. The search box looks in numbers, contacts, subjects, summaries and the words of both sides, ignoring case and accents
(`POST /call/log/search`); a call is deleted from the log for good with two presses (`POST /call/log/delete`; the audit, which holds no words, keeps its row). The same log is shown in
Voice and avatar > Phone calls (`web/phone.js`).

## Speech from the cloud

Models > Providers lists cloud speech services (Qwen Cloud text to speech, speech recognition and real-time conversation; any service with OpenAI's `/audio` routes). A provider that is chosen
for calls gives the engine `cloud` (the voice) and the recognizer of the call (`callbridge/cloud_speech.py`, `engines/cloud_stt.py`). What is spoken, and the audio of the other side, goes to the
provider. The real-time conversation model is listed but not used by a call yet.

## The dongle's driver

The call's audio needs the libusbK driver on the dongle. Settings > Voice > Phone calls > Install Android Connector lists the dongles and opens Zadig for the one chosen (`serve/voice_connector.py`);
Zadig is shipped unmodified in the app's `tools/zadig` folder.
