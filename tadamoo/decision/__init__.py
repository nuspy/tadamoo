"""The decision engines: small models that answer a typed question (a choice among a few options) in one forward pass.

`runtime.py` keeps them loaded in worker processes (`worker.py`) and unloads them when idle; `tadamoo/llm/judge.py` asks them through the server.
"""
