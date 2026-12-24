"""OpenAI, Anthropic and Responses endpoints over an engine that maps token ids to tokens.

    basalt serve --model FILE.basalt [--alias NAME] [--host H] [--port P] [--gpu 0,1] [--api-key KEY] ...
    basalt serve FILE.basalt [--vision dynamic] ... --gpu-plan  (one JSON plan, no API listener)
    python -m serve.server --model FILE.basalt --engine-bin bin/basalt ...
    python -m serve.server --config config.json
    python -m serve.server --mock-engine --port 7232

The engine boundary is `Engine.generate(prompt_ids, max_new, sampling, cancel)` -> token ids. ProcessEngine keeps
one `basalt --serve` process resident; MockEngine is a scripted stand-in for tests. Prompts that do not fit the
context are rejected with a 400, never truncated.
"""
from __future__ import annotations

import json
import os
import secrets
import signal
import struct
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # also runnable as a script
from serve import ROOT, lengthprobe, loader, loader_api, model_list, service, settings, supervisor, voice_loader  # noqa: E402
from serve.config import (RELAUNCH_EXIT_CODE, build_parser, check_engine_flags, engine_build_of, engine_flags_of,  # noqa: E402
                          engine_line, grammar_words, load_config_file, model_line, model_settings, more_samplers_on,
                          sampling_defaults_from_config, sampling_items, sampling_line, shared_line, side_slot_for,
                          single_settings,
                          slots_text, start_items, with_spec)
from serve.control import write_control_token  # noqa: E402
from serve.engine import process as engine_process  # noqa: E402
from serve.engine import lifeline  # noqa: E402
from serve.start_checks import check_model_cache, check_settings, check_start, model_file_problems, pack_model  # noqa: E402
from serve.engine.errors import EngineStartError  # noqa: E402
from serve.engine.flags import flag_index, flag_int, flag_value  # noqa: E402
from serve.engine.mock import MockEngine, NoEngine  # noqa: E402
from serve.engine.process import ProcessEngine  # noqa: E402
from serve.engine.vision import (EngineVision, Vision, check_gpu, child_env, engine_args, flag_refused,  # noqa: E402
                                 gpu_card_name, model_plan, VIDEO_MAX_TOKENS, gpu_text, gpus_in_play, vision_card,
                                 vision_env, vision_item, vision_line)
from serve.handler import Server, listen_socket, serve, start_harness, stop_sessions  # noqa: E402
from serve.origin_guard import ANY_ORIGIN  # noqa: E402
from serve import server_key, userdata  # noqa: E402
from serve.adapted import adapted_services  # noqa: E402
from serve.dialects import dialect_for  # noqa: E402
from serve.engine import modelfile  # noqa: E402
from serve.security import LOOPBACK_NAMES, api_key_from_file, api_key_of, exposed_without_key, lan_addresses  # noqa: E402
from serve.router import Router  # noqa: E402
from serve.service import Service  # noqa: E402
from serve.service_sleep import meminfo_mib  # noqa: E402
from serve.startup import Registry, Shared  # noqa: E402
from serve.util.lazy import Lazy  # noqa: E402
from serve.util.parallel import parallel_map  # noqa: E402
from serve.engine.progress import load_progress  # noqa: E402
from serve.util.logbuf import ColorStream, LogBuffer, TeeStream, tail_file  # noqa: E402
from serve.util.loglevel import ERR, WARN, LevelReader  # noqa: E402
from serve.util.reqlog import RequestLog  # noqa: E402
from serve.util.console import LEGEND, tagged  # noqa: E402
from serve.util.text import ByteTokenizer  # noqa: E402


STARTING = {"model": None}          # the model this start was asked to load, until the server is ready


def fail(msg: str) -> None:
    """Print a startup error and exit with status 2; the model it was asked to load is remembered as failed."""
    print(f"[server] error: {msg}", file=sys.stderr)
    if STARTING["model"]:
        from serve import local_power
        local_power.remember_failed_start(STARTING["model"], msg)
    raise SystemExit(2)


def warn_tight_ram(arena_mib) -> None:
    """Warn at start when less than ~6 GB of RAM is left beside the expert arena (INFO arena_mib)."""
    if not isinstance(arena_mib, int) or arena_mib <= 0:
        return
    try:
        import psutil
        total = psutil.virtual_memory().total
    except Exception:  # noqa: BLE001 - psutil is optional here
        return
    left = total / 2**30 - arena_mib / 1024
    if left < 6:
        print(tagged("warning", f"low RAM: {left:.1f} of {total / 2**30:.0f} GB left after experts"), flush=True)


def grammar_entry(on: bool, cli: list[str], used: list[str]) -> tuple[bool, str] | None:
    """(on, origin) for the startup line when the command line or the config file set grammar; None for the default."""
    names = ("--grammar", "--no-grammar")
    origin = "cli" if any(w in names for w in cli) else "config" if any(w in names for w in used) else ""
    return (on, origin) if origin else None


def open_when_ready(svc, url, now=False, opener=None):
    """Open the page once, after the first weights load; at once when no load is under way (mock, lazy)."""
    if opener is None:
        import webbrowser
        opener = webbrowser.open
    if now:
        opener(url)
        return
    done, previous = [], svc.on_loaded

    def loaded():
        if previous is not None:
            previous()
        if not done:
            done.append(1)
            opener(url)
    svc.on_loaded = loaded


def drop_sidecar_vision(cfg: dict) -> None:
    """Only a sidecar encoder holds VRAM before the first request; `dynamic` encodes inside the engine, which the
    request loads first anyway."""
    if not cfg.get("vision") or cfg["vision"].get("mode") == "dynamic":
        return
    print(tagged("warning", "lazy loading drops a sidecar image encoder, vision off; --vision dynamic stays on"), flush=True)
    del cfg["vision"]


def engine_echo(engine):
    """The tail callback that repeats the engine log's warnings and errors (and the indented lines of an error's
    report) in the server window once the engine is ready; what it wrote while loading is the load bars' business."""
    level = LevelReader()
    in_err_block = False

    def echo_engine_line(text: str, end_pos: int) -> None:
        nonlocal in_err_block
        lvl = level.read(text)
        if lvl == ERR:
            in_err_block = True
            echo = True
        elif in_err_block and text.startswith(("  ", "\t")) and text.strip():
            echo = True
        else:
            in_err_block = False
            echo = lvl == WARN
        if echo and getattr(engine, "known_ctx", 0) > 0 and not engine.loading and end_pos > getattr(engine, "log_ready_pos", 0):
            out = getattr(sys.stdout, "_stream", sys.stdout)
            out.write(text.rstrip() + "\n")
            out.flush()

    return echo_engine_line


def model_file_problem(a) -> str | None:
    """One plain line when the model's file is missing, a directory or unreadable (the path the engine is given: a relative
    one is already resolved against the config file), in the words of where it was named."""
    if not a.model or not a.engine_bin or (a.mock_engine and a.config):
        return None
    who = f"model '{a.alias}'" if a.alias else "model"
    where = f' (the "model" key in {Path(a.config).name})' if a.config else " (--model)"
    if os.path.isdir(a.model):
        why = f"{a.model} is a directory, not a model file"
    elif not os.path.exists(a.model):
        why = f"file not found: {a.model}"
    else:
        try:
            with open(a.model, "rb"):
                return None
        except OSError as e:
            why = f"can't read {a.model}: {e.strerror or e}"
    return f"{who}: {why}{where}"


def settings_info(a, words: list[str]) -> dict:
    """What the settings page shows (supervisor.settings_info over this process's command line)."""
    return supervisor.settings_info(a, words, sys.argv[1:])


SWAP_START_TRIES = 2      # a swap's load: a second try for VRAM still being released, not a third for clients to wait on


class ModelError(Exception):
    """One model's checks failed: the server goes on without it, and says why."""


def url_host(host: str) -> str:
    """Format a bind host for an http:// URL: map wildcard addresses to loopback and bracket IPv6 literals."""
    here = "127.0.0.1" if host in ("0.0.0.0", "", "::") else host
    if ":" in here and not (here.startswith("[") and here.endswith("]")):
        return f"[{here}]"
    return here


def claim_listener(a, ap):
    """--listen-fd: the listening socket already open on it, whose address replaces --host and --port; without it the
    port is probed. OSError for a port in use."""
    if a.listen_fd is None:
        check_listener(a.host, a.port, "--port")
        return None
    try:
        sock = listen_socket(a.listen_fd)
    except ValueError as e:
        fail(str(e))
    host, port = sock.getsockname()[:2]
    ignored = [f"--{k} {v}" for k, v, got in (("host", a.host, host), ("port", a.port, port))
               if v != ap.get_default(k) and v != got]
    if ignored:
        print(tagged("warning", f"{' and '.join(ignored)} not used: --listen-fd {a.listen_fd} is on {url_host(host)}:{port}"),
              flush=True)
    a.host, a.port = host, port
    return sock


