"""Tests never touch the user's own TaDaMoo data (profiles, journals, plans, the control secret): they get a folder of their own.

The folder is set before any test module is imported, because the server reads it when its modules load."""
import atexit
import os
import shutil
import sys
import tempfile
import time
import weakref

def _remove(path: str) -> None:
    for _ in range(20):                           # a browser a test closed may hold a file for a moment
        shutil.rmtree(path, True)
        if not os.path.exists(path):
            return
        time.sleep(0.5)


# one temporary folder per run, the TEMP of every program the tests start (Node, Edge, servers), removed at the end with whatever they left
_RUN = tempfile.mkdtemp(prefix="basalt-test-run-")
for _var in ("TEMP", "TMP", "TMPDIR"):
    os.environ[_var] = _RUN
tempfile.tempdir = _RUN
os.environ["GIT_CEILING_DIRECTORIES"] = _RUN           # a home folder that is itself a git repository is not the repository of a test's folder
atexit.register(_remove, _RUN)

_DATA = tempfile.mkdtemp(prefix="basalt-test-data-")
os.environ["TADAMOO_DATA"] = _DATA
os.environ["TADAMOO_CREDENTIALS"] = "file"        # never the person's own credential manager
atexit.register(shutil.rmtree, _DATA, True)
os.environ["TADAMOO_DOCLING"] = "off"             # no test starts a Docling reader (a slow model, maybe on the GPU); the ones that do say so with their own command


# Tests written around the one plugin the catalogue used to ship, a private one that is kept out of the repository: they need a plugin in the catalogue and wait for a generic example plugin.
_WAITING = {
    "tests/test_skills_layout.py::test_a_reusable_skill_is_a_standalone_folder_with_its_documents[news-research]",
    "tests/test_skills_layout.py::test_the_modification_skill_is_standalone_and_the_briefing_does_not_depend_on_it",
    "tests/test_skills_layout.py::test_the_modification_skill_is_standalone_and_the_newscast_does_not_depend_on_it",
    "tests/test_skills_layout.py::test_the_plugin_names_the_skills_it_depends_on_and_says_it_brings_no_mcp_server",
    "tests/test_skills_layout.py::test_the_plan_template_is_a_valid_plan_and_nothing_heavy_runs_before_an_approval",
    "tests/test_skills_layout.py::test_the_parameter_files_use_only_parameters_of_the_skill",
    "tests/test_skillmanager.py::test_a_built_in_skill_updates_from_the_program_folder_when_it_changed_there",
    "tests/test_skillmanager.py::test_every_entry_of_the_catalogue_is_a_folder_and_every_top_folder_is_an_entry",
    "tests/test_skillmanager.py::test_what_a_skill_says_it_depends_on_is_what_the_catalogue_requires",
    "tests/test_skillmanager.py::test_a_choice_brings_what_it_requires_once_in_the_order_of_the_catalogue",
    "tests/test_skillmanager.py::test_a_size_is_said_before_the_install_and_models_shared_with_an_installed_skill_count_once",
    "tests/test_skillmanager.py::test_the_plugin_brings_the_skills_it_requires_and_not_the_others",
    "tests/test_skillmanager.py::test_the_imported_copy_of_the_newscast_skill_finds_the_skills_it_uses",
    "tests/test_skillmanager.py::test_the_choice_is_kept_per_skill_in_the_user_data_folder",
    "tests/test_skillmanager.py::test_a_skill_turned_off_is_not_seen_by_the_harness_and_turned_on_it_is_seen_again_with_nothing_downloaded",
    "tests/test_skillmanager.py::test_turning_off_a_skill_with_a_personal_form_puts_it_out_of_the_list_and_back",
    "tests/test_skillmanager.py::test_a_change_made_in_the_capabilities_page_is_followed",
    "tests/test_skillmanager.py::test_skills_imported_before_the_manager_existed_are_taken_in_as_installed",
    "tests/test_skillmanager.py::test_remove_takes_the_copy_out_says_the_models_stay_and_cleans_the_off_list",
    "tests/test_skillmanager.py::test_removing_a_plugin_removes_its_parts_and_a_skill_others_need_says_so",
    "tests/test_skillmanager.py::test_the_shell_lists_installs_turns_off_and_removes",
    "tests/test_skillmanager.py::test_the_setup_installs_the_defaults_or_all_or_the_named_ones_copying_only",
    "tests/test_skills_api.py::test_the_list_has_every_skill_that_ships_with_its_state_size_and_where_things_are",
    "tests/test_skills_api.py::test_installing_is_a_job_that_copies_downloads_only_what_was_asked_and_the_harness_sees_it",
    "tests/test_skills_api.py::test_turning_a_skill_off_and_on_is_seen_by_the_harness_and_downloads_nothing",
    "tests/test_importer.py::test_a_plan_that_already_ran_keeps_its_history_and_asks_first",
    "serve/tests/test_slash_commands.py::ModeLabelWiringTest::test_the_thinking_list_follows_the_conversation",
}


