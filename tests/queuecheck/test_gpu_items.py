"""The GPU and model items of the queue (gpu_items.py): the runner that executes them one after the other (QUEUE_GPU=1, only when the GPU is free and the owner asks) and the CPU test that
checks, with no model and no GPU, that every command is well formed: its module imports and its flags are accepted by its own parser.

    QUEUE_GPU=1 QUEUE_OPEN_REVIEW=1 python -m pytest tests/queuecheck/test_gpu_items.py -m gpu -p no:cacheprovider
    QUEUE_GPU=1 python -m pytest tests/queuecheck/test_gpu_items.py -m gpu -k "daytime-03 or daytime-04"

Environment: QUEUE_ENDPOINT (a running server, default http://127.0.0.1:7232), QUEUE_MODEL and QUEUE_ENGINE (a .basalt file and the engine binary: for the items that start an engine of
their own on a free port, with their own data folder; the owner's server is never touched), QUEUE_IQ3S_PACK (the LoRA item)."""
from __future__ import annotations

import argparse
import importlib
import os
import runpy
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

from queuecheck.gpu_items import BY_ID, ITEMS, VERDICTS, Item
from queuecheck.harness import ROOT, WORK, free_port

ENDPOINT = os.environ.get("QUEUE_ENDPOINT", "http://127.0.0.1:7232")


def power_limit() -> str:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=power.limit", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=20).stdout.split()[0]
        return str(round(float(out)))
    except Exception:                                                                    # noqa: BLE001 - an unknown limit is said as such, not guessed
        return "unknown"


class OwnServer:
    """A server with its own engine on a free port and its own data folder, for the items that need particular engine flags."""

    def __init__(self, flags, data: Path):
        self.port = free_port()
        engine = os.environ.get("QUEUE_ENGINE", str(ROOT / "bin" / "basalt.exe"))
        env = {**os.environ, "TADAMOO_DATA": str(data / "data"), "TADAMOO_CACHE": str(data / "cache")}
        data.mkdir(parents=True, exist_ok=True)
        self.log = open(data / "server.log", "w")
        self.proc = subprocess.Popen([sys.executable, "-m", "serve.server", "--model", os.environ["QUEUE_MODEL"], "--engine-bin", engine, "--port", str(self.port), *flags],
                                     cwd=str(ROOT), env=env, stdout=self.log, stderr=self.log)

    def wait_loaded(self, seconds: int = 1800) -> None:
        import json
        end = time.time() + seconds
        while time.time() < end:
            if self.proc.poll() is not None:
                raise RuntimeError("the server exited: see server.log")
            try:
                if json.load(urllib.request.urlopen(f"http://127.0.0.1:{self.port}/v1/status", timeout=5)).get("loaded"):
                    return
            except (OSError, ValueError):
                pass
            time.sleep(5)
        raise RuntimeError("the model did not load in time")

    def close(self) -> None:
        self.proc.terminate()
        try:
            self.proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.close()


def fill(argv, values):
    return [a.format(**values) if "{" in a else a for a in argv]


STAMP = time.strftime("%Y%m%d-%H%M%S")