def check_listener(host: str, port: int, flag: str) -> None:
    """Probe the same socket the server uses, including its address family and bind options."""
    if not 0 <= port <= 65535:
        raise ValueError(f"{flag} {port} must be between 0 and 65535")
    Server((host, port), BaseHTTPRequestHandler).server_close()


def check_web_listener(a) -> str:
    """The page's own listener, when --web-port names one, and its bind address; the page is otherwise served by the server's port."""
    web_port = getattr(a, "web_port", None)
    web_host = getattr(a, "web_host", None)
    if web_host is not None and web_port is None:
        raise ValueError("--web-host needs --web-port N")
    if web_port == a.port:
        raise ValueError("--web-port must differ from --port")
    web_host = web_host or "127.0.0.1"                  # the page stays on this PC unless --web-host says otherwise
    if web_port is not None:
        try:                                             # fail fast if the web port is taken
            check_listener(web_host, web_port, "--web-port")
        except OSError:
            raise ValueError(f"port {web_port} is in use (--web-port N)") from None
    return web_host


def pool_plans(engine_bin, model, gpu, words) -> list[dict]:
    """Resolve each replica as a single-GPU engine, including CUDA visibility and model flag validation."""
    requested = gpu_text(gpu)
    if requested == "all":
        first = model_plan(engine_bin, model, "0", words)
        count = first.get("visible_count", 0)
        if count < 2:
            raise ValueError("gpu-mode pool: gpu all needs two or more visible GPUs")
        plans = [first] + [model_plan(engine_bin, model, str(i), words) for i in range(1, count)]
    else:
        plans = [model_plan(engine_bin, model, card.strip(), words) for card in requested.split(",")]
    cards = [plan["cards"][0] for plan in plans]
    identities = [card["smi"] if card["smi"] >= 0 else card["token"] for card in cards]
    if len(set(identities)) != len(cards):
        raise ValueError("gpu-mode pool: GPU selections must refer to distinct physical GPUs")
    return plans


def replica_configs(cfg: dict) -> list[dict]:
    """Give each replica its own CUDA view, engine log and disk conversation cache."""
    if "pool_plans" not in cfg:
        return [cfg]
    share = f"pool-{os.getpid()}-{secrets.token_hex(6)}"
    replicas = []
    cards = cfg.get("max_running_cards")                # per-card slot counts, checked in check_model
    for i, plan in enumerate(cfg["pool_plans"]):
        card = plan["cards"][0]
        suffix = f"gpu-{card['smi'] if card['smi'] >= 0 else card['visible']}"
        log = Path(cfg["log"])
        args = cfg["args"] + ["--gpu", "0"]
        if cards:
            # this card's own slot count in place of the shared (largest) one
            args = list(args)
            if "--max-running" in args:
                args[args.index("--max-running") + 1] = str(cards[i])
            else:
                args += ["--max-running", str(cards[i])]
        where = flag_value(args, "--conversation-cache-dir")
        if where:
            args += ["--conversation-cache-dir", str(Path(where) / suffix)]
        replicas.append({**cfg, "gpu": plan["devices"], "gpu_smi": [card["smi"]], "args": args,
                         "ram_table_share": share,
                         "log": str(log.with_stem(f"{log.stem}-{suffix}")),
                         "start_lines": plan.get("notes") or [],
                         "items": [*cfg["items"], f"pool replica {suffix}"]})
    return replicas


def plan_of(a, file_engine: list[str], cli_engine: list[str]):
    """The engine's gpu plan for a model (see model_plan), or the ValueError it gave; None for a model with no engine to
    ask. It runs the engine, so the models' plans are asked for at once."""
    if not pack_model(a) or a.mock_engine:
        return None
    try:
        if gpu_text(a.gpu_mode) == "pool":
            return pool_plans(a.engine_bin, a.model, a.gpu, file_engine + cli_engine)
        return model_plan(a.engine_bin, a.model, a.gpu, file_engine + cli_engine, a.gpu_mode, a.gpu_share)
    except ValueError as e:
        return e


def print_gpu_plan(settings) -> int:
    """Print the native engine's plan for an explicit one-model serving command before opening the API listener."""
    a, _, file_engine, cli_engine = settings[0]
    if a.config or a.mock_engine or not a.model or gpu_text(a.gpu_mode) == "pool":
        fail("--gpu-plan needs one explicit --model, without --config, --mock-engine or --gpu-mode pool")
    if a.max_running_cards:
        fail("--gpu-plan takes one --max-running count for this model")
    problems = model_file_problems(settings)
    if problems:
        fail(problems[0])
    words = [word for word in cli_engine if word != "--gpu-plan"]
    try:
        check_settings(a, file_engine, words)
    except ValueError as e:
        fail(str(e))
    words = ["--serve", *words]
    if a.vision != "off":
        words.append("--vision" if a.vision == "dynamic" else "--vision-external")
    try:
        answer = model_plan(a.engine_bin, a.model, a.gpu, words, a.gpu_mode, a.gpu_share)
    except ValueError as e:
        fail(str(e))
    print(json.dumps(answer))
    return 0


def check_model(a, file_engine: list[str], cli_engine: list[str], used_argv: list[str], known, plan) -> dict:
    """What one configured model's file and flags imply, by the engine's own rules and without loading anything: its
    `plan` (plan_of) is the engine's answer. ModelError for what keeps the model from starting."""
    cfg = {}                                            # what the model file implies
    lines = cfg["start_lines"] = []                     # printed with the model's other lines once all are checked
    pack = pack_model(a)
    if pack:
        from serve.engine import modelfile
        try:
            check_engine_flags(file_engine, known, f"--config {a.config}")
            check_engine_flags(cli_engine, known, "command line")
        except ValueError as e:
            raise ModelError(str(e)) from None
        mode = a.vision
        spec = modelfile.ModelSpec(a.model, alias=a.alias, gpu=a.gpu,
                                   vision=False if a.mock_engine or mode == "off" else mode,
                                   engine_words=tuple(file_engine + cli_engine),
                                   vision_exe=a.vision_exe)
        try:
            cfg.update(modelfile.model_config(spec, a.engine_bin))
        except (OSError, ValueError, KeyError) as e:
            raise ModelError(f"{a.model}: {e}") from None
        if not a.mock_engine:
            # the engine's own choice and its own flag rules, printed once here; the engine then sees only these cards,
            # main first
            if isinstance(plan, ValueError):
                from serve.config import engine_groups
                groups = engine_groups(file_engine + cli_engine)
                kv = next((v for k, *v in reversed(groups) if k == "--kv"), [])
                hint = f" (requested --kv {kv[0]})" if kv else ""
                raise ModelError(f"{a.model}: {plan}{hint}")
            if isinstance(plan, list):
                cfg["pool_plans"], plan = plan, plan[0]
            # a per-card slot list ("max-running": "16,8") is a pool setting: one count per replica, in gpu order
            cards = getattr(a, "max_running_cards", None)
            if isinstance(cards, list) and cards:
                if "pool_plans" not in cfg:
                    raise ModelError(f"{a.model}: max-running {','.join(map(str, cards))}: one count per card needs "
                                     "gpu-mode pool; other modes take one number")
                if len(cards) != len(cfg["pool_plans"]):
                    raise ModelError(f"{a.model}: max-running names {len(cards)} counts for "
                                     f"{len(cfg['pool_plans'])} pool cards: give one per card, in the order of gpu")
                cfg["max_running_cards"] = list(cards)
            card = vision_card(mode)
            if card is not None:                       # a numbered sidecar card: the engine's sm_120 rule is the
                if gpu_card_name(card) is None:        # engine's; the sidecar is its own build and says whether
                    raise ModelError(f"vision: GPU {card} is not found by nvidia-smi")   # the sidecar checks the card itself
            for note in plan.get("notes") or []:
                lines.append(f"[server] {note}")
            if plan.get("warning"):
                lines.append(f"[server] warning: {plan['warning']}")
            cfg["gpu"] = plan["devices"]
            cfg["spec"] = plan.get("spec")
            cfg["kv"] = plan.get("kv")                          # the model's --kv formats, if it takes the flag
            cfg["gpu_smi"] = [c.get("smi", -1) for c in plan.get("cards") or []]
            if "pool_plans" not in cfg:
                cfg["args"] += ["--gpu", ",".join(str(i) for i in range(len(plan.get("cards") or [])))]
                for flag, value in (("--gpu-mode", gpu_text(a.gpu_mode)), ("--gpu-share", gpu_text(a.gpu_share))):
                    if value:
                        cfg["args"] += [flag, value]
    for flag in a.skipped:
        lines.append(tagged("engine", f"{flag[2:]} from the top level: this model has no such flag, skipped"))
    cfg["items"] = start_items(file_engine, cli_engine,
                               grammar_entry(a.grammar, sys.argv[1:], used_argv), a.debug) if pack and not a.mock_engine else []
    cfg["items"] = with_spec(cfg["items"], cfg.get("spec"))
    if a.alias and not pack:
        cfg["model_name"] = a.alias
    if not cfg.get("model_name") and a.model:
        cfg["model_name"] = Path(a.model).name
    return cfg


