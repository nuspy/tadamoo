"""What a mod draws: a pane it opens and a band above the prompt, as trees of elements the page draws; a value kept in an atom redraws what reads it; a pressed element runs its handler in the mod.
Real Node, the bridge, JSX built by esbuild."""
import textwrap
import time
from pathlib import Path

import pytest

from tadamoo.mods import host as mh
from tadamoo.mods import transpile
from tadamoo.mods.bridge import ModBridge

pytestmark = pytest.mark.skipif(mh.node_path() is None or transpile.esbuild_path() is None, reason="no Node or no esbuild here")

COUNTER = """
import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'

const count = atom({ plugin: 'counter', key: 'count' } as const, 0)

export const register: Register = on => {
  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'counter', description: 'opens the counter' })
    void $.ui.open({ id: 'counter', title: 'Counter' })
    return next(e)
  })
  on('ui.render', { component: 'Pane', requestId: 'counter' }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const n = await read($, count)
    return (
      <Box flexDirection="column">
        <Text bold>Count: {n}</Text>
        <Button key="more" onPress={() => update($, count, v => v + 1)}>More</Button>
      </Box>
    )
  })
  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const { Text } = $.ui.resolve(e)
    const n = await read($, count)
    return n > 1 ? <Text dimColor>counted {n}</Text> : next(e)
  })
}
"""


def wait_for(cond, seconds=6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_a_pane_is_drawn_a_press_runs_the_handler_and_the_value_redraws_what_reads_it(tmp_path):
    folder = tmp_path / "mods" / "counter"
    (folder / "hooks").mkdir(parents=True)
    (folder / "hooks" / "register.tsx").write_text(textwrap.dedent(COUNTER).lstrip("\n"), encoding="utf-8")
    events = []
    bridge = ModBridge(str(tmp_path), "s1", events.append, build_dir=str(tmp_path / "build"))
    try:
        report = bridge.load([{"id": "counter", "name": "counter", "version": "1", "dir": str(folder), "entry": str(folder / "hooks" / "register.tsx"), "options": {}}])
        assert report[0]["loaded"], report[0].get("error")
        bridge.session_start()
        assert wait_for(lambda: "pane:counter" in bridge.trees)
        tree = bridge.trees["pane:counter"]["tree"]
        assert tree["component"] == "Box" and bridge.trees["pane:counter"]["title"] == "Counter"
        assert tree["children"][0] == {"component": "Text", "props": {"bold": True}, "children": ["Count: ", 0]}
        button = tree["children"][1]
        assert button["component"] == "Button" and button["props"]["onPress"] == {"$handler": "h1"} and button["children"] == ["More"]
        assert "band" not in bridge.trees                                              # nothing to show above the prompt yet
        assert bridge.press("h1") and bridge.press("h1")                               # pressed twice
        assert wait_for(lambda: bridge.trees["pane:counter"]["tree"]["children"][0]["children"] == ["Count: ", 2])
        assert wait_for(lambda: bridge.trees.get("band", {}).get("tree", {}).get("children") == ["counted ", 2])      # the band reads it too
        assert bridge.commands == {"counter": "opens the counter"}
        assert any(e["event"] == "mod_tree" and e["slot"] == "band" for e in events)
        bridge.redraw()
        assert sum(1 for e in events if e["event"] == "mod_tree" and e["slot"] == "pane:counter") >= 3         # a page that opens later is told again
        assert bridge.press("nothing") is False
    finally:
        bridge.close()
