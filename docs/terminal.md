# The command line

The PowerShell module of the API-CLI project (github.com/nuspy/API-CLI, the tag named in `compile_and_package.ps1`) is downloaded when the setup is built and goes into the program folder
as `tools/terminal/PSLLMKit`; it puts the harness in the terminal. The setup offers it and, if asked, writes a block in the
user's PowerShell profiles (`WindowsPowerShell` and `PowerShell`) that loads it and calls `Enable-TaDaMooPrefix`; deleting the block takes it away.

- A line that starts with the prefix (default `§`, a setting) is not run by the shell: it goes to the harness. One prefix opens a new conversation in the current folder and
  deletes the one this window had; two go on with that conversation and send along the terminal's text since the last line that began with the prefix (taken from a transcript).
- The agent's answer is printed under the line in a colour (default `#2E7BFF`) with a bar on its left; the lines of its tools are grey. A permission question is asked in the terminal.
- `tadamoo` opens a conversation with an agent in the current folder, `tadamoo "task"` does one task.
- To change something in the person's own shell (the folder, a variable, a virtual environment, an ssh connection) the agent calls `terminal_run`, which writes ONE command line on the
  prompt and waits for Enter; the harness never runs it.

Settings > General > Command line holds the prefix, the colour, the server, its key and the level; they are kept in `terminal.json` in the user's data folder, which the module reads.
A message that comes from the terminal carries a `terminal` field (shell, version, system, working folder, virtual environment); the conversation process (`tadamoo/terminal.py`)
tells the agent once, and again when it changes, and offers `terminal_run` from then on. The command arrives as a `terminal_command` event of the conversation.

The setup also writes two profiles, "TaDaMoo CLI (PowerShell 7)" and "TaDaMoo CLI (Windows PowerShell)", as a Windows Terminal fragment (`%ProgramData%\Microsoft\Windows Terminal\Fragments\TaDaMoo	adamoo.json`; a
copy of the module in a folder of the person's own goes in `%LOCALAPPDATA%\Microsoft\Windows Terminal\Fragments\TaDaMoo`), so they appear in the terminal's menu and in the right click on its icon; they start the shell with
the module loaded and carry the icon `tools/terminal/tadamoo-cli.ico` (made from `icon.gif` of API-CLI; the sources are in `tools/windows/terminal`). The PowerShell 7 profile (the Windows PowerShell one when 7 is not installed) also becomes the **default profile** of
Windows Terminal, so its icon opens the TaDaMoo command line: the setup changes only the value of `defaultProfile` in `settings.json` (store, preview and unpackaged installs) and keeps the file as `settings.json.before-tadamoo.bak`.

## Commands that start with a slash

A line that starts with a slash is a command of the Chat (`/help`, `/effort`, `/mode`, `/plan`, `/status`, `/context`, `/compact`, `/tools`, `/memory`, `/tasks`, `/rag`, `/init`,
`/review`, `/council`, `/resume`, `/copy`, `/export`, the skills found on the PC...), in `tadamoo` and after the prefix (`§ /effort high`, `§§ /status`). Typing `/` shows them with
what each does (in Italian or English: `lang` in `terminal.json`), Up and Down scroll, letters narrow the list, Tab completes, Enter runs a command with no argument and completes one
that takes it. After the prefix, Tab opens the same menu. Nothing opens the browser: each command does in the terminal what it does in the Chat, and prints the answer.

The list is `GET /api/agent/commands?lang=it` (`tadamoo/slash_catalog.py`); a line is carried out by `POST /api/agent/sessions/<id>/cli-command` with `{line, lang}` (`serve/cli_commands.py`):
the answer has `lines` to print, `send` (a message for the model, for the commands that are requests and for the text after `/plan`) and `action` for what only the terminal can do
(`new_session`, `copy`, `export`, `switch`). A first word that is no command is not swallowed: after the prefix the line goes to the agent as a question.

The thinking level: `tadamoo -Effort high "task"` or `effort` in `terminal.json` start a conversation with that level; `/effort low` changes it, in `tadamoo` and after the prefix. The small
jobs of a conversation (summaries, memory, routing...) have their own level, set in the profile (`docs/inference-settings.md`) and shown by `/settings`.

The module is the one of nuspy/API-CLI; `tests/terminal_slash_check.ps1` checks the menu with fake keys and the commands against a server, in Windows PowerShell 5.1 and in PowerShell 7
(`tests/test_terminal_slash.py`, with `TADAMOO_TERMINAL_MODULE` naming the folder of the module when it is not the one of the setup).