TOKENIZER_NEEDED = ("vocab.json", "merges.txt", "token_type.json")


def merge_lines(raw: bytes) -> list[str]:
    """The merges of a model file's merges.txt, one per line; a file written with CRLF reads like one written with LF."""
    return raw.decode("utf-8").replace("\r\n", "\n").split("\n")


def tokenizer_of(files: dict):
    """The tokenizer the files describe: the byte one for none."""
    if "vocab.json" not in files:
        return ByteTokenizer()
    import tokenizer as ST
    vocab = json.loads(files["vocab.json"].decode("utf-8"))
    tokens = [None] * len(vocab)
    for t, i in vocab.items():
        tokens[i] = t
    merges = merge_lines(files["merges.txt"])
    types = json.loads(files["token_type.json"])
    pre = json.loads(files["tokenizer.json"].decode("utf-8")).get("pre", "qwen35") if "tokenizer.json" in files else "qwen35"
    return ST.Tokenizer(tokens, merges, types, pre=pre)


def debug_gap_words(debug: bool, known, margs: list[str]) -> list[str]:
    """The engine words --debug adds to turn the engine's decode-gap warnings on: none when the engine does not know
    the flag or the model's own args already carry one."""
    if not debug or known is None or "--gap-warnings" not in known:
        return []
    return [] if any(w == "--gap-warnings" or w.startswith("--gap-warnings=") for w in margs) else ["--gap-warnings"]


def debug_trace_words(debug: bool, known, margs: list[str]) -> list[str]:
    """The engine words --debug adds to turn the engine's flight recorder on: none when the engine does not know
    the flag or the model's own args already carry one."""
    if not debug or known is None or "--trace-ring" not in known:
        return []
    return [] if any(w == "--trace-ring" or w.startswith("--trace-ring=") for w in margs) else ["--trace-ring"]


def build_model(a, cfg: dict, logs, multi: bool, known) -> Service:
    """The Service of one checked model, unloaded. With several models a numbered vision sidecar waits for its model's
    turn too."""
    from serve.engine import modelfile
    files = cfg.get("tokenizer")
    if files is None:                                   # the mock engine: a directory, or the byte tokenizer without one
        tdir = Path(a.tokenizer)
        files = {n: (tdir / n).read_bytes() for n in modelfile.TOKENIZER_SECTIONS if (tdir / n).exists()}
    if not a.mock_engine:
        missing = [n for n in TOKENIZER_NEEDED if n not in files]
        if missing:                                     # check the pack before deferring tokenizer construction
            raise ModelError(f"tokenizer missing: {', '.join(missing)}" if cfg.get("tokenizer") is not None
                             else f"tokenizer missing: {a.tokenizer}/vocab.json")
        try:
            import tokenizer  # noqa: F401  # the same goes for a package the tokenizer imports
        except ModuleNotFoundError as e:
            if e.name == "tokenizer":                   # Basalt's own file, not a package uv installs
                raise ModelError(f"{ROOT / 'tools' / 'tokenizer.py'} is missing: the Basalt tree is incomplete") from None
            raise ModelError(f"the tokenizer needs the Python package {e.name} "
                             f"({sys.executable} -m pip install -r requirements.txt)") from None
        tok = Lazy(lambda: tokenizer_of(files))
    else:
        tok = tokenizer_of(files)
    has_grammar = False
    more_samplers, gbnf_grammar = a.more_samplers == "on", a.gbnf_grammar == "on"
    if not a.mock_engine:
        vision = None
        env = child_env(cfg)
        sampling_defaults = {**sampling_defaults_from_config(cfg), **a.sampling_launch}
        if a.lazy and not multi:
            drop_sidecar_vision(cfg)
        shown = [x for x in cfg["items"] if x not in cfg.get("shared_items", ())]
        shown += sampling_items(sampling_defaults) + [x for x in [vision_item(cfg.get("vision"), cfg)] if x]
        from serve.config import unfiltered_penalty
        if unfiltered_penalty(sampling_defaults):
            print(tagged("warning", f"{cfg['model_name']} repetition penalty without a tail filter can degrade "
                         "sampled text. Try --top-p 0.95 or --top-k 40."), flush=True)
        print(model_line(cfg["model_name"], cfg.get("name_width", 0), shown), flush=True)
        for line in cfg["start_lines"]:
            print(line, flush=True)
        if cfg.get("vision"):
            mode = cfg["vision"].get("mode")
            if mode == "dynamic":
                vision = EngineVision({**cfg["vision"], "media_cache": a.media_cache})
            else:
                vision = Vision(cfg["vision"], log=open(cfg["log"], "a", encoding="utf-8") if cfg.get("log") else None,
                                env=vision_env(env, mode), start=not multi, owns_log=bool(cfg.get("log")))
            vision.cache_limit = a.vision_cache_mib << 20
        if a.lazy and not multi:
            print(tagged("model", "unloaded, the first request loads it"), flush=True)
        has_grammar = known is not None and "--grammar" in known
        if a.grammar and not has_grammar:
            print(tagged("warning", "grammar is on but this engine has no --grammar; requests go without one"), flush=True)
        gwords = grammar_words(known)
        if not more_samplers and more_samplers_on(sampling_defaults):
            raise ModelError("--more-samplers is off: a default that sets " + ", ".join(more_samplers_on(sampling_defaults))
                             + " needs --more-samplers on")
        if more_samplers and (known is None or "--more-samplers" not in known):
            print(tagged("warning", "--more-samplers is on but this engine has no --more-samplers; a request that sets "
                         "one is refused"), flush=True)
            more_samplers = False
        if more_samplers:
            gwords += ["--more-samplers", "on"]
        if gbnf_grammar and not has_grammar:
            print(tagged("warning", "--gbnf-grammar is on but this engine has no --grammar; a grammar request gets a 400"),
                  flush=True)
        cdir = flag_value(engine_args(cfg), "--conversation-cache-dir")
        cmib = flag_value(engine_args(cfg), "--conversation-cache-disk-mib") or "0"
        if cdir and cmib != "0" and a.debug:
            print(tagged("disk", f"conversations={cdir} disk-mib={cmib}"), flush=True)
        # --debug turns the engine's decode-gap warnings and flight recorder on, unless the model's args carry one
        margs = engine_args(cfg)
        gwarn_words = debug_gap_words(a.debug, known, margs) + debug_trace_words(a.debug, known, margs)
        # always built unloaded: the load itself is the lazy path's, started by the caller instead of by a request
        engine = ProcessEngine(cfg["engine_bin"], margs + gwords + gwarn_words, log=cfg.get("log"), env=env, lazy=True)
        if cfg.get("log"):                              # follow the engine's log file
            print(f"[server] engine log: {cfg['log']}", flush=True)
            echo_engine_line = engine_echo(engine)
            threading.Thread(target=tail_file, args=(logs, cfg["log"], "eng"),
                             kwargs={"on_line": echo_engine_line,
                                     "skip": lambda line: load_progress(line) is not None}, daemon=True).start()
        else:
            ProcessEngine.stderr_sink = lambda line: logs.add("eng", line)
        if isinstance(vision, EngineVision):
            vision.attach(engine)
    else:
        engine, vision, sampling_defaults = MockEngine(tok, a.script or [
            "Thinking about it.</think>\n\nHello from the mock engine."], batch=a.max_running or 0), None, dict(a.sampling_launch)
        has_grammar = True
    # the model's exported template, else the bundled one
    template = files["chat_template.jinja"].decode("utf-8") if "chat_template.jinja" in files else \
        (ROOT / "serve/chat_template.jinja").read_text(encoding="utf-8")
    dialect = dialect_for(cfg.get("arch"), template, cfg.get("chat_protocol"))
    if cfg.get("tokenizer") is not None and "chat_template.jinja" not in files and dialect.uses_template_source:
        print(tagged("model", f"{cfg.get('model_name', 'basalt')}: no chat template in pack; using bundled template"), flush=True)
    svc = Service(engine, tok, Lazy(lambda: dialect.template(template)),
                  model_name=cfg.get("model_name", "basalt"), vision=vision,
                  sampling_defaults=sampling_defaults, fit_max_tokens=a.fit_max_tokens, grammar=a.grammar,
                  grammar_engine=bool(a.mock_engine or has_grammar), dialect=dialect,
                  video_max_tokens=a.video_max_tokens or dialect.video_max_tokens or VIDEO_MAX_TOKENS,
                  more_samplers=more_samplers, gbnf_grammar=gbnf_grammar)
    svc.logs = logs
    svc.idle_unload_s = a.idle_unload or 0
    svc.idle_sleep_s = a.idle_sleep or 0
    svc.min_free_vram_mib = a.min_free_vram_mib or 0
    svc.apply_limits(a)
    svc.force_call_on_reopen = a.force_call_on_reopen
    svc.gpu_indices = gpus_in_play(cfg, engine_args(cfg) if not a.mock_engine else [])   # the cards /metrics reads
    svc.gpu_index = svc.gpu_indices[0]
    svc.kv_formats = cfg.get("kv")
    if multi:
        svc.start_tries = SWAP_START_TRIES
    return svc