@pytest.mark.gpu
@pytest.mark.parametrize("item", ITEMS, ids=[i.id for i in ITEMS])
def test_item(item: Item, review):
    missing = [n for n in item.needs if not os.environ.get(n)] + ([] if not item.own_server else [n for n in ("QUEUE_MODEL",) if not os.environ.get(n)])
    if missing:
        pytest.skip("needs " + ", ".join(missing))
    out = WORK / "gpu" / STAMP / item.id
    (out / "ws").mkdir(parents=True, exist_ok=True)
    server = None
    values = {"py": sys.executable, "out": str(out), "ws": str(out / "ws"), "endpoint": ENDPOINT, "power": power_limit(), "model": os.environ.get("QUEUE_MODEL", ""),
              "engine": os.environ.get("QUEUE_ENGINE", str(ROOT / "bin" / "basalt.exe")), "iq3s_pack": os.environ.get("QUEUE_IQ3S_PACK", ""), "port": 0,
              "quality_ref": os.environ.get("QUEUE_QUALITY_REF", ""), "submitter": os.environ.get("QUEUE_SUBMITTER", ""), "bfcl_dir": os.environ.get("QUEUE_BFCL_DIR", ""),
              "terminal_bench_dir": os.environ.get("QUEUE_TERMINAL_BENCH_DIR", ""), "swebench_dir": os.environ.get("QUEUE_SWEBENCH_DIR", "")}
    try:
        if item.own_server is not None:
            server = OwnServer(item.own_server, out / "server")
            values["port"] = server.port
            values["endpoint"] = f"http://127.0.0.1:{server.port}"
            server.wait_loaded()
        argv = fill(item.argv, values)
        t0 = time.time()
        run = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True, timeout=item.timeout, env={**os.environ, "LIVE_ENDPOINT": values["endpoint"], "PYTHONIOENCODING": "utf-8"})
        log = (run.stdout or "") + "\n" + (run.stderr or "")
        (out / "log.txt").write_text(log, encoding="utf-8")
        ok, detail, numbers, text = VERDICTS[item.verdict](item, out, run.returncode, log)
        numbers = {"GPU power limit (W)": values["power"], "seconds": round(time.time() - t0), **numbers}
        review.add(item.id, item.title, did=item.did + " Comando: " + " ".join(argv), check=item.check, ok=ok, detail=detail, text=text, numbers=numbers,
                   files=[out / f for f in item.files if (out / f).exists()] + [p for p in (out / "report.md",) if p.exists()])
        assert ok is not False, detail
    finally:
        if server:
            server.close()


# ---- the CPU check: every command is well formed ------------------------------------------------------------------------------------------------------------------------------
class _Parsed(Exception):
    pass


def check_parses(argv):
    """Runs the command's own argument parser on its flags and stops right after it: a wrong flag or a missing module fails here."""
    values = {"py": "py", "out": "/o", "ws": "/w", "endpoint": "http://127.0.0.1:1", "power": "450", "model": "m.basalt", "engine": "bin/basalt.exe", "iq3s_pack": "p.basalt", "port": 1,
              "quality_ref": "q", "submitter": "s", "bfcl_dir": "b", "terminal_bench_dir": "t", "swebench_dir": "w"}
    if argv[0] != "{py}":                                                                # an engine program: it must be there; its own flags are the engine's business
        return None if (ROOT / argv[0]).exists() else f"{argv[0]} is not built"
    args = fill(argv[1:], values)
    original = argparse.ArgumentParser.parse_args

    def parse(self, a=None, namespace=None):
        original(self, a, namespace)
        raise _Parsed()

    argparse.ArgumentParser.parse_args = parse
    old_argv = sys.argv
    try:
        if args[0] == "-m":
            name, rest = args[1], args[2:]
            if name == "pytest":
                return None if (ROOT / rest[0]).exists() else f"{rest[0]} does not exist"
            if name == "tadamoo":
                from tadamoo import headless
                headless.parse_args(rest)
            else:
                try:
                    mod = importlib.import_module(name + ".__main__")
                except ModuleNotFoundError:
                    mod = importlib.import_module(name)
                mod.main(rest)
        else:
            sys.argv = [args[0], *args[1:]]
            runpy.run_path(str(ROOT / args[0]), run_name="__main__")
    except _Parsed:
        return None
    except SystemExit as e:
        return f"the parser refused the flags (exit {e.code})"
    finally:
        argparse.ArgumentParser.parse_args = original
        sys.argv = old_argv
    return "the parser was never reached"


@pytest.mark.parametrize("item", ITEMS, ids=[i.id for i in ITEMS])
def test_manifest_item_is_well_formed(item: Item, capsys):
    assert item.verdict in VERDICTS and item.did and item.check
    assert check_parses(item.argv) is None, capsys.readouterr().err[-400:]


def test_manifest_ids_are_unique():
    assert len(BY_ID) == len(ITEMS)
