"""Server settings: the command-line parser, the --config file and engine flag checks."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

if __name__ == "__main__":  # basalt-bench runs this file from the caller's working directory
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from serve import ROOT, adapters, flag_table
from serve.engine.flags import flag_index, flag_value
from serve.engine.image_source import parse_url_host
from serve.engine.vision import VIDEO_MAX_TOKENS, VISION_MODES, VISION_USAGE, vision_mode
from serve.origin_guard import check_hostname, check_origin
from serve.util.config_json import load_config_json, without_comments
from serve.util.console import tagged
from serve.util.parallel import parallel_map
from serve.util.text import THINK_CLOSE_MAX, valid_think_close, valid_think_close_seq


CONFIG_VERSION = 2                          # the config file's "version"; a file without one is this format's first
ENGINE_FLAGS = flag_table.load()["engine"]
RUNNING_MAX = 64                            # the most slots; each engine refuses a start above its own
SIDE_SLOT_DEFAULT = 30000                   # the technical session's context when --side-slot gives none
SIDE_SLOT_MIN = 4096                        # ... and the least it may hold
SIDE_SLOT_MAX = 2147483639
RELAUNCH_EXIT_CODE = 75                     # --relaunch-on-model-change: start me again (EX_TEMPFAIL)
CONFIG_PATHS = ("model", "tokenizer", "image-dir")       # relative to the config file
# a model entry's own, and what it may also inherit from the top-level "engine"; other server options are the server's
ENTRY_OPTIONS = frozenset({"model", "alias"})
MODEL_OPTIONS = frozenset({
    "gpu", "gpu-mode", "gpu-share", "vision", "vision-exe", "media-cache", "max-running", "kv-pool", "idle-sleep", "idle-unload", "min-free-vram-mib", "fit-max-tokens",
    "grammar", "reasoning-effort", "reasoning-wrap-up", "thinking-loop-tokens", "thinking-max-codeblocks", "answer-room", "temperature", "top-p", "top-k", "min-p",
    "presence-penalty", "frequency-penalty", "repetition-penalty", "penalty-last-n", "seed", "video-max-tokens", "vision-hold", "vision-projector", "vision-cache-mib", "terse"})
GRAMMAR_DEFAULT = True                      # the `grammar` option when neither the file nor the command line sets it
REMOVED_SERVER_KEYS = ("reasoning-budget-tokens", "max-answer-tokens")   # server options a saved file may still hold: dropped
REMOVED_ENGINE_KEYS = ("spec-min-p",)       # engine flags a saved file may still hold: dropped, the engine no longer has them


def engine_flags_of(engine_bin: str, model: str | None = None) -> set[str] | None:
    """The long flags the engine binary accepts, as it lists them itself (`--list-flags`, which touches no GPU); with a
    model, the ones that model takes (a one-slot model takes no slot flags). None when it cannot be run. ValueError for a
    binary that runs but does not list its flags: it predates the option."""
    try:
        run = subprocess.run([engine_bin, "--list-flags"] + ([model] if model else []), capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    flags = {w for w in run.stdout.split() if w.startswith("--")}
    if run.returncode != 0 or not flags:
        raise ValueError(f"{engine_bin} does not list its flags (--list-flags): rebuild the engine")
    return flags


def engine_build_of(engine_bin: str) -> dict | None:
    """{"version": "0.10.0", "commit": "2b6848c5cb" or None} of the engine binary, as `--version` prints it
    (v0.10.0 (2b6848c5cb); the version alone outside a git checkout); None when it cannot be run or says neither."""
    try:
        run = subprocess.run([engine_bin, "--version"], capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    said = re.fullmatch(r"v(\S+)(?: \(([^()\s]+)\))?", run.stdout.strip()) if run.returncode == 0 else None
    return {"version": said[1], "commit": said[2]} if said else None


def server_options(ap: argparse.ArgumentParser) -> dict:
    """{name: action} of the server's own options (names without the dashes), apart from --config and --help."""
    return {o[2:]: act for act in ap._actions for o in act.option_strings
            if o.startswith("--") and o[2:] not in ("help", "config")}


def grammar_words(known: set[str] | None) -> list[str]:
    """The engine words that make grammar enforcement available: `--grammar on` whenever the engine binary has the
    flag (a request's grammar key enforces; the server option only decides which requests carry one), so an engine
    without it still starts."""
    return ["--grammar", "on"] if known is not None and "--grammar" in known else []


def split_engine_extras(extras: list[str]) -> list[str]:
    """The unknown command-line words, which go to the engine as typed: it parses its own flags and their values.
    A `--flag=VALUE` word is split in two, as the engine has no `=` form. ValueError for a leading word that is not
    a flag."""
    if extras and not (extras[0].startswith("--") and len(extras[0]) > 2):
        raise ValueError(f"unexpected {extras[0]!r}")
    out: list[str] = []
    for word in extras:
        flag, eq, value = word.partition("=")
        if eq and word.startswith("--") and len(flag) > 2:
            out += [flag, value]
        else:
            out.append(word)
    return out


# the engine flags that take one value or a comma-separated list (form "list"): a config list is joined with commas
ENGINE_COMMA_LISTS = frozenset(k for k, e in ENGINE_FLAGS.items() if flag_table.facts(e).get("form") == "list")


def engine_words(key: str, value) -> list[str]:
    """Convert a config entry to engine CLI words.

    Booleans toggle switches. Strings and numbers take one word. A list supplies
    nonnegative integers joined by commas, where the flag takes them.
    """
    name = str(key).strip().lower().replace("_", "-").removeprefix("--")
    flag = "--" + name
    if name in REMOVED_ENGINE_KEYS:
        return []
    if name == "kv" and isinstance(value, str) and value.strip().lower() in ("q4_0", "q4"):
        print(tagged("engine", "engine.kv q4_0 left the engine; nvfp4 takes the same bytes per token: starting with nvfp4"), flush=True)
        value = "nvfp4"
    if isinstance(value, bool):
        return [flag] if value else (["--no-vram-elastic"] if flag == "--vram-elastic" else [])
    if name in ENGINE_COMMA_LISTS and isinstance(value, list):
        if not value or not all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in value):
            raise ValueError(f"engine.{key}: expected a nonnegative integer or list of nonnegative integers, not {value!r}")
        return [flag, ",".join(str(x) for x in value)]
    if isinstance(value, list):
        raise ValueError(f"{name} takes one value, got {json.dumps(value)}")
    if not isinstance(value, (str, int, float)) or str(value).strip() == "":
        raise ValueError(f"engine.{key}: expected a string or number, or true/false for a switch, not {value!r}")
    return [flag, str(value)]


@dataclass
class ModelEntry:
    """One entry of "models": its server options as command-line words, the engine words of the top-level "engine" (taken
    where the model has the flag) and its own (a flag it lacks stops the start)."""
    path: str
    argv: list[str] = field(default_factory=list)
    shared_words: list[str] = field(default_factory=list)
    own_words: list[str] = field(default_factory=list)
    vision_exe: str | None = None
    index: int = 0                              # its place in the file's "models"
    adapters: list[adapters.AdapterEntry] = field(default_factory=list)    # the entries that name it as their base
    adapter_files: list[str] = field(default_factory=list)                 # its own "adapter"
    draft_vocab: tuple[str, str] | None = None                             # its effective setting name and file


@dataclass
class ConfigFile:
    server_argv: list[str]
    models: list[ModelEntry]


def option_words(where: str, key, value, act, here: Path) -> list[str]:
    """The command-line words of one server option from a config file, so every command-line check applies."""
    name = config_name(key)
    flag = "--" + name
    if name == "vision":                               # a mode; booleans are refused
        try:
            return ["--vision", vision_mode(value)]
        except ValueError as e:
            raise ValueError(f"{where}.{key}: {e}") from None
    if name == "request-log" and isinstance(value, bool):    # true or false in the file; on or off on the line
        return [flag, "on" if value else "off"]
    if name == "side-slot" and isinstance(value, bool):      # true: the default size; false: off
        return [flag, str(SIDE_SLOT_DEFAULT) if value else "0"]
    if name == "vision-exe":                           # custom vision executable path: a string, so the error names the key
        if not isinstance(value, str):
            raise ValueError(f"{where}.{key}: expected a string path")
        return [flag, value]
    if name == "answer-room":                          # auto, or a whole number of tokens as a number or a string
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ValueError(f'{where}.{key}: "auto" or a whole number of tokens (0 = none), not {value!r}')
        try:
            return [flag, str(answer_room(str(value)))]
        except argparse.ArgumentTypeError as e:
            raise ValueError(f"{where}.{key}: {e}") from None
    if name in ("gpu", "gpu-share") and isinstance(value, list):     # the cards, or their shares, as a list of numbers
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in value):
            raise ValueError(f"{where}.{key}: a number, a list of numbers or a string")
        return [flag, ",".join(str(x) for x in value)]
    if name == "kv-pool":                              # true, "full" or a count of tokens (300000, "300k", "1M")
        if value is True:
            return [flag, "on"]
        if isinstance(value, (bool, float)) or not isinstance(value, (str, int)):
            raise ValueError(f'{where}.{key}: true, "full" or a count of tokens (300000, "300k", "1M"), not {value!r}')
        try:
            return [flag, kv_pool_setting(str(value))]
        except argparse.ArgumentTypeError as e:
            raise ValueError(f"{where}.{key}: {e}") from None
    if act.nargs == 0:                                 # a switch
        if not isinstance(value, bool):
            raise ValueError(f"{where}.{key}: true or false")
        return [flag] if value else ([f"--no-{name}"] if isinstance(act, argparse.BooleanOptionalAction) else [])
    items = value if isinstance(value, list) else [value]
    if isinstance(value, list) and not isinstance(act, argparse._AppendAction):
        raise ValueError(f"{where}.{key}: one value, not a list")
    words: list[str] = []
    for item in items:
        if isinstance(item, bool) or not isinstance(item, (str, int, float)):
            raise ValueError(f"{where}.{key}: expected a string or number, not {item!r}")
        item = str(item)
        if name in CONFIG_PATHS and item:
            item = str((here / os.path.expanduser(item)))
        words += [flag, item]
    return words