def check_models(services: list[Service], pools: dict[Service, list[Service]] | None = None) -> None:
    """Refuse aliases that answer for two entries, and one conversation folder shared by two: each model's chats keep
    their own budget. The model file's name is a request route too (docs/configuration/models.md), not an identity:
    several profiles of one file each have their own alias, so only the alias is checked here. ModelError names the
    last of the models given, the one that clashes with those before it."""
    pools = pools or {}
    seen: dict[str, Service] = {}
    folders: dict[str, str] = {}
    for svc in services:
        if seen.setdefault(svc.model, svc) is not svc:
            raise ModelError(f"--config: {svc.model!r} names two models: give each its own alias")
        for replica in pools.get(svc, [svc]):
            args = getattr(replica.engine, "spawn", (None, []))[1]
            where = flag_value(args, "--conversation-cache-dir")
            if where and (flag_value(args, "--conversation-cache-disk-mib") or "0") != "0" and \
                    folders.setdefault(where, svc.model) != svc.model:
                raise ModelError(f"--config: {svc.model} and {folders[where]} share the conversation folder {where}: give each its own")


RAM_FLOOR_BEAT_MIB = 1024    # kept free above the engines' own RAM reserve while models are parked
RAM_RESERVE_DEFAULT_MIB = 2048


def co_resident_refusal(max_loaded: int, cards: dict[str, frozenset]) -> str | None:
    """Why `max-loaded-models` above 1 cannot work with these models (name -> the cards it uses), or None. Two loaded
    models never share a card: no engine setting caps what an engine takes of a card's VRAM, so a second engine on it
    would take what the first needs. With no two models on separate cards, a second one could never load beside the first."""
    if max_loaded < 2:
        return None
    names = list(cards)
    if any(not cards[x] & cards[y] for i, x in enumerate(names) for y in names[i + 1:]):
        return None
    used = ",".join(str(c) for c in sorted(set().union(*cards.values())))
    return (f"--max-loaded-models {max_loaded}: no two models run on separate cards (GPU {used}), and two loaded models "
            f"never share a card, as no engine setting caps a model's VRAM; give the models separate cards (\"gpu\") "
            f"or leave the setting at 1")


def model_cache_plan(a, services: list[Service]) -> tuple[int, int]:
    """The model cache's budget and RAM floor in MiB, from the options and the models' own `ram-reserve-mib`; (0, 0) when
    off. The floor is the highest reserve of any model and a margin, so the cache ends a parked model before the
    engines' own RAM guard acts. A setting that cannot work stops the start."""
    try:
        check_model_cache(a, len(services))
    except ValueError as e:
        fail(str(e))
    if not a.model_cache_mib:
        return 0, 0
    reserves = [flag_int(getattr(s.engine, "spawn", (None, []))[1], "--ram-reserve-mib") for s in services]
    reserve = max(RAM_RESERVE_DEFAULT_MIB if r is None else r for r in reserves)
    floor, total = reserve + RAM_FLOOR_BEAT_MIB, meminfo_mib("MemTotal")
    if total is not None and a.model_cache_mib > total - floor:
        fail(f"--model-cache-mib {a.model_cache_mib} is more than this machine can park: {total} MiB of RAM, "
             f"{floor} MiB of it kept free (ram-reserve-mib {reserve})")
    print(tagged("parking", f"up to {a.model_cache_mib} MiB of switched-away models, least recently used out first; "
                            f"ends one when RAM available drops under {floor} MiB"), flush=True)
    return a.model_cache_mib, floor


def _use_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def configured_max_context(cli: list[str], file: list[str]) -> int:
    """The configured --max-context: the command line wins, including an explicit 0; 0 when none is given."""
    value = flag_int(cli, "--max-context")
    if value is None:
        value = flag_int(file, "--max-context")
    return 0 if value is None else value


def config_models(ap, argv: list[str]) -> int:
    """How many models the --config file lists; 0 without one, or when it cannot be read (the start says why)."""
    path = ap.parse_known_args(argv)[0].config
    if not path:
        return 0
    try:
        return len(load_config_file(path, ap).models)
    except (OSError, ValueError, SystemExit):
        return 0


def listen_early(a, ap, api_key, logs, words: list[str]):
    """--lazy: nothing loads at the start, so the server listens before its model is checked, and a request waits
    for the model to be registered (a 503 with Retry-After until then). (router, registry, server)."""
    shared = Shared(logs)
    shared.api_key = api_key
    shared.max_payload = max(1, a.max_payload_mib) << 20
    shared.health_loading_503 = a.health_loading == "503"
    shared.session_headers = tuple(h.strip().lower() for h in (a.session_headers or "").split(",") if h.strip())
    shared.allowed_hosts = tuple(dict.fromkeys([*(a.allowed_hosts or ()), *([a.public_name] if a.public_name else [])]))
    shared.allowed_origins = tuple(dict.fromkeys(a.allowed_origins or ()))
    shared.public_name = a.public_name or ""
    shared.control_token = ""
    shared.remote_admin = False
    shared.web = not a.no_web
    shared.engine_port = 0
    registry = Registry([(a.alias or Path(a.model).name, Path(a.model).name, int(flag_value(words, "--max-context") or 0))])
    router = Router([], shared=shared, registry=registry, max_queue=a.max_queue, queue_timeout=a.queue_timeout)
    router.client_control = False                       # one model: loading and unloading belong to the page
    try:
        listen = claim_listener(a, ap)
        httpd = serve(router, host=a.host, port=a.port, sock=listen)
    except OSError:
        fail(f"port {a.port} is in use (--port N)")
    return router, registry, httpd


