# The diary

One page a day, written by TaDaMoo in the first person when the day is over: what was done with the person, what was decided, what went wrong, what was left open and what changed in TaDaMoo itself.

- **Pages** (`tadamoo/diary.py`): `personal-memory/diary.bin`, AES-256-GCM under a key derived from the vault's device key. A page has an opening (two to four sentences) and lines; each line has a section (`facts`,
  `decisions`, `mistakes`, `open`, `self`) and the conversation it comes from.
- **Writing** (`serve/diary_worker.py`): ten minutes after midnight, or at the next start, one call for each conversation of the day and one for the opening, in the technical session or in the free moments of the
  model (`side_uses` `diary`). A long conversation is read in parts. The model is given what was said and, of the tools, only their names and whether they failed. A page that is interrupted goes on from the
  conversation it had reached; a failed call is tried again after ten minutes. The first time, the last seven days are written. The opening's call also says which items left open before are done.
- **What stays out**: private conversations, unattended runs that are not in the index of earlier conversations, what a branch copied from its first conversation, and lines that look like a secret or an order.
- **Taking away**: a conversation that is deleted, forgotten or made private takes its lines with it, and the opening is written again from what is left. The page also deletes one line, or everything.
- **Reading**: a conversation starts with the last three pages' openings and what is still open; the tool `read_diary` reads any day or searches all of them. When the model is not on this PC, the diary goes out only if the
  memories may (`cloud_ok`).
- **Page and switches**: Settings > Memories > Diary (`write`, `use`); `GET /api/diary`, `POST /api/diary/settings|delete|clear`, only from this PC.
