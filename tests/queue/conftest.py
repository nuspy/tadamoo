"""Queue tests: the markers (`gpu` needs the GPU or a loaded model, `gui` drives the web UI in a headless browser, `slow`), the switch that keeps GPU tests from running unless asked,
and the `review` fixture: a test that needs a person's eye adds an entry, and at the end of the run one review page is written (and opened when QUEUE_OPEN_REVIEW=1).

    pytest tests/queue                     CPU tests only (GPU ones are skipped)
    QUEUE_GPU=1 pytest tests/queue -m gpu  the GPU tests, one after the other, only when the GPU is free and the owner asks"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from tests.queue.harness import WORK
from tests.queue.review import Review

_REVIEW = {"page": None}


def pytest_configure(config):
    for m, d in (("gpu", "needs the GPU, a loaded model or the real engine: skipped unless QUEUE_GPU=1"), ("gui", "drives the web UI in a headless browser"), ("slow", "takes minutes")):
        config.addinivalue_line("markers", f"{m}: {d}")


def pytest_collection_modifyitems(config, items):
    if os.environ.get("QUEUE_GPU") == "1":
        return
    skip = pytest.mark.skip(reason="a GPU test: run it with QUEUE_GPU=1 when the GPU is free")
    for item in items:
        if "gpu" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def review():
    if _REVIEW["page"] is None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        _REVIEW["page"] = Review("Prove della coda " + stamp, WORK / "review" / stamp)
    return _REVIEW["page"]


def pytest_sessionfinish(session, exitstatus):
    page = _REVIEW["page"]
    if page is not None and page.rows:
        path = page.write()
        print(f"\nreview page: {path}")
        if os.environ.get("QUEUE_OPEN_REVIEW") == "1":
            page.open()
