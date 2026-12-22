# Controlling the desktop by voice

In the brain mode **Automatic** (Voice tab, or "passa all'automatico", "switch to automatic", "decidi tu"), the voice acts on the person's desktop: open a
program, close a window, bring one to the front, type text, press keys. The code is `voice/callbridge/brains.py` (`ModeBrain`), `voice/callbridge/desktop_tools.py`
and, on the server, `tadamoo/decision/desktop.py`.

Start it with Ctrl+Shift+F3 (voice only) or Ctrl+Shift+F6 (with the avatar), or choose Automatic in the Voice tab and start with the wake phrase, which follows that choice. Ctrl+Shift+F1, F2, F4 and F5 always start the direct brain or the agent.

## What happens to a request

1. `ModeBrain` asks the server (`POST /api/decision/desktop`) where the words go. The server answers with the engine chosen for the function `voice_desktop`
   (Models > Decisional) and the permission level of the voice channel, which the voice never names: `{route, ask, may_act}`.
2. **route** `direct`: the direct brain answers, and it has the desktop tools for this turn (a short answer, or one or two actions, said back in one sentence).
   **route** `agent`: the harness takes it, with its own permissions.
3. **ask**: when the command has a word of the fixed list (delete, format, send, pay, destroy...) or the engine thinks it dangerous, nothing is done: the voice asks
   "do you really want me to do that? say yes or no". The next words from the microphone answer: yes does the command that was asked, no drops it, anything else is
   a new request. A request that does not come from the microphone is never done when it asks (a screen, a phone and the web cannot confirm).

**Quiet.** A desktop turn tells the brain, in its note and at the end of the person's turn, to say nothing after an action that worked, and to speak only to ask which window or what it did not understand; the agent route gets the same short note. The personality is not changed.

## The levels

| Level of the voice channel | What the voice may do on the desktop |
|---|---|
| `plan`, `read_only` | list the windows; nothing else, so nothing is asked |
| `default` | everything below; the fixed list and the engine's judgement ask first |
| `auto` | everything below; only the fixed list asks, the engine is not asked about danger |

## The tools (`desktop_tools.py`)

`list_windows`, `open_program`, `close_window`, `focus_window`, `type_text`, `press_keys` and `hand_to_agent` (the direct brain cannot read what a window shows: it hands the whole request to the agent, and says nothing itself). They run in the voice service, in the person's own session, through the
computer session of TaDaMoo (`tadamoo/computer/`): the screen the person chose, the stop when the pointer is pushed into a corner, the audit lines. A window is named
by its number or by words of its title or program; several matches are said back, never guessed. Closing a window is the window's own close, so a program may still ask
to save. The tools return data, a failure is one line, and a tool never raises into the conversation.

`Backend.close` and `Backend.launch` are the two primitives this added to the computer backends (Windows: `WM_CLOSE` and `os.startfile`; X11: `xdotool windowquit`
and the program or `xdg-open`). The agent-desktop backend has neither.

## Tests

`voice/tests/test_desktop_control.py` (the tools against a stand-in computer, the automatic mode: both routes, the question, yes, no, a source that is not the
microphone, a server that does not answer), `tests/test_decision_engines.py` (the judge and its route), `tests/test_computer.py` (close and launch of the session).
