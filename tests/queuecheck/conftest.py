"""Queue tests: the markers (`gpu` needs the GPU or a loaded model, `gui` drives the web UI in a headless browser, `slow`), the switch that keeps GPU tests from running unless asked,
and the `review` fixture: a test that needs a person's eye adds an entry, and at the end of the run one review page is written (and opened when QUEUE_OPEN_REVIEW=1).

    pytest tests/queuecheck                     CPU tests only (GPU ones are skipped)
    QUEUE_GPU=1 pytest tests/queuecheck -m gpu  the GPU tests, one after the other, only when the GPU is free and the owner asks"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from queuecheck.harness import WORK
from queuecheck.review import Review

_REVIEW = {"page": None}
STAMP = time.strftime("%Y%m%d-%H%M%S")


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
        _REVIEW["page"] = Review("Prove della coda " + STAMP, Path(os.environ.get("QUEUE_REVIEW_DIR") or WORK / "review" / STAMP))
    return _REVIEW["page"]


def pytest_sessionfinish(session, exitstatus):
    page = _REVIEW["page"]
    if page is not None and page.rows:
        page.out.mkdir(parents=True, exist_ok=True)
        (page.out / f"rows-{os.getpid()}.json").write_text(json.dumps(page.rows, ensure_ascii=False), encoding="utf-8")      # run_queue.py joins the rows of every process in one page
        path = page.write()
        print(f"\nreview page: {path}")
        if os.environ.get("QUEUE_OPEN_REVIEW") == "1":
            page.open()