def config_name(key) -> str:
    return str(key).strip().lower().replace("_", "-").removeprefix("--")


def config_dir(path: str) -> Path:
    """The directory a config file's relative paths resolve against: where the file is named, not where a symlink's
    target lives. A config that is itself a symlink (a Hugging Face cache snapshot, say) finds the files beside it."""
    return Path(os.path.abspath(path)).parent


def shell_path(path: Path) -> str:
    """`path` as one word of a printed command, in quotes when it holds a character the system's shell may act on: sh, or
    cmd and PowerShell, which both take double quotes. Not covered on Windows, as no one form is literal in both: cmd
    expands %NAME% inside double quotes, and PowerShell acts on $, a backtick and curly double quotes there."""
    if os.name != "nt":
        return shlex.quote(str(path))
    return f'"{path}"' if re.search(r"[\s&()^;,'{}|<>*?#~\u2018-\u201b]", str(path)) else str(path)


def read_config(path: str, text: str | None = None) -> dict:
    """The file's object, of this format and version; ValueError for anything else. `text` stands for what the file holds:
    a change is checked before it is written."""
    try:
        raw = load_config_json(path) if text is None else json.loads(without_comments(text))
    except OSError as e:
        raise ValueError(f"cannot read: {e.strerror or e}") from None
    except json.JSONDecodeError as e:
        raise ValueError(f"not valid JSON: {e}") from None
    if not isinstance(raw, dict):
        raise ValueError('expected {"version": ' + str(CONFIG_VERSION) + ', "server": {...}, "engine": {...}, "models": [...]}')
    version = raw.get("version", CONFIG_VERSION)
    if isinstance(version, bool) or not isinstance(version, int):
        raise ValueError('"version" must be a whole number')
    if version > CONFIG_VERSION:
        raise ValueError(f"this is a v{version} config; this Basalt reads v{CONFIG_VERSION}")
    if version < CONFIG_VERSION:
        raise ValueError(f'not a v{CONFIG_VERSION} config: its "version" is {version}; a v{CONFIG_VERSION} file has "version": {CONFIG_VERSION} and a "models" list '
                         '(docs/configuration/models.md)')
    if "models" not in raw:
        raise ValueError(f'not a v{CONFIG_VERSION} config: it has no "models" list; a server with no model of its own has "models": [] '
                         '(docs/configuration/models.md)')
    extra = set(raw) - {"version", "server", "engine", "models"}
    if extra:
        raise ValueError(f"unexpected key {sorted(extra)[0]!r}")
    return raw


SECRET_WORDS = frozenset({"key", "apikey", "token", "secret", "password", "passwd"})


HIDDEN = "(hidden)"                         # stands for a secret's value wherever a person or a model reads the settings


