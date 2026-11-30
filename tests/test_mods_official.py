"""The mods Anthropic ships with Claude Code, used as test material only: a copy kept outside the repository (TADAMOO_MOD_FIXTURES, else D:/tmp/ccmods) is loaded by the host.
Skipped where the copy is not."""
import json
import os
from pathlib import Path

import pytest

from tadamoo.mods import host as mh

FIXTURES = Path(os.environ.get("TADAMOO_MOD_FIXTURES", "D:/tmp/ccmods"))
pytestmark = pytest.mark.skipif(mh.node_path() is None or not FIXTURES.is_dir(), reason="no Node, or no copy of the official mods")
LOADS = {"agents-md": 4, "privacy": 2, "hipaa-default": 4, "sec-default": 49, "telemetry": 6, "diff": None, "easel": None}       # the hooks each registers


def spec(name):
    folder = FIXTURES / name
    manifest = json.loads((folder / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    entry = folder / "hooks" / json.loads((folder / "hooks" / "hooks.json").read_text(encoding="utf-8"))["modules"][0]
    return {"id": name, "name": manifest.get("name", name), "version": manifest.get("version", "0"), "dir": str(folder), "entry": str(entry.resolve()), "options": {}}


@pytest.mark.parametrize("name", sorted(LOADS))
def test_an_official_mod_loads_and_registers_hooks(name):
    host = mh.ModHost(lambda event, payload: {})
    try:
        report = host.load([spec(name)])[0]
        assert report["loaded"], report.get("error")
        assert LOADS[name] is None or len(report["hooks"]) == LOADS[name]
    finally:
        host.close()


