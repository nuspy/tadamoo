"""The functions installed whole with one button: parts side by side, in their order, shared ones once, a failed one only stops what needs it, and the choices are checked."""
import threading
import time

import pytest

from serve import installs as ins


def part(pid, log, here, after=(), lane="", fail=False, slow=0.0, both=None):
    def do(run):
        log.append(("start", pid))
        if both:
            both.wait(5)                                   # passes only when another part is inside at the same moment
        time.sleep(slow)
        if fail:
            raise RuntimeError("no network")
        here.add(pid)
        log.append(("end", pid))
    return ins.Part(pid, (pid, pid), 1, lambda: pid in here, do, after, lane)


def engine(**functions):
    return ins.Engine({k: ins.Function(k, (k, k), ("", ""), v) for k, v in functions.items()})


def test_independent_parts_run_together_and_the_last_one_waits_for_them():
    log, here, both = [], set(), threading.Barrier(2)
    e = engine(f=lambda ctx, o: [part("a", log, here, both=both), part("b", log, here, both=both), part("on", log, here, ("a", "b"))])
    e.install("f", ins.Context(), wait=True)
    assert e.job("f")["state"] == "done" and here == {"a", "b", "on"} and log[-2:] == [("start", "on"), ("end", "on")]
    assert e.view(e.functions["f"], ins.Context())["installed"]


def test_a_failed_part_says_why_stops_only_what_needs_it_and_the_next_press_does_only_what_is_missing():
    log, here, bad = [], set(), {"on": True}
    e = engine(f=lambda ctx, o: [part("a", log, here), part("b", log, here, fail=bad["on"]), part("on", log, here, ("a", "b"))])
    e.install("f", ins.Context(), wait=True)
    states = {p["id"]: (p["state"], p["error"]) for p in e.job("f")["parts"]}
    assert e.job("f")["state"] == "failed" and states == {"a": ("done", ""), "b": ("failed", "no network"), "on": ("skipped", "")}
    bad["on"] = False
    log.clear()
    e.install("f", ins.Context(), wait=True)
    assert e.job("f")["state"] == "done" and ("start", "a") not in log


def test_a_part_two_functions_want_is_installed_once():
    log, here = [], set()
    make = lambda ctx, o: [part("shared", log, here, slow=0.4)]
    e = engine(f=make, g=make)
    e.install("f", ins.Context())
    e.install("g", ins.Context(), wait=True)
    end = time.time() + 5
    while e.running() and time.time() < end:
        time.sleep(0.05)
    assert e.job("f")["state"] == e.job("g")["state"] == "done" and log.count(("start", "shared")) == 1


def test_parts_of_one_lane_take_turns_and_a_stop_leaves_the_rest_undone():
    inside, most, here = [], [0], set()

    def do(pid):
        def go(run):
            inside.append(pid)
            most[0] = max(most[0], len(inside))
            time.sleep(0.1)
            inside.remove(pid)
            here.add(pid)
        return go
    e = engine(f=lambda ctx, o: [ins.Part(p, (p, p), 1, lambda p=p: p in here, do(p), (), "winget") for p in "abc"])
    e.install("f", ins.Context(), wait=True)
    assert most[0] == 1 and here == {"a", "b", "c"}

    def wait(run):
        while True:
            run.check()
            time.sleep(0.02)
    e = engine(f=lambda ctx, o: [ins.Part("w", ("w", "w"), 1, lambda: False, wait), part("on", [], set(), ("w",))])
    e.install("f", ins.Context())
    time.sleep(0.1)
    e.cancel("f")
    end = time.time() + 5
    while e.running() and time.time() < end:
        time.sleep(0.05)
    assert [p["state"] for p in e.job("f")["parts"]] == ["stopped", "skipped"] and e.job("f")["state"] == "stopped"


def test_a_choice_that_is_not_offered_or_cannot_run_here_is_refused():
    f = ins.Function("f", ("f", "f"), ("", ""), lambda ctx, o: [], lambda ctx: [
        ins._option("device", ("", ""), [ins._choice("gpu", ("", ""), disabled=True), ins._choice("cpu", ("", ""))], "cpu"),
        ins._option("models", ("", ""), [ins._choice("m", ("", ""))], [], True)])
    e = ins.Engine({"f": f})
    assert e.options_of(f, ins.Context()) == {"device": "cpu", "models": []}
    assert e.options_of(f, ins.Context(), {"models": ["m"]})["models"] == ["m"]
    for bad in ({"device": "gpu"}, {"models": "m"}, {"models": ["x"]}):
        with pytest.raises(ins.InstallsError):
            e.options_of(f, ins.Context(), bad)
    assert ins.route("POST", "/api/installs", {"install": [{"id": "nothing"}]}, ins.Context())[0] == 404
    assert ins.route("POST", "/api/installs", {}, ins.Context())[0] == 400


def test_every_function_has_both_languages_and_its_own_name():
    assert len({f.id for f in ins.FUNCTIONS}) == len(ins.FUNCTIONS)
    assert all(f.name[0] and f.name[1] and f.what[0] and f.what[1] for f in ins.FUNCTIONS)