import pytest


@pytest.fixture(autouse=True)
def _no_failed_start_left():
    """A start that fails in one test (the server's checks do) leaves the failed-start note and the model it was asked to load: neither reaches the next test."""
    yield
    try:
        os.unlink(os.path.join(_DATA, "start-failed.json"))
    except OSError:
        pass
    import sys
    server = sys.modules.get("serve.server")
    if server is not None:
        server.STARTING["model"] = None


def pytest_collection_modifyitems(config, items):
    import pytest
    skip = pytest.mark.skip(reason="needs a plugin in the catalogue; the one these tests used is a private one kept out of the repository (a generic example plugin is to be made)")
    for item in items:
        if item.nodeid.replace("\\", "/") in _WAITING:
            item.add_marker(skip)


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_request_tag_between_tests():
    """A conversation run in a test names its request for this process (tadamoo/calltag.py); the next test starts with none."""
    from tadamoo import calltag
    calltag._tag.update(session="", request="")
    yield
    calltag._tag.update(session="", request="")


@pytest.fixture(autouse=True)
def _no_handover_choice_between_tests():
    """The model a person picked when another did not answer holds for the process, which is one conversation (tadamoo/llm/client.py); the next test starts with none."""
    import sys
    client = sys.modules.get("tadamoo.llm.client")
    if client is not None:
        client.handover.reset()
    yield


@pytest.fixture(autouse=True, scope="module")
def _no_agent_session_outlives_its_test_file():
    """The conversations with the agent a test file started end with the file: every session manager the file made is shut
    down as at the server's exit. The server's own manager (serve.handler) may be shared by a server that lives for the whole
    run, so its idle conversations go dormant instead, as when their idle time is up: the history stays, a message wakes them."""
    import weakref
    from serve import agent_sessions
    made = weakref.WeakSet()
    original = agent_sessions.SessionManager.__init__

    def tracked(self, *args, **kwargs):
        made.add(self)
        original(self, *args, **kwargs)

    agent_sessions.SessionManager.__init__ = tracked
    yield
    agent_sessions.SessionManager.__init__ = original
    import sys
    handler = sys.modules.get("serve.handler")
    shared = getattr(handler, "_SESSIONS", None) if handler is not None else None
    for manager in list(made):
        if manager is shared:
            continue
        try:
            manager.shutdown()
        except Exception:
            pass
    if shared is not None:
        limits = shared._limits
        saved = limits.get("idle_s")
        limits["idle_s"] = 1e-6
        try:
            shared.check()
        except Exception:
            pass
        finally:
            limits["idle_s"] = saved


# ---- the original's own test-wide settings ----
# Test-wide settings of the original, read before any test module imports numpy.
import os
import signal
import tempfile
from pathlib import Path

import pytest

# numpy's BLAS starts one spinning thread per CPU in every process. The suite runs a worker per CPU, and the converter
# tests also fork pools, so each process's threads fight every other's for the cores: one 1 s test took 50 s to 100 s
# and a run could stall for the rest of the job. The tests multiply small matrices; one BLAS thread each is the fast
# setting and the same results.
for _var in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[_var] = "1"


