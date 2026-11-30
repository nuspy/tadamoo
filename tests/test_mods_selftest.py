"""The self-check mod runs every call and event this program says it answers, and a claim of support cannot be added without a probe for it."""
import pytest

from tadamoo.mods import compat, selftest
from tadamoo.mods import host as mh
from tadamoo.mods import transpile

pytestmark = pytest.mark.skipif(mh.node_path() is None, reason="no Node here")


def test_everything_compat_lists_is_tried_by_the_self_check():
    assert (compat.EVENTS | compat.CALLS) <= selftest.PROBED


def test_everything_the_self_check_tries_works():
    results = selftest.run()
    failed = [r for r in results if not r["ok"]]
    assert not failed, failed
    tried = {r["name"] for r in results}
    for name in compat.CALLS - {"ui.open", "ui.render", "command.register"}:           # these three are tried by checks of their own
        assert f"$.{name}" in tried, name