def main() -> int:
    _use_utf8_streams()
    ap = build_parser()
    if config_models(ap, sys.argv[1:]) > 1:
        try:
            settings_all = model_settings(ap, sys.argv[1:])
        except ValueError as e:
            fail(f"--config: {e}")
        return main_multi(ap, settings_all)
    engine_bin = ap.parse_known_args(sys.argv[1:])[0].engine_bin
    refused = (lambda path, group: flag_refused(engine_bin, path, group)) if engine_bin else None
    try:
        first, _, first_file, _ = single_settings(ap, sys.argv[1:], None)      # what the words alone say, before the engine is asked
        if "--gpu-plan" in first_file:
            fail(f"--config {first.config}: --gpu-plan is a command-line dry run for one explicit model")
        a, used_argv, file_engine, cli_engine = single_settings(ap, sys.argv[1:], refused)
    except ValueError as e:
        fail(f"--config: {e}")
    if "--gpu-plan" in cli_engine:
        return print_gpu_plan([(a, used_argv, file_engine, cli_engine)])
    service.DEBUG, engine_process.REQUEST_LINES = a.debug, a.request_lines
    if any(x == "--api-key" and i + 1 < len(used_argv) and not used_argv[i + 1].strip() or x.strip() == "--api-key="
           for i, x in enumerate(used_argv)):
        # an empty key would silently disable authentication
        print("[server] error: --api-key is empty (give a key, or leave it out)", file=sys.stderr)
        return 2
    if a.api_key_file:
        if a.api_key:
            print("[server] error: give --api-key or --api-key-file, not both", file=sys.stderr)
            return 2
        try:
            a.api_key = api_key_from_file(a.api_key_file)
        except ValueError as e:
            print(f"[server] error: {e}", file=sys.stderr)
            return 2
    try:
        api_key = api_key_of(a.api_key)
    except ValueError as e:
        print(f"[server] error: {e}: give a key, or leave --api-key out", file=sys.stderr)
        return 2
    logs = LogBuffer()                                  # this process's and the engine's output
    sys.stdout, sys.stderr = (TeeStream(ColorStream.wrap(sys.stdout), logs, "srv"),
                              TeeStream(ColorStream.wrap(sys.stderr), logs, "srv"))
    print(tagged("legend", LEGEND), flush=True)          # first line, so the key precedes every value
    cfg = {}                                            # what the model file implies
    listen_first = False
    loaded_memory = None                                # (system before, after) the engine loaded at start
    has_grammar = False                                 # the engine takes the grammar key (set when one starts)
    try:
        check_gpu(a.gpu, a.gpu_mode, a.gpu_share)
    except ValueError:
        fail(f"--gpu {gpu_text(a.gpu)}: expected numbers like 0 or 0,1, or auto")
    standby = bool(a.standby)                           # HTTP and the Loader now, the engine on the Loader's Load
    STARTING["model"] = a.model if a.model and not standby else None
    if not a.mock_engine and not (a.model and a.engine_bin) and not standby:
        fail("the server needs --model and the engine binary: run it as basalt serve --config FILE (or --mock-engine)")
    if (file_engine or cli_engine) and not a.model and not standby:     # a standby server keeps them for the Loader's Load
        fail("engine flags need --model")
    words: list[str] = []                               # the engine words in force (config file, then command line)
    early = None                                        # --lazy: (router, registry, server) listening before the checks
    if a.model:
        if not a.engine_bin:
            fail("--model needs --engine-bin BINARY")
        if (problem := model_file_problem(a)):
            fail(problem)
        if a.lazy and not standby and not a.mock_engine:
            early = listen_early(a, ap, api_key, logs, file_engine + cli_engine)
        try:
            known = engine_flags_of(a.engine_bin, a.model)
            side_slot_for(a, known)
            check_engine_flags(file_engine, known, f"--config {a.config}")
            check_engine_flags(cli_engine, known, "command line")
        except ValueError as e:
            fail(str(e))
        words = file_engine + cli_engine
        mode = a.vision
        vision_arg = False if a.mock_engine or mode == "off" else mode
        if vision_arg == "dynamic" and a.vision_hold == "release" and known is not None and "--vision-release" not in known:
            fail("--vision-hold release: this engine binary does not know --vision-release; build the engine again")
        try:
            projector = loader.projector_path(a.vision_projector, a.model) if vision_arg else None
            spec = modelfile.ModelSpec(a.model, alias=a.alias, gpu=a.gpu, vision=vision_arg,
                                       engine_words=tuple(file_engine + cli_engine), projector=projector,
                                       hold=a.vision_hold, vision_exe=a.vision_exe)
            cfg.update({k: v for k, v in modelfile.model_config(spec, a.engine_bin).items() if k not in cfg})
        except (OSError, ValueError, KeyError) as e:
            fail(f"{a.model}: {e}")
        if not a.mock_engine:
            # the engine's own choice, printed once here; the engine then sees only these cards, main first
            try:
                plan = model_plan(a.engine_bin, a.model, a.gpu, list(spec.engine_words), a.gpu_mode, a.gpu_share)
            except ValueError as e:
                from serve.config import engine_groups
                kv = next((v for k, *v in reversed(engine_groups(list(spec.engine_words))) if k == "--kv"), [])
                fail(f"{a.model}: {e}" + (f" (requested --kv {kv[0]})" if kv else ""))
            card = vision_card(mode)
            if card is not None:                       # a numbered sidecar card: the engine's sm_120 rule is the
                if gpu_card_name(card) is None:        # engine's; the sidecar is its own build and says whether
                    fail(f"vision: GPU {card} is not found by nvidia-smi")   # the sidecar checks the card itself
            for note in plan.get("notes") or []:
                print(f"[server] {note}", flush=True)
            if plan.get("warning"):
                print(f"[server] warning: {plan['warning']}", flush=True)
            cfg["gpu"] = plan["devices"]
            cfg["spec"] = plan.get("spec")
            cfg["kv"] = plan.get("kv")                          # the model's --kv formats, if it takes the flag
            cfg["gpu_smi"] = [c.get("smi", -1) for c in plan.get("cards") or []]
            cfg["args"] += ["--gpu", ",".join(str(i) for i in range(len(plan.get("cards") or [])))]
            for flag, value in (("--gpu-mode", gpu_text(a.gpu_mode)), ("--gpu-share", gpu_text(a.gpu_share))):
                if value:                                  # the engine checks them again on the cards it was given
                    cfg["args"] += [flag, value]
        if not a.mock_engine:
            print(engine_line(file_engine, cli_engine, None, grammar_entry(a.grammar, sys.argv[1:], used_argv)), flush=True)
    if a.alias:
        cfg["model_name"] = a.alias
    listen = None
    try:                                                # fail fast if the port is taken
        if early is None:
            listen = claim_listener(a, ap)
    except OSError:
        fail(f"port {a.port} is in use (--port N)")
    # the tokenizer files, by name: the model file's own sections, else the folder --tokenizer names
    files = cfg.get("tokenizer")
    if not isinstance(files, dict):
        tpath = Path(a.tokenizer)
        files = {n: (tpath / n).read_bytes() for n in modelfile.TOKENIZER_SECTIONS if (tpath / n).exists()}
    tok = ByteTokenizer()
    if not a.mock_engine and a.model and "vocab.json" not in files:
        fail(f"tokenizer missing: {a.tokenizer}/vocab.json")
    if "vocab.json" in files:                           # built by the first request that needs it, as for several models
        tok = modelfile.build_tokenizer(files) if a.mock_engine else Lazy(lambda: modelfile.build_tokenizer(files))
    if not a.mock_engine and not a.model:               # --standby without a model: the Loader chooses one
        engine, vision, sampling_defaults = NoEngine(), None, {}
        cfg.setdefault("model_name", "no model loaded")
        print("[server] standby without a model: choose one in the Loader", flush=True)
    elif not a.mock_engine:
        vision = None
        env = child_env(cfg, loader.free_share_chosen())
        sampling_defaults = {**sampling_defaults_from_config(cfg), **a.sampling_launch}
        if sampling_defaults:
            print(sampling_line(sampling_defaults, a.sampling_cli, set(a.sampling_launch) - a.sampling_cli), flush=True)
        lazy = a.lazy or standby
        if standby:                                     # the Loader's Load starts the engine and the encoder
            cfg = {**cfg, "vision": None}
            print("[server] standby: the engine starts when the Loader loads the model", flush=True)
        if lazy and not standby:
            drop_sidecar_vision(cfg)
        if cfg.get("vision"):
            mode = cfg["vision"].get("mode")
            if mode == "dynamic":
                vision = EngineVision({**cfg["vision"], "media_cache": a.media_cache})
            else:
                vision = Vision(cfg["vision"], log=open(cfg["log"], "a", encoding="utf-8") if cfg.get("log") else None,
                                env=vision_env(env, mode))
            vision.cache_limit = a.vision_cache_mib << 20
        print(vision_line(cfg.get("vision"), cfg, vision.ready_s if vision else 0.0), flush=True)
        if lazy and not standby:
            print(tagged("model", "unloaded, the first request loads it"), flush=True)
        echo: dict = {}                                 # the engine's warnings and errors in this window, once the engine exists
        if cfg.get("log"):                              # follow the engine's log file
            threading.Thread(target=tail_file, args=(logs, cfg["log"], "eng"),
                             kwargs={"on_line": lambda text, end: echo["line"](text, end) if "line" in echo else None}, daemon=True).start()
        else:
            ProcessEngine.stderr_sink = lambda line: logs.add("eng", line)
        listen_first = bool(a.listen_first) and not lazy   # the engine starts after the HTTP server, on a thread
        known_flags = engine_flags_of(cfg["engine_bin"])
        has_grammar = known_flags is not None and "--grammar" in known_flags
        if a.grammar and not has_grammar:
            print(tagged("warning", "grammar is on but this engine has no --grammar; requests go without one"), flush=True)
        gwords = grammar_words(known_flags)
        if not (lazy or listen_first):                  # the engine starts now: the voice functions that load at the Load go in first
            try:
                voice_loader.ensure_first(voice_loader.Booting(settings_info(a, words), loader.model_facts(a.model)))
            except (OSError, ValueError, KeyError, struct.error) as e:
                print(f"[server] warning: the voice functions were not loaded before the model ({e})", flush=True)
        try:
            started_from = loader.system_now()            # RAM and commit before the engine starts
            engine = ProcessEngine(cfg["engine_bin"], engine_args(cfg) + gwords, log=cfg.get("log"), env=env,
                                   lazy=lazy or listen_first)
            echo["line"] = engine_echo(engine)
            if not (lazy or listen_first):              # loaded now: what it took, against the plan, once facts are read
                loaded_memory = (started_from, loader.system_now(0))
        except EngineStartError as e:
            print(f"[server] error: {e}", file=sys.stderr, flush=True)
            if e.log:
                print(f"[server] engine log: {e.log}", file=sys.stderr, flush=True)
            return 1
        if isinstance(vision, EngineVision):
            vision.attach(engine)
        if not listen_first:
            warn_tight_ram(engine.info.get("arena_mib"))
    else:
        engine, vision, sampling_defaults = MockEngine(tok, a.script or [
            "Thinking about it.</think>\n\nHello from the mock engine."], batch=a.max_running or 0,
            max_context=int(flag_value(words, "--max-context") or 32768)), None, dict(a.sampling_launch)
    # the model's exported template, else the bundled one
    dialect = dialect_for(cfg.get("arch"))
    template = files["chat_template.jinja"].decode("utf-8") if "chat_template.jinja" in files else \
        (ROOT / "serve/chat_template.jinja").read_text(encoding="utf-8")
    svc = Service(engine, tok, dialect.template(template),
                  model_name=cfg.get("model_name", "qwen3.8-flash-next"), vision=vision,
                  sampling_defaults=sampling_defaults, fit_max_tokens=a.fit_max_tokens, grammar=a.grammar,
                  grammar_engine=bool(a.mock_engine or has_grammar), dialect=dialect,
                  video_max_tokens=a.video_max_tokens)
    svc.logs = logs
    if not a.request_log_mib > 0 or a.request_log_mib == float("inf"):
        fail(f"--request-log-mib {a.request_log_mib:g}: expected a number of MiB above 0")
    svc.reqlog = RequestLog(max_chars=int(a.request_log_mib * (1 << 20)), enabled=a.request_log != "off")
    state = f"on, up to {a.request_log_mib:g} MiB in memory" if svc.reqlog.enabled else "off"
    print(f"[server] request log: {state} (--request-log on|off, --request-log-mib N)", flush=True)
    svc.settings_info = settings_info(a, words)
    svc.standby = standby
    from serve import local_power
    from tadamoo import llm as tadamoo_llm
    svc.standby_wake = lambda: local_power.wake_default(svc, tadamoo_llm.registry())          # a prompt in standby loads the Machine Default when the chat is on the local engine
    svc.relaunch_on_model_change = bool(a.relaunch_on_model_change)
    try:
        facts = loader.model_facts(a.model) if a.model else dict(loader.DEMO_FACTS)
    except (OSError, ValueError, KeyError, struct.error) as e:
        print(f"[server] warning: the Loader cannot read {a.model} ({e}); it uses the demo sizes", flush=True)
        facts = dict(loader.DEMO_FACTS)
    if a.mock_engine:
        os.environ["TADAMOO_FAKE_SYSTEM_OK"] = "1"        # TADAMOO_FAKE_SYSTEM: demo memory readings for the mock
    svc.supervisor = supervisor.Supervisor(svc, sys.argv[1:], mock=bool(a.mock_engine), facts=facts)
    svc.model_catalog = model_list.Catalog()            # GET /v1/models lists the folders' other models too
    svc.model_catalog.items()                           # the first scan starts now, on a thread
    if loaded_memory:
        supervisor.record_memory(facts, svc.settings_info.get("running") or {}, *loaded_memory)
    if a.max_payload_mib < 1:
        fail(f"--max-payload-mib {a.max_payload_mib} must be at least 1")
    svc.max_payload = a.max_payload_mib << 20
    svc.health_loading_503 = a.health_loading == "503"   # /health answers 503 with the load while a model loads
    svc.api_key = api_key
    kept = server_key.KeyStore(userdata.path("server_key.json")).stored()
    if kept:                                            # a key changed from a client wins over --api-key
        svc.api_key = kept
        print("[server] the API key in force is the one kept in the data folder (changed from a client)", flush=True)
    svc.idle_unload_s = a.idle_unload or 0
    svc.min_free_vram_mib = a.min_free_vram_mib or 0
    svc.apply_limits(a)
    svc.lengths = lengthprobe.Lengths(lambda: svc.supervisor.facts)
    svc.gpu_indices = gpus_in_play(cfg, engine_args(cfg) if cfg.get("args") else [])   # the cards /metrics reads
    svc.gpu_index = svc.gpu_indices[0]
    svc.kv_formats = cfg.get("kv")
    os.environ["TADAMOO_URL"] = f"http://127.0.0.1:{a.port}"      # the workers and helpers this server starts ask it for VRAM leases here
    svc.control_token = write_control_token(a.port, a.control_secret_value) if a.control_secret else ""
    from tadamoo.llm.usage import UsageLog
    svc.usage_log = UsageLog()
    svc.engine_installed = bool(a.mock_engine or a.engine_bin)
    svc.web = not a.no_web
    svc.remote_admin = bool(getattr(a, "remote_admin", False) and svc.api_key)
    svc.public_name = a.public_name or ""
    svc.session_headers = tuple(h.strip().lower() for h in (getattr(a, "session_headers", "") or "").split(",") if h.strip())
    svc.allowed_hosts = tuple(dict.fromkeys([*(a.allowed_hosts or ()), *([a.public_name] if a.public_name else [])]))
    svc.allowed_origins = tuple(dict.fromkeys(a.allowed_origins or ()))
    if ANY_ORIGIN in svc.allowed_origins:
        print("[server] allowed-origins is *: pages of any website may use this server", file=sys.stderr, flush=True)
    svc.engine_port = a.engine_port if a.engine_port is not None else 0 if a.mock_engine else 7233     # a mock server never takes the real engine port unasked
    if early is None:
        httpd = serve(svc, host=a.host, port=a.port, sock=listen)
    else:                                               # the model is checked: the router serves it from now on
        router, registry, httpd = early
        svc.router = router
        router.shared = svc
        router.add_service(svc, 0)
        registry.finish()
        if isinstance(httpd, Server):
            start_harness(httpd)
    if svc.engine_port:
        os.environ["TADAMOO_ENGINE_URL"] = f"http://127.0.0.1:{svc.engine_port}"     # the harness's model calls, in this process and the ones it starts
    else:
        os.environ.pop("TADAMOO_ENGINE_URL", None)
    from serve import billion_context, chatctx, llamacpp_api, voice_api, voice_settings
    threading.Thread(target=voice_settings.ensure_models_dir, daemon=True, name="voice-models-dir").start()    # the voice service reads the same folder from voice.json
    voice_api.ensure_wake_features_soon()                                                                 # the wake phrase's 2.4 MB of features, when missing
    threading.Thread(target=voice_settings.write_server_address, args=(httpd.server_address[1],), daemon=True, name="voice-server-address").start()    # and finds this server
    threading.Thread(target=billion_context.start, args=(httpd.server_address[1], lambda: chatctx._limit(svc)), daemon=True, name="billion-context-start").start()
    threading.Thread(target=llamacpp_api.start_if_enabled, daemon=True, name="llamacpp-start").start()   # only when the person left it set to start with TaDaMoo
    svc.start_idle_unload()
    if standby and not a.mock_engine and not a.no_load_at_start:     # no model loaded and the chat on the local engine: the Machine Default loads now, not at the first prompt
        threading.Thread(target=local_power.load_at_start, args=(svc, tadamoo_llm.registry()), daemon=True, name="load-at-start").start()
    from serve import llamacpp as llamacpp_mod
    local_power.Power(tadamoo_llm.registry(), tadamoo_llm.store.Ledger(), svc, llamacpp_mod.get).start()          # the models set to unload when idle (Models > Providers)
    here = "127.0.0.1" if a.host in ("0.0.0.0", "", "::") else a.host

    def say_ready():
        if STARTING["model"]:                           # a start that was asked to load a model is ready: the old failure is over
            STARTING["model"] = None
            local_power.forget_failed_start()
        print(f"[server] ready: http://{here}:{a.port}/v1 (OpenAI /v1/chat/completions, Anthropic /v1/messages), "
              f"context {engine.max_context} tokens{', images on' if vision else ''}"
              f"{', API key required' if svc.api_key else ''}", flush=True)
        if getattr(engine, "batch", 0):
            side = getattr(engine, "side_slot", None)
            main = engine.batch - (0 if side is None else 1)
            print(f"[server] parallel: {main} requests at once, the rest wait in order; each conversation may reach "
                  f"{engine.max_context} tokens", flush=True)
            if side is not None:
                print(f"[server] technical session: slot {side + 1} of {engine.side_context()} tokens for the short calls of "
                      "the harness; end_turn_bias, logit_bias and relaxed drafting are off while it is on", flush=True)
            elif getattr(a, "side_slot", 0):
                print("[server] warning: the technical session was asked for but the engine runs without it "
                      "(see the engine log: its slot did not fit)", flush=True)
        if getattr(a, "side_off_why", None):
            print(f"[server] technical session off: {a.side_off_why}", flush=True)
        if getattr(a, "kv_changed", None):
            print(f"[server] kv       int8 instead of {a.kv_changed} (the technical session needs it; --side-slot 0 keeps {a.kv_changed})", flush=True)
        if getattr(a, "kv_added", False):
            print("[server] kv       int8 (the parallel slots need it)", flush=True)
        if getattr(a, "side_clamp", None):
            print(f"[server] warning: --parallel {a.side_clamp[0]} and the technical session need {a.side_clamp[0] + 1} slots, "
                  f"the engine's most is 8: {a.side_clamp[1]} requests at once", flush=True)

    failed = threading.Event()                          # --listen-first: the model did not load

    started = {"before": None, "done": False}

    def after_load():
        """--listen-first: once the engine has loaded, the memory it took and the ready line (the first load only)."""
        if started["done"]:
            return
        started["done"] = True
        warn_tight_ram(engine.info.get("arena_mib"))
        supervisor.record_memory(svc.supervisor.facts, svc.settings_info.get("running") or {}, started["before"],
                                 loader.system_now(getattr(svc, "gpu_index", 0)))
        say_ready()
        first_calibration()

    def first_calibration():
        """The first load of a model measures its speeds for the Loader's predictions (or the configuration wizard's
        measurement, when the wizard started this server with the model it measures)."""
        if loader_api.pending_measure(svc):
            return
        svc.supervisor.after_load()                     # the model's lengths are read; the first calibration and length are measured

    if listen_first:
        print(f"[server] listening on http://{here}:{a.port}/ while the model loads (the Monitor shows Loading)",
              flush=True)
        started["before"] = loader.system_now(getattr(svc, "gpu_index", 0))
        svc.on_loaded = after_load
        svc.start_load()
    elif standby:
        print(f"[server] standby: http://{here}:{a.port}/ answers; no model is loaded until the Loader's Load",
              flush=True)
    else:
        say_ready()
        if not a.lazy:
            first_calibration()
    if svc.web:
        print(f"[server] web UI: http://{here}:{a.port}/ (chat, monitor, settings; Ctrl+C stops)", flush=True)
    else:
        print("[server] web page off (--no-web): the API only (Ctrl+C stops)", flush=True)
    if a.host not in LOOPBACK_NAMES:
        # reachable from other devices: print the addresses
        ips = lan_addresses()
        for ip in ips:
            print(tagged("network", f"http://{ip}:{a.port}/v1"), flush=True)
        if not ips:
            print(tagged("network", f"port={a.port}"), flush=True)
        if exposed_without_key(a.host, svc.api_key):
            print(tagged("warning", "no api key, open to the network (--api-key KEY)"), flush=True)
    if a.open and svc.web:
        open_when_ready(svc, f"http://{'127.0.0.1' if a.host in ('0.0.0.0', '') else a.host}:{a.port}/",
                        now=not listen_first)
    # SIGTERM takes Ctrl+C's path (QUIT to the engine) so a container stop does not orphan it
    def on_sigterm(signum, frame):
        raise KeyboardInterrupt
    try:
        signal.signal(signal.SIGTERM, on_sigterm)
        # a shell that starts the server in the background leaves SIGINT ignored, and Python then raises no
        # KeyboardInterrupt for it: Ctrl+C's path is installed whatever the server inherited
        signal.signal(signal.SIGINT, signal.default_int_handler)
    except (ValueError, OSError, AttributeError):         # not the main thread
        pass
    try:
        while not failed.is_set() and not svc.exit_request.is_set():
            if svc.boot_error is not None:              # the start-up load failed: the requests waiting on it have the error
                print(f"[server] error: {svc.boot_error}", file=sys.stderr, flush=True)
                if getattr(svc.boot_error, "log", None):
                    print(f"[server] engine log: {svc.boot_error.log}", file=sys.stderr, flush=True)
                failed.set()
                break
            time.sleep(1)                               # a timed wait keeps Ctrl+C deliverable
        if failed.is_set():
            print("[server] stopping: the model did not load", flush=True)
        else:
            print(f"[server] stopping so the program that started me starts me again with the new model "
                  f"(exit code {RELAUNCH_EXIT_CODE})", flush=True)
    except KeyboardInterrupt:
        print("[server] stopping (Ctrl+C again to force)", flush=True)
    engine = svc.engine
    closers = [stop_sessions, (lambda: svc.avatar_on_request.shutdown() if getattr(svc, "avatar_on_request", None) else None), (lambda: svc.voice_lend.shutdown() if getattr(svc, "voice_lend", None) else None), (lambda: svc.vram_broker.shutdown() if getattr(svc, "vram_broker", None) else None), (lambda: svc.heavy_swap.shutdown() if getattr(svc, "heavy_swap", None) else None), svc.stop, (lambda: svc.remote.close() if getattr(svc, "remote", None) else None), httpd.shutdown, getattr(engine, "close", None), svc.vision.close if svc.vision else None]
    for close in filter(None, closers):
        try:
            close()
        except KeyboardInterrupt:                       # second Ctrl+C: do not wait for the engine
            if getattr(engine, "proc", None):
                engine.proc.kill()
        except Exception as exc:                        # an engine that would not end (EngineStuck): the rest still close
            print(f"[server] warning: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
    # no engine outlives a server that says it stopped: whatever one an engine object no longer holds ends here
    if lifeline.reap():
        print("[server] an engine was still running and was ended", file=sys.stderr, flush=True)
    print("[server] stopped", flush=True)
    if failed.is_set():
        return 1
    return RELAUNCH_EXIT_CODE if svc.exit_request.is_set() else 0


def main_multi(ap, settings) -> int:
    """The start of a --config that lists several models: the server listens at once, each model is checked in the
    background and registered on the router, one model loaded at a time."""
    engine_bin = ap.parse_known_args(sys.argv[1:])[0].engine_bin
    a = settings[0][0]                                  # the options every model shares read the same in each
    multi = len(settings) > 1
    service.DEBUG, engine_process.REQUEST_LINES = a.debug, a.request_lines
    color_mode = a.log_colors or os.environ.get("BASALT_LOG_COLORS") or "auto"
    if color_mode not in ("auto", "on", "off"):
        fail(f"BASALT_LOG_COLORS: expected auto, on, or off, got {color_mode!r}")
    logs = LogBuffer()                                  # this process's and the engine's output
    sys.stdout, sys.stderr = (TeeStream(ColorStream.wrap(sys.stdout, mode=color_mode), logs, "srv"),
                              TeeStream(ColorStream.wrap(sys.stderr, mode=color_mode), logs, "srv"))
    print(tagged("legend", LEGEND), flush=True)          # first line, so the key precedes every value
    problems = model_file_problems(settings)
    for line in problems:
        print(f"[server] error: {line}", file=sys.stderr)
    if problems:
        return 2
    # everything the settings alone can say is checked before the server listens, so a bad start exits at once; what
    # needs the engine is checked after, while the page is already up
    try:
        check_start(settings)
    except ValueError as e:
        fail(str(e))
    shared = Shared(logs)
    shared.build = engine_build_of(engine_bin) if engine_bin else None   # the console shows it before any model loads
    used_argv = settings[0][1]
    if any(x == "--api-key" and i + 1 < len(used_argv) and not used_argv[i + 1].strip() or x.strip() == "--api-key="
           for i, x in enumerate(used_argv)):
        # an empty key would silently disable authentication
        print("[server] error: --api-key is empty (give a key, or leave it out)", file=sys.stderr)
        return 2
    if a.max_payload_mib < 1:
        fail(f"--max-payload-mib {a.max_payload_mib} must be at least 1")
    shared.max_payload = a.max_payload_mib << 20
    shared.health_loading_503 = a.health_loading == "503"
    if a.api_key_file:
        if a.api_key:
            print("[server] error: give --api-key or --api-key-file, not both", file=sys.stderr)
            return 2
        try:
            a.api_key = api_key_from_file(a.api_key_file)
        except ValueError as e:
            print(f"[server] error: {e}", file=sys.stderr)
            return 2
    try:
        shared.api_key = api_key_of(a.api_key)
    except ValueError as e:
        print(f"[server] error: {e}: give a key, or leave --api-key out", file=sys.stderr)
        return 2
    shared.session_headers = tuple(h.strip().lower() for h in (a.session_headers or "").split(",") if h.strip())
    shared.allowed_hosts = tuple(dict.fromkeys([*(a.allowed_hosts or ()), *([a.public_name] if a.public_name else [])]))
    shared.allowed_origins = tuple(dict.fromkeys(a.allowed_origins or ()))
    shared.public_name = a.public_name or ""
    shared.control_token = ""
    shared.remote_admin = False
    shared.web = not a.no_web
    shared.engine_port = 0
    try:                                                # fail fast if the port is taken
        listen = claim_listener(a, ap)
    except OSError:
        fail(f"port {a.port} is in use (--port N)")
    if shared.allowed_hosts:
        print(tagged("hosts", ",".join(shared.allowed_hosts)), flush=True)
    registry = Registry([(m.alias or (Path(m.model).name if m.model else "basalt"),
                          Path(m.model).name if m.model else "basalt",
                          configured_max_context(cli_engine, file_engine), [e.alias for e, _ in m.adapters])
                         for m, _, file_engine, cli_engine in settings])
    router = Router([], shared=shared, registry=registry, max_loaded=a.max_loaded_models, max_queue=a.max_queue,
                    queue_timeout=a.queue_timeout, pool_spread=a.pool_spread)
    httpd = serve(router, host=a.host, port=a.port, sock=listen)
    here = url_host(a.host)
    # the one place the addresses and the APIs are printed: the server listens before the models are checked
    print(tagged("ready", f"http://{here}:{a.port}/v1  openai+anthropic  stats http://{here}:{a.port}/"
                 + (" api-key=on" if shared.api_key else "")), flush=True)
    if a.host not in LOOPBACK_NAMES:
        # reachable from other devices: print the addresses
        ips = lan_addresses()
        for ip in ips:
            print(tagged("network", f"http://{url_host(ip)}:{a.port}/v1"), flush=True)
        if not ips:
            print(tagged("network", f"port={a.port}"), flush=True)
        if exposed_without_key(a.host, shared.api_key):
            print(tagged("warning", "no api key, open to the network (--api-key KEY)"), flush=True)

    def announcer(s: Service, m):
        first_load, said_video = [True], [False]

        def announce():
            """After every weights load: the slot table once, then the weights line (no URL)."""
            engine = s.engine
            if first_load[0]:
                first_load[0] = False
                if not a.mock_engine:
                    warn_tight_ram(engine.info.get("arena_mib"))
                if getattr(engine, "batch", 0):
                    requested = None if m.max_running_cards else m.max_running
                    print(tagged("slots", slots_text(engine.batch, engine.max_context, m.kv_pool, requested) + ", others queue"),
                          flush=True)
            print(tagged("weights", f"loaded{f' {s.model}' if multi else ''}, ctx={engine.max_context} "
                                    f"images={'on' if s.vision else 'off'}"), flush=True)
            # with image input on, whether video works too: the encoder's own word (FFmpeg found or not), once
            video = s.vision.video_state() if s.vision is not None and hasattr(s.vision, "video_state") else None
            if video and not said_video[0]:
                said_video[0] = True
                state, _, why = video.partition(" ")
                print(tagged("video", f"{state}, {why}" if s.dialect.video_pad else "off, this model reads no video"),
                      flush=True)
        return announce

    stopped = threading.Event()

    def register() -> None:
        """Check each model with the engine and put its Service on the router, in the config's order. A model that fails
        is named and left out; the others serve."""
        refused = (lambda path, group: flag_refused(engine_bin, path, group)) if engine_bin else None
        try:
            checked = model_settings(ap, sys.argv[1:], refused)
        except ValueError as e:
            return give_up(f"--config: {e}")
        try:
            known = engine_flags_of(engine_bin) if engine_bin else None
        except ValueError as e:
            return give_up(str(e))
        for m in checked:
            side_slot_for(m[0], known)
        plans = parallel_map(lambda m: plan_of(m[0], m[2], m[3]), checked)
        cfgs: list[dict | None] = []
        for i, ((m, used, file_engine, cli_engine), plan) in enumerate(zip(checked, plans)):
            try:
                cfgs.append(check_model(m, file_engine, cli_engine, used, known, plan))
            except ModelError as e:
                cfgs.append(None)
                refuse(i, str(e))
        ok = [i for i, c in enumerate(cfgs) if c is not None]
        if not ok:
            return no_models()
        width = max(len(cfgs[i].get("model_name") or "") for i in ok) + 1
        shared_items = [x for x in cfgs[ok[0]].get("items", []) if all(x in cfgs[i].get("items", []) for i in ok[1:])] \
            if len(ok) > 1 else []
        line, shared_sleep = shared_line(shared_items, [checked[i][0].idle_sleep for i in ok])
        if line:
            print(tagged("engine", line), flush=True)
        from serve.totals import totals_path_of, totals_path_for_model, totals_reset_file
        pricing_cli = getattr(a, "pricing_cli", set())
        totals_owner: dict[str, str] = {}
        for i in ok:
            if stopped.is_set():
                return
            m = checked[i][0]
            cfgs[i]["shared_items"], cfgs[i]["name_width"] = shared_items, width
            try:
                configs = replica_configs(cfgs[i])
                replicas = [build_model(m, cfg, logs, multi or len(configs) > 1, known) for cfg in configs]
                s = replicas[0]
                pool = replicas if len(replicas) > 1 else []
                check_models([*router.services, s], {**router.pools, s: replicas})
                try:
                    adapted = adapted_services(s, m, cfgs[i])
                except ValueError as e:
                    raise ModelError(str(e)) from None
                for replica in replicas[1:]:
                    replica.share_model_state(s)
                tp = totals_path_of(a.totals_file, a.config)
                if tp and multi:
                    try:
                        tp = totals_path_for_model(tp, s.model)
                    except ValueError as e:
                        raise ModelError(str(e)) from None
                    if tp in totals_owner:
                        raise ModelError(f"models {totals_owner[tp]!r} and {s.model!r} would share the totals file {tp}; "
                                         "rename one of them")
                    totals_owner[tp] = s.model
            except ModelError as e:
                refuse(i, str(e))
                continue
            s.cost_input_per_million = a.cost_in
            s.cost_output_per_million = a.cost_out
            s.cost_cache_write_per_million = a.cost_cache_write
            s.cost_cache_hit_per_million = a.cost_cache_hit
            if tp:
                if a.totals_reset:
                    prev = totals_reset_file(tp)
                    if prev:
                        print(tagged("totals", f"reset {s.model}, previous saved to {prev}"), flush=True)
                s.totals_path = tp
                s.load_totals(pricing_cli)
            for replica in replicas:
                replica.start_idle_unload(unloader=lambda idle_for=None, r=replica: router.unload(r, idle_for=idle_for))
                replica.start_idle_sleep(announce=not shared_sleep, name=s.model if multi else None)
                replica.on_loaded = announcer(replica, m)
            router.add_service(s, i, pool, adapted)
        services = list(router.services)
        if not services:
            return no_models()
        refusal = co_resident_refusal(a.max_loaded_models, {s.model: router.cards(s) for s in services})
        if refusal:
            return give_up(refusal)
        if a.max_loaded_models > 1:
            print(tagged("models", f"up to {a.max_loaded_models} loaded at once, one per card; the least recently used "
                                   f"idle one makes room"), flush=True)
        try:
            if a.model_cache_mib and len(services) > 1:
                router.set_cache(*model_cache_plan(a, services))
        except SystemExit:                              # fail() printed why
            return give_up(None)
        router.start_telemetry()
        if router.cache is not None:
            router.start_guard()
        registry.finish()
        if isinstance(httpd, Server):                   # TaDaMoo's services, over the model the router shows
            start_harness(httpd)
        first = registry.slots[0].svc
        if a.mock_engine:
            for s in services:
                s.on_loaded()
        # A fast engine can finish while the registration thread prepares the tokenizer.
        if a.open:
            open_when_ready(router.front, f"http://{here}:{a.port}/", now=bool(a.mock_engine or a.lazy))
        if not a.mock_engine and not a.lazy and first is not None:
            if multi or first in router.pools:
                router.preload(first)                   # the first entry; a failed load leaves the others servable
            else:
                first.start_load()                      # the page and the API are up; requests wait for the load

    def refuse(index: int, why: str) -> None:
        name = registry.slots[index].name
        print(f"[server] error: model '{name}': {why}", file=sys.stderr, flush=True)
        registry.failed(index, why)

    def no_models() -> None:
        reasons = " | ".join(slot.error for slot in registry.slots if slot.error)
        give_up(f"no model passed its checks: {reasons}")

    def give_up(why) -> None:
        if why:
            print(f"[server] error: {why}", file=sys.stderr, flush=True)
        registry.abort(why or "start failed")

    def register_guarded() -> None:
        try:
            register()
        except Exception:
            import traceback
            traceback.print_exc()
            give_up("the model checks crashed")

    threading.Thread(target=register_guarded, daemon=True, name="register").start()
    # SIGTERM takes Ctrl+C's path (QUIT to the engine) so a container stop does not orphan it
    def on_sigterm(signum, frame):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)   # one stop: a later TERM must not cut the engine's QUIT short
        raise KeyboardInterrupt
    try:
        signal.signal(signal.SIGTERM, on_sigterm)
        # a shell that starts the server in the background leaves SIGINT ignored, and Python then raises no
        # KeyboardInterrupt for it: Ctrl+C's path is installed whatever the server inherited
        signal.signal(signal.SIGINT, signal.default_int_handler)
    except (ValueError, OSError, AttributeError):         # not the main thread
        pass
    rc = 0
    try:
        while True:
            time.sleep(1)                               # a timed wait keeps Ctrl+C deliverable
            first = registry.slots[0].svc
            if registry.fatal is not None:              # the checks of the whole start failed
                rc = 2
                raise KeyboardInterrupt
            if first is not None and first.boot_error is not None:   # the start-up load failed: requests waiting on it get the error
                time.sleep(2)
                rc = 1
                raise KeyboardInterrupt
    except KeyboardInterrupt:
        stopped.set()
        if not rc:
            print("[server] stopping (Ctrl+C again to force)", flush=True)
        services = list(router.services)
        closers = [router.stop, httpd.shutdown]
        for s in router.engines:
            closers += [getattr(s.engine, "close", None), s.vision.close if s.vision else None]
        for close in filter(None, closers):
            try:
                close()
            except KeyboardInterrupt:                   # second Ctrl+C: do not wait for the engine
                for s in router.engines:
                    if getattr(s.engine, "proc", None):
                        s.engine.proc.kill()
            except Exception as exc:                    # an engine that would not end (EngineStuck): the rest still close
                print(f"[server] warning: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        # no engine outlives a server that says it stopped: whatever one an engine object no longer holds ends here
        if lifeline.reap():
            print("[server] an engine was still running and was ended", file=sys.stderr, flush=True)
        print("[server] stopped", flush=True)
    return rc


if __name__ == "__main__":
    code = main()
    # a thread still busy with a late request must not keep a server that has stopped alive
    exiter = threading.Timer(10.0, os._exit, [code if isinstance(code, int) else 1])
    exiter.daemon = True
    exiter.start()
    sys.exit(code)
