# The harness without the inference engine (Windows)

A setup of the same program as the full one, without Basalt-Plus: the desktop app, the server (the harness, its web page and tools), Python and the add-ons, and no `bin\` folder (no `basalt.exe`, no CUDA libraries). It is for a PC with no NVIDIA Blackwell card, or one that answers through the providers.

- **What starts:** the app finds that `bin\basalt.exe` is not there and starts the Python server alone, in standby (`python -m serve.server --standby`). The server says it has no engine (`engine_installed: false`), the Loader says so in plain words, and the chat, Agentic coding, the terminal and the plans go to the provider chosen as the Primary model (Models > Providers).
- **Models:** the providers are cloud ones or LM Studio, vLLM and llama.cpp on this PC. They can unload by themselves when idle (the same settings).
- **Install:** run the setup, then `TaDaMoo.exe`. The setup builds the Python environment and checks that the server starts, as the full one does.
- **Build:** `compile_and_package.ps1 -NoEngine` after a full run: same version, its own project (`dist\TaDaMoo-Harness.ifp`) and stage folder, no CUDA toolkit needed.
- **A window on a server elsewhere:** the app still takes one, from its list of servers (see [desktop-servers.md](desktop-servers.md)); the window alone, with no server on this PC, is `--gui-only` ([windows-gui-only.md](windows-gui-only.md)).
