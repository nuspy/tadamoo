"""State files are written whole: a stop in the middle leaves the old one, a reader on Windows does not make the write fail, and nothing is left beside it."""
import os
import sys
import threading
from pathlib import Path

import pytest

from serve import userdata

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "voice"))
from callbridge import wholefile  # noqa: E402


@pytest.mark.parametrize("module", [userdata, wholefile])
def test_a_write_that_stops_leaves_the_old_file_and_nothing_beside_it(module, tmp_path, monkeypatch):
    path = tmp_path / "new folder" / "state.json"
    module.write_whole(path, "old è")
    monkeypatch.setattr(module.os, "fsync", lambda fd: (_ for _ in ()).throw(OSError("the disk is full")))
    with pytest.raises(OSError):
        module.write_whole(path, "new")
    assert path.read_text(encoding="utf-8") == "old è" and os.listdir(path.parent) == ["state.json"]


@pytest.mark.parametrize("module", [userdata, wholefile])
def test_who_reads_while_it_is_written_finds_one_or_the_other(module, tmp_path):
    path, bad, stop = tmp_path / "s", [], threading.Event()
    texts = ("a" * 50_000, "b" * 60_000)
    module.write_whole(path, texts[0])

    def read():
        while not stop.is_set():
            try:
                if path.read_text(encoding="utf-8") not in texts:
                    bad.append(1)
            except PermissionError:
                pass
    t = threading.Thread(target=read)
    t.start()
    try:
        for i in range(60):
            module.write_whole(path, texts[i % 2])
    finally:
        stop.set()
        t.join()
    assert not bad