# A hang must end the run loudly. pytest-timeout (pytest.ini) ends one test that runs too long, but a worker that dies
# while a child it forked still holds its pipes is never noticed by the xdist controller (no EOF), so the controller
# waits for it forever. This watchdog covers the whole session, collection and teardown included: past the budget it
# prints every thread's stack and exits the controller non-zero.
SESSION_BUDGET_SECONDS = int(os.environ.get("BASALT_TEST_SESSION_BUDGET", "900"))
WORKER_DUMP_SECONDS = int(os.environ.get("BASALT_TEST_WORKER_DUMP", "600"))

# Signal handlers belong to the process, and a worker runs thousands of tests in one process. The tests that run
# server.main() in-process install its SIGTERM handler; processes forked later by an unrelated test inherit it. A
# multiprocessing.Pool's terminate() then signals workers that ignore it and joins them for ever (the converter tests
# fork pools), and the controller never learns, since the orphaned workers still hold the pipes.
_SIGNAL_NAMES = ("SIGTERM", "SIGINT", "SIGHUP", "SIGPIPE")


def _restored_signals(sig=signal):
    return tuple(getattr(sig, name) for name in _SIGNAL_NAMES if hasattr(sig, name))


_RESTORED = _restored_signals()


@pytest.fixture(autouse=True)
def _signal_handlers_stay_the_tests():
    before = {s: signal.getsignal(s) for s in _RESTORED}
    yield
    for s, handler in before.items():
        if signal.getsignal(s) is not handler:
            signal.signal(s, handler)


def pytest_configure(config):
    import faulthandler
    import sys
    if hasattr(config, "workerinput"):          # an xdist worker: pytest-timeout covers its tests
        # The controller sees nothing of a worker that is stuck, and a worker's stderr never reaches the job log, so
        # each worker writes its own threads' stacks to a file; the CI job prints the files after a failed run.
        directory = Path(os.environ.get("BASALT_TEST_STACK_DIR") or Path(tempfile.gettempdir()) / "basalt-pytest-stacks")
        directory.mkdir(parents=True, exist_ok=True)
        config._stack_file = open(directory / f"{config.workerinput['workerid']}.stacks", "w")
        faulthandler.dump_traceback_later(WORKER_DUMP_SECONDS, repeat=True, file=config._stack_file)
        if hasattr(faulthandler, "register") and hasattr(signal, "SIGUSR1"):
            faulthandler.register(signal.SIGUSR1, file=config._stack_file)    # kill -USR1 on a worker or its forked children
        return
    faulthandler.dump_traceback_later(SESSION_BUDGET_SECONDS, exit=True, file=sys.stderr)


def pytest_unconfigure(config):
    import faulthandler
    faulthandler.cancel_dump_traceback_later()
    stack_file = getattr(config, "_stack_file", None)
    if stack_file is not None:
        try:
            if hasattr(faulthandler, "unregister") and hasattr(signal, "SIGUSR1"):
                faulthandler.unregister(signal.SIGUSR1)
        finally:
            stack_file.close()
            config._stack_file = None


_SESSIONS = weakref.WeakSet()


@pytest.fixture(autouse=True)
def _no_conversation_works_on_after_its_test():
    """A conversation (tadamoo/session.py) still at work when its test ends is stopped. Tests set the waits between retries to zero: one left
    without a model would ask for it again at full speed, and slow down every test after it."""
    module = sys.modules.get("tadamoo.session")
    if module is not None and not hasattr(module.Session, "_seen_by_tests"):
        start = module.Session.__init__

        def init(self, *args, **kwargs):
            _SESSIONS.add(self)
            start(self, *args, **kwargs)
        module.Session.__init__, module.Session._seen_by_tests = init, True
    yield
    for session in list(_SESSIONS):
        if getattr(session, "_workers", 0) > 0:
            session.close(timeout=5)