def secret_name(name) -> bool:
    """A setting whose name may hold a secret (api-key, key, token, password, in any spelling): its value is never shown.
    The engine's own flags hold none (`turn-token` is a token's number)."""
    words = re.split(r"[^a-z0-9]+", re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", str(name)).lower())
    return not SECRET_WORDS.isdisjoint(words) and config_name(name) not in ENGINE_FLAGS


def without_secrets(value):
    """`value` with the value of every field whose name may hold a secret hidden, at any depth."""
    if isinstance(value, dict):
        return {k: HIDDEN if secret_name(k) else without_secrets(v) for k, v in value.items()}
    if isinstance(value, list):
        return [without_secrets(v) for v in value]
    return value


def words_without_secrets(words: list[str]) -> list[str]:
    """Command-line words with the value of every flag whose name may hold a secret hidden."""
    out, i = [], 0
    while i < len(words):
        flag, eq, _ = words[i].partition("=")
        out.append(words[i])
        if flag.startswith("-") and secret_name(flag.lstrip("-")):
            if eq:
                out[-1] = f"{flag}={HIDDEN}"
            elif i + 1 < len(words) and not words[i + 1].startswith("--"):
                out.append(HIDDEN)
                i += 1
        i += 1
    return out


def settings_view(config: str | None, cli: list[str]) -> dict:
    """What the server was started with, for the console chat (/api/salty/config): the --config file as written and
    the command line as typed, with every secret's value hidden."""
    view = {"command_line": words_without_secrets(cli)}
    if config:
        view["config_path"] = os.path.abspath(config)
        view["config"] = without_secrets(read_config(config))
    return view


def load_config_file(path: str, ap: argparse.ArgumentParser, errors: list[str] | None = None,
                     text: str | None = None) -> ConfigFile:
    """A --config JSON file {"version": 2, "server": {...}, "engine": {...}, "models": [{...}]}. `server` holds what the
    whole server shares; `engine` what applies to every model that takes it; each entry of `models` names one model, and
    its settings win over `engine`'s. Engine flags map to values (true: switch, false: off, a list: several values). Paths
    are relative to the file; ValueError for anything else. Given `errors`, a setting that is wrong adds its message there
    and the rest is still read (the file's structure must be right to get that far); without it the first one is raised.
    `text`: as in read_config."""
    def refuse(e: ValueError) -> None:
        if errors is None:
            raise e
        errors.append(str(e))

    raw = read_config(path, text)
    server, shared, entries = raw.get("server", {}), raw.get("engine", {}), raw["models"]
    for k, v in (("server", server), ("engine", shared)):
        if not isinstance(v, dict):
            raise ValueError(f'"{k}" must be an object')
    if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
        raise ValueError('"models" must be a list of {"model": FILE, ...} (empty: no model yet, the Loader chooses one)')
    for section in (server, shared, *entries):
        for key in section:
            if re.sub(r"[^a-z]", "", str(key).lower()).startswith("apikey"):
                refuse(ValueError("api-key can't be set in a config file; pass --api-key or --api-key-file on the command line"))
    here = config_dir(path)
    known = server_options(ap)
    server_argv: list[str] = []
    for key, value in server.items():
        name = config_name(key)
        if name in REMOVED_SERVER_KEYS:
            continue
        if name == "engine-bin":
            raise ValueError("server.engine-bin: engine-bin is set by basalt serve")
        if name in ENTRY_OPTIONS or name in MODEL_OPTIONS:
            raise ValueError(f'server.{key}: a model setting, set it under "engine" or in a model entry')
        if name not in known:
            raise ValueError(f'server.{key}: not a server option (engine flags go under "engine")')
        server_argv += option_words("server", key, value, known[name], here)
    shared_model: dict[str, list[str]] = {}
    shared_engine: dict[str, list[str]] = {}
    for key, value in shared.items():
        try:
            name = config_name(key)
            if name in REMOVED_SERVER_KEYS:
                continue
            if name in ENTRY_OPTIONS or name in ("adapter", "base"):
                raise ValueError(f"engine.{key}: set it in a model entry")
            if name in MODEL_OPTIONS:
                shared_model[name] = option_words("engine", key, value, known[name], here)
            elif name in known:
                raise ValueError(f'engine.{key}: a server option, set it under "server"')
            else:
                shared_engine[name] = engine_words(key, value)
        except ValueError as e:
            refuse(e)
    models: list[ModelEntry] = []
    adapted: list[adapters.AdapterEntry] = []
    for i, entry in enumerate(entries):
        where = f"models[{i}]"
        if "base" in entry:
            adapted += adapter_entry(i, entries, shared_model, known, here, refuse)
            continue
        if not isinstance(entry.get("model"), str) or not entry["model"].strip():
            refuse(ValueError(f'{where}.adapter: needs "model" beside it, or "base": the alias of the model entry it adapts'
                              if "adapter" in entry and "model" not in entry else f'{where}: "model" names the model file'))
            entry = {**entry, "model": "?"}
        entry_model: dict[str, list[str]] = {}
        entry_engine: dict[str, list[str]] = {}
        adapter_files: list[str] = []
        for key, value in entry.items():
            try:
                name = config_name(key)
                if name in REMOVED_SERVER_KEYS:
                    continue
                if name == "adapter":
                    entry_engine[name], adapter_files = adapters.read(f"{where}.{key}", value, here)
                elif name in ENTRY_OPTIONS or name in MODEL_OPTIONS:
                    entry_model[name] = option_words(where, key, value, known[name], here)
                elif name in known:
                    raise ValueError(f'{where}.{key}: a server option, set it under "server"')
                else:
                    entry_engine[name] = engine_words(key, value)
            except ValueError as e:
                refuse(e)
        argv = [w for k, words in shared_model.items() if k not in entry_model for w in words]
        argv += [w for words in entry_model.values() for w in words]
        s_words = [w for k, words in shared_engine.items() if k not in entry_engine for w in words]
        own_words = [w for words in entry_engine.values() for w in words]
        vision_exe = entry.get("vision-exe") or entry.get("vision_exe")
        if vision_exe is not None and not isinstance(vision_exe, str):
            refuse(ValueError(f'{where}.vision-exe: expected a string path'))
        draft = entry_engine.get("draft-vocab", shared_engine.get("draft-vocab", []))
        draft_where = where if "draft-vocab" in entry_engine else "engine"
        draft_vocab = (draft_where + ".draft-vocab", draft[1]) if len(draft) == 2 else None
        models.append(ModelEntry(str(here / os.path.expanduser(entry["model"])), argv, s_words, own_words, vision_exe, i,
                                 adapter_files=adapter_files, draft_vocab=draft_vocab))
    for a in adapted:
        base = next(m for m in models if m.index == a.base)
        base.adapters.append(a)
        base.own_words += a.words
    if not models:                                     # no model yet: the shared settings still apply
        models.append(ModelEntry("", [w for words in shared_model.values() for w in words],
                                 [w for words in shared_engine.values() for w in words]))
    return ConfigFile(server_argv, models)


def adapter_entry(i: int, entries: list[dict], shared: dict[str, list[str]], known: dict, here: Path, refuse) -> list[adapters.AdapterEntry]:
    """Entry `i`, which names a `base`, as a list of one; empty when something in it is wrong, each error given to `refuse`.
    `shared`: the option words of the top-level "engine", of which it takes those an adapter entry may set."""
    where, entry = f"models[{i}]", entries[i]
    good, base, words, files, alias = True, 0, [], [], entry.get("alias")
    argv = {k: w for k, w in shared.items() if k in adapters.OPTIONS}

    def wrong(message: str) -> None:
        nonlocal good
        good = False
        refuse(ValueError(message))
    try:
        base = adapters.base_of_entry(i, entries)
    except ValueError as e:
        wrong(str(e))
    if not isinstance(alias, str) or not alias.strip():
        wrong(f'{where}: an entry with a "base" needs an "alias", the name its requests ask for')
    elif any(e.get("alias") == alias for k, e in enumerate(entries) if k != i):
        wrong(f"{where}.alias: {json.dumps(alias, ensure_ascii=False)} names two entries: give each its own alias")
    if "adapter" not in entry:
        wrong(f'{where}: an entry with a "base" needs an "adapter", the file it runs with')
    for key, value in entry.items():
        try:
            name = config_name(key)
            if name == "adapter":
                words, files = adapters.read(f"{where}.{key}", value, here, alias if isinstance(alias, str) else "?")
            elif name == "model":
                raise ValueError(f'{where}.{key}: an entry with a "base" runs on that entry\'s model: leave "model" out')
            elif name in adapters.OPTIONS:
                argv[name] = option_words(where, key, value, known[name], here)
            elif name not in ("alias", "base"):
                raise ValueError(f"{where}.{key}: not a setting of an adapter entry: the engine is the base entry\'s, so set it there "
                                 "(an adapter entry has its own sampling and thinking settings)")
        except ValueError as e:
            wrong(str(e))
    return [adapters.AdapterEntry(i, alias, base, [w for ws in argv.values() for w in ws], words, files)] if good else []


def model_settings(ap: argparse.ArgumentParser, cli: list[str], refused=None, text: str | None = None) -> list[tuple]:
    """parse_settings() for each model the server runs: the --config file's entries, else the command line's one.
    `refused(path, group)` says a model has no such engine flag; a top-level setting it refuses is left out of that model's
    words and named in `a.skipped`. With --config the command line's settings apply to every entry.
    `text`: as in read_config."""
    a_cli = ap.parse_known_args(cli)[0]
    if not a_cli.config:
        return [parse_settings(ap, cli, side=False)]
    given = [f for f, v in (("--model", a_cli.model), ("--alias", a_cli.alias)) if v]
    if given:
        verb = "is" if len(given) == 1 else "are"
        raise ValueError(f"{' and '.join(given)} {verb} not supported when using a config file")
    cfg = load_config_file(a_cli.config, ap, text=text)
    # the engine probes of every entry run at once; one probe per distinct (model file, flag group)
    probes = list(dict.fromkeys((entry.path, tuple(group)) for entry in cfg.models for group in engine_groups(entry.shared_words)))
    answers = dict(zip(probes, parallel_map(lambda p: refused(p[0], list(p[1])), probes))) if refused is not None else {}
    out = []
    for entry in cfg.models:
        kept, skipped = [], []
        for group in engine_groups(entry.shared_words):
            if answers.get((entry.path, tuple(group))):
                skipped.append(group[0])
            else:
                kept += group
        settings = parse_settings(ap, cli, cfg.server_argv, entry.argv, kept + entry.own_words, side=False)
        settings[0].skipped = skipped
        settings[0].adapter_files = entry.adapter_files
        settings[0].adapters = [(e, parse_settings(ap, cli, cfg.server_argv, e.argv)[0]) for e in entry.adapters]
        out.append(settings)
    return out


def single_settings(ap: argparse.ArgumentParser, cli: list[str], refused=None):
    """parse_settings() for this server, which runs one model: the --config file's only entry (or none: no model yet),
    with the command line's settings, --model and --alias included, on top of it."""
    a_cli = ap.parse_known_args(cli)[0]
    if not a_cli.config:
        return parse_settings(ap, cli)
    cfg = load_config_file(a_cli.config, ap)
    if len(cfg.models) != 1:
        raise ValueError(f'this server runs one model, and the config file lists {len(cfg.models)} in "models"')
    entry = cfg.models[0]
    kept, skipped = [], []
    groups = engine_groups(entry.shared_words)
    answers = parallel_map(lambda g: refused(entry.path, g), groups) if refused is not None and entry.path else [False] * len(groups)
    for group, no in zip(groups, answers):
        if no:
            skipped.append(group[0])
        else:
            kept += group
    settings = parse_settings(ap, cli, cfg.server_argv, entry.argv, kept + entry.own_words)
    settings[0].skipped = skipped
    return settings


def parse_settings(ap: argparse.ArgumentParser, cli: list[str], server_argv=(), model_argv=(), words=(), side: bool = True):
    """(args, argv, file_words, cli_words): parsed options, their source words and the engine words from each.
    The engine reads its flags in order and a later one wins, so file words then command-line words keep
    command line > config file > defaults; SystemExit(2) for a bad value, ValueError for a stray word or a clash."""
    a_cli, extras = ap.parse_known_args(cli)
    cli_words = split_engine_extras(extras)
    file_argv, file_words = [*server_argv, *model_argv], list(words)
    a = ap.parse_known_args(file_argv + cli)[0]
    a.skipped = []
    a.adapters, a.adapter_files = [], []        # a config file's (model_settings)
    a.sampling_launch = {k: getattr(a, k) for k in SAMPLING_KEYS if getattr(a, k) is not None}
    a.sampling_cli = {k for k in a.sampling_launch if getattr(a_cli, k) is not None}
    a.pricing_cli = set()
    for flag, attr in (("--cost-in", "cost_in"), ("--cost-out", "cost_out"),
                       ("--cost-cache-write", "cost_cache_write"), ("--cost-cache-hit", "cost_cache_hit")):
        if any(w == flag or w.startswith(flag + "=") for w in cli):
            a.pricing_cli.add(attr)
    if a.vision_cache_mib < 0:
        ap.error("--vision-cache-mib must be nonnegative")
    if a.vision == "":                                     # a bare --vision
        ap.error(VISION_USAGE)
    for act in ap._actions:                                # a repeatable command-line option replaces the file's
        if isinstance(act, argparse._AppendAction) and getattr(a_cli, act.dest) != act.default:
            setattr(a, act.dest, getattr(a_cli, act.dest))
    # A per-card list ("16,8", pool only) is kept aside for the replicas; everything else sees the largest count,
    # which is also what the engine words carry until each replica swaps in its own (server.replica_configs).
    a.max_running_cards = None
    if isinstance(a.max_running, tuple):
        a.max_running_cards = list(a.max_running)
        a.max_running = max(a.max_running_cards)
    # the technical session: one slot more than the conversations', the last, of its own size (--side-context)
    if a.side_slot is None:
        a.side_slot = 0 if a.mock_engine or not side else SIDE_SLOT_DEFAULT   # a mock engine, or several models, have none unless asked
    a.side_off_why = a.side_clamp = None
    side = a.side_slot or 0
    if side and ("--side-context" in file_words or "--side-context" in cli_words):
        raise ValueError("side-slot and engine --side-context both set: use side-slot")
    running = a.max_running
    if side:
        main = a.max_running or 1
        if main + 1 > RUNNING_MAX:
            a.side_clamp = (main, RUNNING_MAX - 1)
            main = RUNNING_MAX - 1
        running = main + 1
    # the engine takes it as its flag (a model of one slot has none and refuses it)
    a.side_words = None
    if running:
        words = cli_words if a_cli.max_running or (side and a_cli.side_slot) else file_words
        words.extend(["--max-running", str(running)])
        if side:
            words.extend(["--side-context", str(side)])
            a.side_words = (words, len(words) - 4)
    if a.kv_pool != "on":   # a floor of KV held from start (full: every slot's whole context)
        (cli_words if a_cli.kv_pool != "on" else file_words).extend(["--kv-pool", a.kv_pool])
    return a, file_argv + cli, file_words, cli_words


def pack_arch(path: str | None) -> str | None:
    """The architecture a .basalt model file names in its meta section; None when it cannot be read."""
    if not path:
        return None
    try:
        from model_file import ModelFile
        return json.loads(ModelFile(path).read("meta")).get("arch")
    except Exception:
        return None


def side_slot_for(a, known: set[str] | None) -> None:
    """Take the technical session's words back out of the engine words when the engine has no --side-context: the
    conversations keep the slots asked for and `a.side_off_why` says why the session is off."""
    if not getattr(a, "side_words", None):
        return
    if known is None or "--side-context" in known:         # the engine lists it: does this model's architecture take it?
        takes = flag_table.facts(flag_table.load()["engine"].get("side-context", {})).get("models")
        if known is None or not takes or (pack_arch(getattr(a, "model", None)) or takes[0]) in takes:
            return
    words, at = a.side_words
    del words[at:at + 4]
    if a.max_running:
        words[at:at] = ["--max-running", str(a.max_running)]
    a.side_words, a.side_slot, a.side_clamp = None, 0, None
    a.side_off_why = "this engine or model has no --side-context"


def check_engine_flags(words: list[str], known: set[str] | None, where: str) -> None:
    """ValueError naming the first flag (a word starting with `--`) the engine rejects; value words are not names
    (unchecked when the binary is unreadable)."""
    for word in words:
        if word in ("--gpu", "--gpu-mode", "--gpu-share"):
            raise ValueError(f"{where}: {word[2:]} is a server setting ({word}, or \"{word[2:]}\" in a model entry)")
        if known is not None and word.startswith("--") and word not in known:
            models = flag_table.facts(ENGINE_FLAGS[word[2:]]).get("models") if word[2:] in ENGINE_FLAGS else None
            if models:      # a flag of the table whose models this build left out (BASALT_MODELS)
                raise ValueError(f"{where}: {word} is for {', '.join(models)}, which this engine build left out")
            raise ValueError(f"{where}: {word} is not an engine flag")


INTEGER_RANGES = {"int": (-(1 << 31), (1 << 31) - 1), "i64": (-(1 << 63), (1 << 63) - 1)}
COUNT_LIMITS = {"i32": (1 << 31) - 1, "mib": ((1 << 63) - 1) // (1024 * 1024)}


def check_engine_values(group: list[str], where: str) -> None:
    """ValueError for an engine flag whose whole-number word the engine would refuse, worded as the engine words it;
    `group` is one [flag, value, ...] from engine_groups. A value below an int flag's minimum is accepted: the engine
    raises it to that minimum."""
    entry = ENGINE_FLAGS.get(group[0][2:]) if group and group[0].startswith("--") else None
    facts = flag_table.facts(entry) if entry else {}
    kind = facts.get("type")
    if kind not in ("int", "i64", "count") or len(group) != 2:
        return
    flag, text = group
    if re.fullmatch(r"-?[0-9]+", text) is None:
        ok = False
    else:
        number = int(text)
        if kind == "count":
            ok = 0 <= number <= COUNT_LIMITS.get(facts.get("limit"), (1 << 63) - 1)
        else:
            low, high = INTEGER_RANGES[kind]
            ok = low <= number <= high
    if not ok:
        reason = "needs a nonnegative integer within range" if kind == "count" else "needs an integer within range"
        raise ValueError(f"{where}: {flag} {reason}")


def engine_groups(words: list[str]) -> list[list[str]]:
    """`words` as [flag, value, ...] groups, each starting at a word that begins with `--`."""
    groups: list[list[str]] = []
    for word in words:
        if word.startswith("--") or not groups:
            groups.append([word])
        else:
            groups[-1].append(word)
    return groups


# flag -> the console's name; a -mib or -gib flag's unit follows its value
ENGINE_NAMES = {"max-context": "ctx", "pool-workers": "pool", "conversation-cache-disk-mib": "disk-cache",
                "conversation-cache-mib": "ram-cache", "vram-reserve-mib": "reserve"}
UNIT_SUFFIXES = {"-mib": "MiB", "-gib": "GiB"}


def engine_item(group: list[str]) -> str:
    """One engine flag with its values as `name=value`; a switch is its bare name."""
    flag, values = group[0][2:], group[1:]
    unit = next((u for suffix, u in UNIT_SUFFIXES.items() if flag.endswith(suffix) and len(values) == 1), "")
    name = ENGINE_NAMES.get(flag, flag[:-4] if unit else flag)
    return f"{name}={','.join(values)}{unit}" if values else name


def start_items(file_words: list[str], cli_words: list[str], grammar: tuple[bool, str] | None = None,
                debug: bool = False) -> list[str]:
    """The engine words from --config and the command line as key=value items for a model's startup line, a flag given
    twice shown once with the value that wins. `grammar` is (on, origin), None when left at its default. The
    conversation folder shows only with --debug."""
    groups = [g for g in engine_groups(file_words) + engine_groups(cli_words)
              if g[0] != "--adapter" or ",name=" not in g[-1]]      # an adapter entry has a line of its own
    last = {g[0]: i for i, g in enumerate(groups)}
    items = []
    for i, g in enumerate(groups):
        if last[g[0]] != i or (g[0] == "--conversation-cache-dir" and not debug):
            continue
        items.append(engine_item(g))
    if grammar is not None:
        items.append(f"grammar={'on' if grammar[0] else 'off'}")
    return items


def slots_text(slots: int, per_slot: int, kv_pool: str, requested: int | None = None) -> str:
    """The startup slot line: the slots and the context each one can reach (the KV pool) or holds (--kv-pool full)."""
    line = f"slots {slots} \u00d7 {'' if kv_pool == 'full' else 'up to '}{per_slot} ctx"
    if requested and requested > slots:
        line += f" (requested --max-running {requested}, check KV capacity with --kv-pool {kv_pool})"
    return line


def with_spec(items: list[str], spec) -> list[str]:
    """A model's items with `verify-window=N` the window the engine will run (its --gpu-plan answer) in place of the
    flag as given, and `requested-spec=M` when an explicit --spec differs from it: with prompt lookup the window is
    wider than --spec, so naming it `spec` read as a changed flag."""
    if not isinstance(spec, int):
        return items
    requested = next((x.split("=", 1)[1] for x in reversed(items) if x.startswith("spec=")), None)
    kept = [x for x in items if not x.startswith("spec=")] + [f"verify-window={spec}"]
    if not requested:
        return kept
    try:
        differs = int(requested) != spec
    except ValueError:
        differs = True
    return kept + [f"requested-spec={requested}"] if differs else kept


def shared_line(shared: list[str], sleeps: list) -> tuple[str, bool]:
    """The items every model shares, with the idle sleep when all of several models sleep after the same time; and
    whether it took the sleep (the models then do not say it each)."""
    s = {x or 0 for x in sleeps}
    sleep = len(sleeps) > 1 and len(s) == 1 and next(iter(s)) > 0
    return " ".join(shared + ([f"sleep={next(iter(s)):g}s"] if sleep else [])), sleep


def model_line(name: str, width: int, items: list[str]) -> str:
    """A model's startup line: its name padded to the column of the longest name, then its items."""
    return f"[server] {name:<{width}} {' '.join(items)}".rstrip()


def engine_line(file_words: list[str], cli_words: list[str],
                shared: tuple[int, int] | None = None, grammar: tuple[bool, str] | None = None) -> str:
    """The startup line listing the engine words from --config and the command line as key=value items, each origin's
    items followed by `(from config)` or `(from cli)`; with none it says `defaults`. `shared` is (total, slots)
    when --max-context was divided among the slots. `grammar` is (on, origin) with origin "config" or "cli", None when
    left at its default (no entry)."""
    groups = [(g, "config") for g in engine_groups(file_words)] + [(g, "cli") for g in engine_groups(cli_words)]
    last_ctx = max((i for i, (g, _) in enumerate(groups) if g[0] == "--max-context"), default=None)
    items: dict[str, list[str]] = {"config": [], "cli": []}
    for i, (g, src) in enumerate(groups):
        item = engine_item(g)
        if shared and i == last_ctx:
            item += f" ({shared[0]}/{shared[1]} slots)"
        items[src].append(item)
    if grammar is not None:
        items[grammar[1]].append(f"grammar={'on' if grammar[0] else 'off'}")
    shown = "  ".join(f"{' '.join(v)} (from {src})" for src, v in items.items() if v)
    return tagged("engine", shown or "defaults")


def _num(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return True
    return isinstance(v, float) and math.isfinite(v)


def _whole(v):
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return True
    return isinstance(v, float) and math.isfinite(v) and v.is_integer()


# the engine's penalty window holds at most this many tokens (src/program/serve/state.hpp, kPenaltyWindowCap)
PENALTY_WINDOW_MAX = 4096
# sampling key -> (converter, test, what is expected); the model file, the launch options and every request share it
SAMPLING_KEYS = {
    "temperature": (float, lambda v: _num(v) and v >= 0, "a number >= 0 (0 = greedy)"),
    "top_p": (float, lambda v: _num(v) and 0 < v <= 1, "0 < top_p <= 1"),
    "min_p": (float, lambda v: _num(v) and 0 <= v <= 1, "0 <= min_p <= 1"),
    "top_k": (int, lambda v: _whole(v) and v >= -1, "an integer >= -1 (0 or -1 = off: every token)"),
    "presence_penalty": (float, _num, "a number"),
    "frequency_penalty": (float, _num, "a number"),
    "repetition_penalty": (float, lambda v: _num(v) and v > 0, "a number > 0 (1 = off)"),
    "penalty_last_n": (int, lambda v: _whole(v) and 0 <= v <= PENALTY_WINDOW_MAX,
                       f"an integer 0..{PENALTY_WINDOW_MAX} (the engine's penalty window)"),
    "seed": (int, lambda v: _whole(v) and -2 ** 63 <= v < 2 ** 64, "an integer"),
    # the horde/koboldcpp samplers (koboldcpp's semantics, on the engine's narrow path: top_k 1..64)
    "tfs": (float, lambda v: _num(v) and 0 <= v <= 1, "a number 0..1 (0 or 1 = off)"),
    "typical": (float, lambda v: _num(v) and 0 <= v <= 1, "a number 0..1 (0 or 1 = off)"),
    "top_a": (float, lambda v: _num(v) and 0 <= v <= 1, "a number 0..1 (0 = off)"),
    "xtc_threshold": (float, lambda v: _num(v) and 0 <= v <= 0.5, "a number 0..0.5"),
    "xtc_probability": (float, lambda v: _num(v) and 0 <= v <= 1, "a number 0..1 (0 = off)"),
    "dynatemp_min": (float, lambda v: _num(v) and v >= 0, "a number >= 0"),
    "dynatemp_max": (float, lambda v: _num(v) and v >= 0, "a number >= 0"),
    "dynatemp_exponent": (float, lambda v: _num(v) and v >= 0, "a number >= 0"),
    "smoothing_factor": (float, lambda v: _num(v) and v >= 0, "a number >= 0 (0 = off)"),
    "smoothing_curve": (float, _num, "a number"),
    # per-phase sampling: the thinking block's temperature, `temperature` from the closing tag on
    "thinking_temperature": (float, lambda v: _num(v) and v >= 0,
                            "a number >= 0 (the thinking block's temperature; temperature applies after </think>)"),
}
# the samplers --more-samplers on lets a request set (off: a request that switches one on is refused); the value
# that switches each one on
MORE_SAMPLERS = {
    "tfs": lambda v: _num(v) and 0 < v < 1,
    "typical": lambda v: _num(v) and 0 < v < 1,
    "top_a": lambda v: _num(v) and v > 0,
    "xtc_probability": lambda v: _num(v) and v > 0,
    "dynatemp_min": None,             # on when dynatemp_min differs from dynatemp_max (checked_sampling_more)
    "smoothing_factor": lambda v: _num(v) and v > 0,
}


def more_samplers_on(req: dict) -> list[str]:
    """The MORE_SAMPLERS names the request (or a defaults dict) switches on, in MORE_SAMPLERS order; [] when none."""
    on = [k for k, ok in MORE_SAMPLERS.items() if ok is not None and ok(req.get(k))]
    lo, hi = req.get("dynatemp_min"), req.get("dynatemp_max")
    if _num(lo) and _num(hi) and float(lo) != float(hi) and "dynatemp_min" not in on:
        on.insert(list(MORE_SAMPLERS).index("dynatemp_min"), "dynatemp_min")
    return on


def checked_sampling(req: dict) -> None:
    """A request's sampling fields against SAMPLING_KEYS (the model file's rules): ValueError naming the first one out
    of range, so the request gets a 400 before streaming; a field left out or null takes the defaults.  A value is
    never changed: what passes reaches the engine as sent."""
    for key, (_, ok, expected) in SAMPLING_KEYS.items():
        value = req.get(key)
        if value is not None and not ok(value):
            raise ValueError(f"{key}: expected {expected}, not {value!r}")
    tc = req.get("think_close")
    if tc is not None and not valid_think_close(tc):
        raise ValueError(f"think_close: expected an integer -1..{THINK_CLOSE_MAX}, not {tc!r}")
    tcs = req.get("think_close_seq")
    if tcs is not None and not valid_think_close_seq(tcs):
        raise ValueError(f"think_close_seq: expected 1 to 4 comma-separated token ids 0..{THINK_CLOSE_MAX}, not {tcs!r}")
    rd = req.get("relaxed_drafting")
    if rd is not None and rd is not False and not (_num(rd) and 0 <= rd <= 1):
        raise ValueError(f"relaxed_drafting: expected false or a number 0..1, not {rd!r}")
    sf_mode = req.get("script_filter")
    if sf_mode is not None and sf_mode not in ("off", "auto", "ban-cjk", "ban-latin"):
        raise ValueError(f"script_filter: expected 'off', 'auto', 'ban-cjk' or 'ban-latin', not {sf_mode!r}")
    m = req.get("mirostat")
    if m is not None and _num(m) and m > 0:
        raise ValueError("mirostat: not supported (its state spans the reply, which the speculative windows "
                         "cannot follow); use top_k/top_p/min_p or the horde list filters")
    order = req.get("samplers_order")
    if order is not None:
        # koboldcpp's KCPP_SAMPLER_* enum (top_k=0, top_a=1, top_p=2, tfs=3, typ=4, temp=5, rep_pen=6) or names
        kcpp = ["top_k", "top_a", "top_p", "tfs", "typical", "temp", "rep_pen"]
        default = ["rep_pen", "top_k", "top_a", "tfs", "typical", "top_p", "temp"]
        names = None
        if isinstance(order, list) and all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 6 for v in order):
            names = [kcpp[v] for v in order]
        elif isinstance(order, list) and all(isinstance(v, str) for v in order):
            names = order
        if names != default:
            raise ValueError("samplers_order: only the default order (koboldcpp's [6,0,1,3,4,2,5] = "
                             "rep_pen,top_k,top_a,tfs,typical,top_p,temp) is supported; the engine's chain is fixed")
    if _num(req.get("rep_pen_slope")) and float(req["rep_pen_slope"]) not in (0.0, 1.0):
        print("[server] warning: rep_pen_slope is ignored (the engine's repetition penalty has no slope)",
              flush=True)


def sampling_defaults_from_config(cfg: dict) -> dict:
    """The model file's sampling defaults (its GGUF metadata's general.sampling.* keys, serve/engine/modelfile.py):
    defaults for fields a request omits (temperature, top_p, top_k, min_p,
    presence/repetition/frequency penalties, penalty_last_n, seed). Request fields win; a bad value refuses to
    start; unknown keys are named and ignored."""
    out = {}
    for key, value in (cfg.get("sampling") or {}).items():
        if value is None or (key == "top_k" and value == 0):   # 0: no top-k cut
            continue
        if key in SAMPLING_KEYS:
            convert, ok, expected = SAMPLING_KEYS[key]
            if not ok(value):
                raise SystemExit(f"[server] error: sampling.{key}={value!r}: expected {expected}")
            out[key] = convert(value)
        else:
            print(f"[server] warning: sampling.{key} is not a known key, ignored", flush=True)
    return out


def sampling_option(key: str):
    """argparse type for the launch option of one sampling key: the model file's check on the typed value."""
    convert, ok, expected = SAMPLING_KEYS[key]

    def parse(text: str):
        try:
            value = int(text) if convert is int else float(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"expected {expected}, not {text!r}") from None
        if not ok(value):
            raise argparse.ArgumentTypeError(f"expected {expected}, not {text!r}")
        return convert(value)
    return parse


SAMPLING_NAMES = {"temperature": "temp", "presence_penalty": "pres", "frequency_penalty": "freq",
                  "repetition_penalty": "rep", "thinking_temperature": "think_temp"}   # the console's short names
SAMPLING_OFF = {"min_p": 0, "presence_penalty": 0, "frequency_penalty": 0, "repetition_penalty": 1, "top_k": -1}


def unfiltered_penalty(defaults: dict) -> bool:
    return (defaults.get("repetition_penalty", 1) > 1 and defaults.get("penalty_last_n", 64) > 0
            and defaults.get("temperature", 1) > 0 and defaults.get("top_k", 0) <= 0
            and defaults.get("top_p", 1) == 1 and defaults.get("min_p", 0) == 0)


def sampling_items(effective: dict) -> list[str]:
    """The effective sampling defaults as items, leaving out those that change nothing."""
    return [f"{SAMPLING_NAMES.get(k, k)}={v}" for k, v in effective.items()
            if not (k in SAMPLING_OFF and v == SAMPLING_OFF[k]) and not (k == "top_k" and v == 0)]


def sampling_line(effective: dict, cli: set[str], config: set[str]) -> str:
    """The startup line for the effective sampling defaults, each marked with where it came from: the keys in
    `cli` were typed on the command line, those in `config` come from the config file; the rest are the model
    file's."""
    mark = lambda k: "(cli)" if k in cli else "(config)" if k in config else ""
    shown = " ".join(f"{SAMPLING_NAMES.get(k, k)}={v}{mark(k)}" for k, v in effective.items())
    return tagged("sampling", shown)


def vision_setting(text: str) -> str:
    """argparse type: one of the --vision modes."""
    try:
        return vision_mode(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def _allowed_host(text: str) -> str:
    """argparse type: a bare host name for --allowed-hosts."""
    try:
        return check_hostname(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def _allowed_origin(text: str) -> str:
    """argparse type: an origin (or `*`) for --allowed-origins."""
    try:
        return check_origin(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


KV_POOL_TOKENS = re.compile(r"[1-9][0-9]{0,11}[kKM]?")


def kv_pool_setting(text: str) -> str:
    """argparse type: on, full, or a count of tokens: a whole number, with k (x1000) or M (x1000000)."""
    t = text.strip()
    if t in ("on", "full") or KV_POOL_TOKENS.fullmatch(t):
        return t
    raise argparse.ArgumentTypeError(f"expected on, full or a count of tokens (300000, 300k, 1M; k is x1000, M is x1000000), not {text!r}")


def running_count(text: str) -> int | tuple[int, ...]:
    """argparse type: a whole number of request slots, 1..RUNNING_MAX; or, for `gpu-mode pool`, one such number per
    card in the order of `gpu` ("16,8"), returned as a tuple (parse_args turns it into `max_running_cards`)."""
    parts = [p.strip() for p in str(text).split(",")]
    counts = []
    for part in parts:
        try:
            n = int(part)
        except ValueError:
            raise argparse.ArgumentTypeError(f"expected a whole number 1..{RUNNING_MAX}, or one per pool card "
                                             f"(16,8), not {text!r}") from None
        if not 1 <= n <= RUNNING_MAX:
            raise argparse.ArgumentTypeError(f"expected 1..{RUNNING_MAX}, not {n}")
        counts.append(n)
    # one number stays a plain int, so every single-count path is untouched
    return counts[0] if len(counts) == 1 else tuple(counts)


def side_slot_tokens(text: str) -> int:
    """argparse type: the technical session's context in tokens, 0 (off) or SIDE_SLOT_MIN and up."""
    if str(text).strip().lower() in ("off", "no", "false"):
        return 0
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected 0 (off) or a whole number of tokens from {SIDE_SLOT_MIN}, not {text!r}") from None
    if n != 0 and not SIDE_SLOT_MIN <= n <= SIDE_SLOT_MAX:
        raise argparse.ArgumentTypeError(f"expected 0 (off) or a number of tokens from {SIDE_SLOT_MIN}, not {n}")
    return n


def budget_count(text: str) -> int:
    """argparse type: a token count, a whole number >= 0 (0: none)."""
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number >= 0, not {text!r}") from None
    if n < 0:
        raise argparse.ArgumentTypeError(f"expected a whole number >= 0, not {n}")
    return n


def answer_room(text: str) -> str | int:
    """argparse type: auto, or a whole number of tokens >= 0 (0: none)."""
    if text == "auto":
        return text
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected auto or a whole number of tokens >= 0, not {text!r}") from None
    if n < 0:
        raise argparse.ArgumentTypeError(f"expected auto or a whole number of tokens >= 0, not {n}")
    return n


def cost_rate(text: str) -> float:
    """argparse type: a per-million-token price in USD, a finite number >= 0."""
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a non-negative number, not {text!r}") from None
    if not math.isfinite(v) or v < 0:
        raise argparse.ArgumentTypeError(f"expected a non-negative number, not {text!r}")
    return v


def video_tokens(text: str) -> int:
    """argparse type: a video's token budget, a whole number from 64 to 262144."""
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected a whole number from 64 to 262144, not {text!r}") from None
    if not 64 <= n <= 262144:
        raise argparse.ArgumentTypeError(f"expected a whole number from 64 to 262144, not {n}")
    return n


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 allow_abbrev=False)
    ap.add_argument("--mock-engine", action="store_true",
                    help="run a scripted engine instead of the model, for clients and tests (no --model needed)")
    ap.add_argument("--model", help="the .basalt model file: the engine, tokenizer, sampling and vision come from it")
    ap.add_argument("--engine-bin", help=argparse.SUPPRESS)      # set by `basalt serve`
    ap.add_argument("--alias", help="the model name the API reports (default: the name stored in the model file)")
    ap.add_argument("--session-headers", default="", metavar="NAMES",
                    help="comma-separated HTTP header names prepended to the session-id lookup order")
    ap.add_argument("--max-running", type=running_count, metavar="N",
                    help="the most requests that run at once, "
                         f"1..{RUNNING_MAX} (default 1); the rest queue and are admitted as the pool has room, beside one "
                         "conversation of the whole --max-context that the pool always holds. The batch windows are sized "
                         "for N at start, so more costs more memory. With --kv-pool full: the slots, each with the whole "
                         "context's cache held from start. A model of one slot refuses it")
    ap.add_argument("--kv-pool", type=kv_pool_setting, default="on", metavar="on|full|N",
                    help="back every slot's KV cells from one pool (for a model that has one), each slot reaching the "
                         "whole --max-context. on (default): the pool grows as conversations grow and shrinks as they end. "
                         "N (a count of tokens: 300000, 300k or 1M; k is x1000, M is x1000000): the KV of N tokens is "
                         "allocated at start and held, a floor; above it the pool grows and shrinks as with on, never below "
                         "N. full: the floor is --max-running x --max-context, all allocated at start and never trimmed. "
                         "A start whose floor does not fit is refused with the largest N that does")
    ap.add_argument("--side-slot", nargs="?", const=SIDE_SLOT_DEFAULT, default=None, type=side_slot_tokens, metavar="TOKENS",
                    help="the technical session's slot (0 = off); an engine without a side slot runs its calls as ordinary requests")
    ap.add_argument("--config", metavar="FILE",
                    help="a JSON file {\"server\": {...}, \"engine\": {...}, \"models\": [{\"model\": FILE, ...}]}: settings "
                         "named without the dashes. \"server\" holds what the server shares, \"engine\" what applies to "
                         "every model that takes it, a model entry that model's own; a list gives a flag several "
                         "values; the command line wins over it, for every model")
    ap.add_argument("--vision", nargs="?", const="", default="off", type=vision_setting, metavar="MODE|GPU",
                    help="image input: off (default), dynamic (inside the engine: it borrows expert-cache slots "
                         "on the main GPU while it reads an image, no standing VRAM), cpu (no VRAM, slow) or a "
                         "GPU number, as nvidia-smi numbers them: the encoder sidecar, always on that card")
    ap.add_argument("--vision-hold", default="keep", choices=("keep", "release"),
                    help="with --vision dynamic: keep (the projector's weights stay in RAM, the first image is quick) or release (they "
                         "are freed after each batch of images and read from the file at the next: the RAM and commit they held "
                         "are free in between)")
    ap.add_argument("--vision-projector", default="auto", metavar="auto|embedded|FILE",
                    help="the vision projector image input reads with: auto (the model file's own when the encoder reads it, else a "
                         "projector found in the models folders), embedded (the model file's own) or the path of a projector GGUF; "
                         "one with F16 tensors is rewritten at the load")
    ap.add_argument("--vision-exe", metavar="PATH",
                    help="custom path to the basalt-vision executable for a sidecar --vision (cpu or a GPU number); "
                         "default: basalt-vision beside the engine binary")
    ap.add_argument("--media-cache", action="store_true", default=False,
                    help="reuse in-memory image embeddings with --vision dynamic when the engine supports it")
    ap.add_argument("--vision-cache-mib", type=int, default=1024, metavar="MIB",
                    help="server cache for encoded images and videos in MiB per vision encoder (default 1024, 0 disables retention)")
    ap.add_argument("--host", default="127.0.0.1",
                    help="the address to listen on: 127.0.0.1 = this PC only (the default), 0.0.0.0 = also other "
                         "devices on your network (give --api-key)")
    ap.add_argument("--script", action="append",
                    help="the mock engine's answer (default: a short greeting); given more than once, requests get "
                         "them in turn and the last one repeats")
    ap.add_argument("--port", type=int, default=7232, help="the port to listen on (default 7232)")
    ap.add_argument("--engine-port", type=int, default=None,
                    help="the port of the model alone: the /v1 interfaces straight to the loaded model, without the agent "
                         "or the routing to providers (default 7233, none with --mock-engine; 0: none)")
    ap.add_argument("--gpu", help="the GPUs to use, as nvidia-smi numbers them: a number (0), a list whose first is the main "
                                  "card (0,1), or all (default: GPU 0 alone)")
    ap.add_argument("--gpu-mode", help="what the GPUs do together, required with two or more: peer (the main card runs every "
                                       "layer, the others help), split (the layers are divided), tensor or pool (one replica per GPU)")
    ap.add_argument("--gpu-share", help="the cards' relative shares, one positive number per card in the order of --gpu "
                                        "(3,1); default: by the mode")
    ap.add_argument("--tokenizer", default=str(ROOT / "pack/full/tokenizer"),
                    help="tokenizer directory for the mock engine (a byte tokenizer if absent)")
    ap.add_argument("--open", action="store_true", help="open the local page in the browser once the model is ready")
    ap.add_argument("--fit-max-tokens", action=argparse.BooleanOptionalAction, default=True,
                    help="clamp max_tokens to the remaining context instead of rejecting the request with 400 "
                         "(on by default); --no-fit-max-tokens rejects it")
    ap.add_argument("--grammar", action=argparse.BooleanOptionalAction, default=GRAMMAR_DEFAULT,
                    help="hold every tool call and JSON response format to a grammar in the engine (on by default; a request "
                         "with strict: true gets it either way); --no-grammar turns it off")
    ap.add_argument("--more-samplers", choices=("on", "off"), default=None,
                    help="on: a request may set tfs, typical, top_a, xtc, dynatemp and smoothing (they need top_k 1..64); "
                         "off (the default) such a request gets a 400. Command line only")
    ap.add_argument("--gbnf-grammar", choices=("on", "off"), default=None,
                    help="on: a request on any generation API may hold its text to its own `grammar` (GBNF text) or "
                         "`grammar_schema` (a JSON schema); off (the default) such a request gets a 400. The chat APIs' "
                         "grammar for tools and response formats is --grammar's either way. Command line only")
    ap.add_argument("--api-key", default="",
                    help="require this key on /v1/* (Authorization: Bearer ... or x-api-key); command line only, "
                         "not allowed in a --config file")
    ap.add_argument("--control-secret", action="store_true",
                    help="require a secret, written to the data folder at start, on the changes made through /api/* and on "
                         "/api/control/*; the page receives it as a cookie (default off: those routes check only that the "
                         "request comes from this PC)")
    ap.add_argument("--control-secret-value", default="", metavar="TEXT",
                    help="with --control-secret, use this text as the secret instead of a random one made at each start; it is "
                         "saved in the --config file by the Loader, and written to the data folder like the random one")
    ap.add_argument("--allowed-hosts", action="append", type=_allowed_host, metavar="NAME",
                    help="a host name (besides IP addresses, localhost and this PC's own name) by which browsers may reach the server, "
                         "such as the Tailscale MagicDNS name; give it once per name (a list in the --config file)")
    ap.add_argument("--no-web", action="store_true",
                    help="serve only the API: no web page, no /web/ files, no fonts (a harness that the desktop app, the phone app or other programs use); "
                         "`no-web: true` in the --config file")
    ap.add_argument("--remote-admin", action="store_true",
                    help="a client that sends the server key may also do what only this PC could (providers, settings, knowledge archives, the vault), from the page or the app; "
                         "off unless asked, and it needs a key; `remote-admin: true` in the --config file")
    ap.add_argument("--public-name", type=_allowed_host, metavar="NAME",
                    help="the name this server is reached by from outside (a domain, behind a reverse proxy, or a MagicDNS name): it is allowed as a Host "
                         "name, as if it were also given to --allowed-hosts")
    ap.add_argument("--allowed-origins", action="append", type=_allowed_origin, metavar="ORIGIN",
                    help="a page origin such as http://localhost:3000 that may use this server from a browser; give it once per origin "
                         "(a list in the --config file). '*' turns the Origin rule off: a page of any website could then call "
                         "this PC's server")
    ap.add_argument("--api-key-file", default="", metavar="FILE",
                    help="read that key from the first line of FILE, which keeps it out of the process list; command "
                         "line only")
    ap.add_argument("--max-payload-mib", type=int, default=256, metavar="MIB",
                    help="the largest request body the server reads, in MiB; a bigger one gets a 413 (default 256)")
    ap.add_argument("--debug", action="store_true",
                    help="log one line per request and the raw model text after each reply, and the engine's decode-gap warnings (--gap-warnings)")
    ap.add_argument("--request-lines", action="store_true",
                    help="echo the engine's per-request summary on stdout, for a supervisor that only sees this output")
    ap.add_argument("--lazy", action="store_true", help="start the API unloaded; load on first request; a sidecar image encoder is dropped, --vision dynamic stays")
    ap.add_argument("--listen-first", action="store_true",
                    help="answer HTTP (web UI, /metrics, /api/logs) at once and load the model behind it; requests "
                         "wait for the load, the Monitor shows Loading")
    ap.add_argument("--standby", action="store_true",
                    help="answer HTTP (web UI, Loader) without starting the engine, even without a model: the Loader's "
                         "Load starts it; requests are refused until then")
    ap.add_argument("--no-load-at-start", action="store_true",
                    help="with --standby: the Machine Default does not load at start, even with the chat on this engine; "
                         "the first prompt to the engine still loads it")
    ap.add_argument("--relaunch-on-model-change", action="store_true",
                    help=f"when the Loader loads another model, save it and end with exit code {RELAUNCH_EXIT_CODE} so "
                         "the program that started the server starts it again with that model (the desktop app and "
                         "Avvia-TaDaMoo.ps1 do)")
    ap.add_argument("--idle-unload", type=float, default=None, metavar="SECONDS",
                    help="unload the model after this many seconds without requests; the next request loads it again")
    ap.add_argument("--model-cache-mib", type=int, default=0, metavar="MIB",
                    help="park a model the router switches away from in RAM, up to this many MiB across all parked "
                         "models (least recently used out first), so switching back is a RAM copy and not a load from the "
                         "SSD; 0 = off (Linux; the driver suspends the engine's GPU state)")
    ap.add_argument("--idle-sleep", type=float, default=None, metavar="SECONDS",
                    help="put the model to sleep after this many seconds without requests: its VRAM is freed, its RAM "
                         "copy, conversations and learned expert placement stay, and the next request wakes it in a few "
                         "seconds (Linux; the driver suspends the engine's GPU state)")
    for key, text in (
            ("temperature", "0 = greedy; higher is more random"),
            ("top-p", "nucleus cutoff, 0 < value <= 1 (1 = off)"),
            ("top-k", "keep the K likeliest tokens (0 = off: every token)"),
            ("min-p", "drop tokens less likely than this times the likeliest, 0..1 (0 = off)"),
            ("presence-penalty", "flat penalty on a token seen in the window"),
            ("frequency-penalty", "penalty growing with how often a token was seen"),
            ("repetition-penalty", "multiplicative penalty on seen tokens, > 0 (1 = off)"),
            ("penalty-last-n", "the window the penalties look back over, in tokens (at most 4096)"),
            ("seed", "fix the random draw, an integer"),
            ("tfs", "tail-free cutoff 0..1 (0 or 1 = off)"),
            ("typical", "locally typical cutoff 0..1 (0 or 1 = off)"),
            ("top-a", "keep p >= top_a * p_max^2, 0..1 (0 = off)"),
            ("xtc-threshold", "xtc's drop threshold 0..0.5"),
            ("xtc-probability", "xtc's drop chance 0..1 (0 = off)"),
            ("dynatemp-min", "dynamic temperature floor >= 0 (off when = dynatemp-max)"),
            ("dynatemp-max", "dynamic temperature ceiling >= 0"),
            ("dynatemp-exponent", "dynamic temperature entropy exponent >= 0"),
            ("smoothing-factor", "koboldcpp smoothing strength >= 0 (0 = off)"),
            ("smoothing-curve", "koboldcpp smoothing curve (a number)"),
            ("thinking-temperature", "the thinking block's temperature; temperature applies after </think>")):
        ap.add_argument(f"--{key}", type=sampling_option(key.replace("-", "_")), metavar="N", default=None,
                        help=f"default {key.replace('-', '_')} for requests that leave it out, over the model file's: {text}")
    ap.add_argument("--min-free-vram-mib", type=int, default=None,
                    help="load an unloaded model only when this much VRAM is free, else answer 503")
    ap.add_argument("--request-log", choices=("on", "off"), default="on",
                    help="keep every request's prompt, reasoning, answer, tries and timings in memory for the web "
                         "page's LOGS tab (default on; in a config file: true or false). Never written to disk "
                         "unless you save it from the page")
    ap.add_argument("--request-log-mib", type=float, default=32.0, metavar="MIB",
                    help="memory the request log may use (default 32); the oldest entries are dropped beyond it")
    ap.add_argument("--reasoning-effort", type=str.lower, choices=("none", "low", "medium", "high", "xhigh", "max"),
                    default="medium", help="default reasoning effort for requests that name none (no effort, "
                                           "thinking switch or budget); default medium")
    ap.add_argument("--reasoning-wrap-up", choices=("model", "bare"), default="model",
                    help="how a thinking budget closes: model uses the model's wrap-up (default), bare writes only its close")
    ap.add_argument("--thinking-loop-tokens", type=budget_count, default=0, metavar="N",
                    help="end the thinking and let the model answer when it repeats one token this many times in a "
                         "row inside the thinking (default 0 = never; the thinking is never cut otherwise)")
    ap.add_argument("--thinking-max-codeblocks", type=budget_count, default=0, metavar="N",
                    help="end the thinking and let the model answer once it completes N fenced code blocks inside the "
                         "thinking (0 = off; e.g. 6-8 stops runaway draft-rewrite loops)")
    ap.add_argument("--force-call-on-reopen", action="store_true", default=False,
                    help="for models that think in blocks: when tools are offered and the model opens a second thinking "
                         "block before saying anything or calling a tool, close it and force a call, as tool_choice "
                         "required would (default: the model decides)")
    ap.add_argument("--video-max-tokens", type=video_tokens, default=None, metavar="N",
                    help=f"the most image tokens one video may take over all its frames (default: the model's own "
                         f"budget, else {VIDEO_MAX_TOKENS}): "
                         "frames are sampled at 2 a second (4 to 768; a request's video part may ask fps and "
                         "max_frames) and scaled down together to fit")
    ap.add_argument("--answer-room", type=answer_room, default=0, metavar="auto|N",
                    help="output tokens kept for closing the thinking and the answer: 0 (the default: none), auto (a quarter of "
                         "the cap, at least 512, at most half) or a whole number of tokens, which cuts a long thinking short; "
                         "an explicit request budget of 0 opts out")
    ap.add_argument("--thinking-passage-loop-tokens", type=budget_count, default=30, metavar="N",
                    help="end the thinking, at the first copy, when it writes the same passage of this many tokens again and again (0 = never); "
                         "a loop is --thinking-passage-loop-times copies within --thinking-passage-loop-window tokens. The copies are left out of what the answer reads")
    ap.add_argument("--thinking-passage-loop-times", type=budget_count, default=5, metavar="N", help="copies of a passage in the thinking that make a loop")
    ap.add_argument("--thinking-passage-loop-window", type=budget_count, default=3000, metavar="N", help="tokens of the thinking a loop is looked for in")
    ap.add_argument("--passage-loop-tokens", type=budget_count, default=12, metavar="N",
                    help="end an answer that writes the same passage of this many tokens again and again (0 = never); "
                         "a passage counts as a loop at --passage-loop-times repeats within --passage-loop-window tokens")
    ap.add_argument("--passage-loop-times", type=budget_count, default=4, metavar="N", help="repeats of a passage that make a loop")
    ap.add_argument("--passage-loop-window", type=budget_count, default=2000, metavar="N", help="tokens a loop is looked for in")
    ap.add_argument("--totals-file", default="", metavar="PATH",
                    help="file for persistent token counts (default: <config>.totals.json next to the config, and with several "
                         "models <config>.totals.<model>.json, the name lowercased with spaces dropped; "
                         "'none' disables)")
    ap.add_argument("--log-colors", choices=("auto", "on", "off"), metavar="MODE",
                    help="console log colors: auto (terminal only), on (always), or off (never); overrides BASALT_LOG_COLORS (default auto)")
    ap.add_argument("--listen-fd", type=int, metavar="FD",
                    help="serve on the listening socket already open on this file descriptor (systemd socket activation), "
                         "instead of binding --host and --port")
    ap.add_argument("--terse", action="store_true", default=False,
                    help="append the Qwen Sharp terse block to the prompt of a request that sets no chat_template_kwargs.terse (Qwen4)")
    ap.add_argument("--max-loaded-models", type=int, default=1, metavar="N",
                    help='the most models loaded at once (default 1): a request for a loaded model runs at once, one for another loads it, first ending the models on its cards and, with the count full, the least recently used idle one; two models never share a card')
    ap.add_argument("--max-queue", type=int, default=0, metavar="N",
                    help="the most requests waiting for their model's turn; one more gets a 429 with Retry-After (0 = no limit, the default)")
    ap.add_argument("--queue-timeout", type=float, default=0.0, metavar="SECONDS",
                    help="the longest a request waits for its model's turn; then it gets a 503 with Retry-After (0 = no limit, the default)")
    ap.add_argument("--pool-spread", action="store_true", default=False,
                    help='in GPU pool mode, route requests without a session ID by load first (a replica with room and no prompt read first) and shared prompt prefix second (off by default); sessions keep their affinity')
    ap.add_argument("--health-loading", choices=("200", "503"), default="200",
                    help="GET /health while a model loads (the start-up load, a swap, a wake): 200 (the default) answers 200 with "
                         "\"loaded\": false and the load's percent, as the web page reads; 503 answers 503 with the same fields "
                         "plus \"progress\" (0..1), \"message\" and a Retry-After, for a proxy in front that takes any 200 as ready")
    ap.add_argument("--totals-reset", action="store_true",
                    help="reset the persistent counters: move the current file to .prev.json and start fresh")
    ap.add_argument("--cost-in", type=cost_rate, default=0, metavar="USD",
                    help="price per million input tokens in US dollars (default 0)")
    ap.add_argument("--cost-out", type=cost_rate, default=0, metavar="USD",
                    help="price per million output tokens in US dollars (default 0)")
    ap.add_argument("--cost-cache-write", type=cost_rate, default=None, metavar="USD",
                    help="price per million new (cache-write) input tokens (default: same as --cost-in)")
    ap.add_argument("--cost-cache-hit", type=cost_rate, default=None, metavar="USD",
                    help="price per million reused (cache-hit) input tokens (default: same as --cost-in)")
    return ap


def bench_args(path: str, engine_bin: str) -> list[str]:
    """Engine arguments for a benchmark. Server options and request settings stay with the server."""
    settings = model_settings(build_parser(), ["--config", path])
    if len(settings) != 1:
        raise ValueError("basalt-bench needs exactly one model in the config file")
    args, _, words, _ = settings[0]
    known = engine_flags_of(engine_bin)
    if known is None:
        raise ValueError(f"cannot run {engine_bin} --list-flags")
    check_engine_flags(words, known, "engine")
    out = ["--model", args.model]
    for flag, value in (("--gpu", args.gpu), ("--gpu-mode", args.gpu_mode), ("--gpu-share", args.gpu_share)):
        if value is not None:
            out += [flag, value]
    # (an adapter entry is another model name of the server's: the benchmark runs the model entry)
    out += [w for group in engine_groups(words) if group[0] != "--adapter" or ",name=" not in group[-1] for w in group]
    if any(not word or "\0" in word for word in out):
        raise ValueError("empty argument or NUL in an engine argument")
    return out


if __name__ == "__main__":
    try:
        words = bench_args(*sys.argv[1:])
    except ValueError as e:
        raise SystemExit(str(e)) from None
    # Preserve spaces and newlines in paths. An empty final word marks a complete reply.
    sys.stdout.buffer.write(("\0".join(words) + "\0\0").encode("utf-8"))
