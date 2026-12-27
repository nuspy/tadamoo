"""Closing a program closes what it started, and never one that only carries the number of a parent that ended."""
import os
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows only")


def test_the_program_and_its_grandchild_are_closed_and_a_stranger_is_not():
    from serve.util import wintree
    stranger = subprocess.Popen(["ping", "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
    tree = subprocess.Popen(["cmd", "/c", "cmd /c ping -n 60 127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        time.sleep(1.5)
        assert wintree.kill_tree(tree.pid) >= 3
        assert tree.wait(5) == 1 and stranger.poll() is None
    finally:
        stranger.kill()


def test_one_that_started_before_its_supposed_parent_is_left_alone(monkeypatch):
    from serve.util import wintree
    older = subprocess.Popen(["ping", "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
    time.sleep(0.3)
    program = subprocess.Popen(["ping", "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        monkeypatch.setattr(wintree, "_parents", lambda: {program.pid: [older.pid]})       # the number was given again by Windows
        assert wintree.kill_tree(program.pid) == 1
        assert program.wait(5) == 1 and older.poll() is None
    finally:
        older.kill()
