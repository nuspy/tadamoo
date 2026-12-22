"""Staying up: what a copy of the watch does when it finds another one (`decide`), and the program's check on its own main loop (`Watchdog`)."""
from tadamoo.camera_watch.__main__ import HANG_S, decide
from tadamoo.camera_watch.runner import Watchdog

NOW = 10_000.0


def status(pid=500, age=1.0):
    return {"pid": pid, "updated": NOW - age}


def test_no_status_or_a_dead_process_means_start():
    assert decide(None, 1, NOW, lambda p: True) == "run"
    assert decide(status(), 1, NOW, lambda p: False) == "run"
    assert decide({"pid": 0, "updated": NOW}, 1, NOW, lambda p: True) == "run"


def test_a_healthy_one_means_wait_and_a_stuck_one_means_replace():
    assert decide(status(age=3), 1, NOW, lambda p: True) == "wait"
    assert decide(status(age=HANG_S - 1), 1, NOW, lambda p: True) == "wait"
    assert decide(status(age=HANG_S + 1), 1, NOW, lambda p: True) == "replace"


def test_a_copy_never_waits_for_itself():
    assert decide(status(pid=7), 7, NOW, lambda p: True) == "run"


def test_the_watchdog_ends_the_program_only_when_the_loop_is_stuck():
    clock = [100.0]
    fired = []
    w = Watchdog(limit=30, on_stall=lambda: fired.append(1), clock=lambda: clock[0])
    clock[0] = 125.0
    assert not w.check() and not fired
    w.beat()
    clock[0] = 150.0
    assert not w.check()
    clock[0] = 190.0
    assert w.check() and fired == [1]


def test_a_stopped_watchdog_never_fires():
    clock = [0.0]
    fired = []
    w = Watchdog(limit=5, on_stall=lambda: fired.append(1), clock=lambda: clock[0])
    w.stop()
    clock[0] = 999.0
    assert w.check() and not fired
