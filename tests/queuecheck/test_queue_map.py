"""The map of queue items to the tests that already check them: every file is still there and still holds tests."""
import re

import pytest

from queuecheck.harness import ROOT
from queuecheck.queue_map import MAPPED

CASES = [(item, f) for item, files in MAPPED.items() for f in files]


@pytest.mark.parametrize("item,path", CASES, ids=[f"{i[:28]}|{f.rsplit('/', 1)[-1]}" for i, f in CASES])
def test_the_mapped_file_exists_and_holds_tests(item, path):
    text = (ROOT / path).read_text(encoding="utf-8", errors="replace")
    assert len(re.findall(r"^\s*(?:async )?def test_", text, re.M)) >= 1, f"{path} holds no tests: {item} would be unchecked"
