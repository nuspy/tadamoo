"""The health data kept for the watch-health plugin: what is accepted, what is refused with its reason, what is kept once, and how the latest records are read back."""
import json

import pytest

from serve import health_store as hs

NOW = 1_800_000_000_000


@pytest.fixture(autouse=True)
def fresh():
    hs.forget()
    yield
    hs.forget()


def rec(kind="vitals", at=NOW, **data):
    return {"kind": kind, "at": at, "data": data or {"hr": 62}}


def test_records_are_kept_one_file_per_kind_and_read_back_in_order(tmp_path):
    out = hs.ingest(tmp_path, {"source": "watch", "records": [rec("vitals", NOW, hr=60), rec("vitals", NOW + 1000, hr=61), rec("hrv", NOW, rmssd=40)]}, NOW)
    assert out == {"stored": 3, "duplicate": 0, "rejected": []}
    assert [r["data"]["hr"] for r in hs.tail(tmp_path / "health" / "vitals.jsonl", 10)] == [60, 61]
    assert hs.tail(tmp_path / "health" / "hrv.jsonl", 1)[0]["source"] == "watch"


def test_a_record_sent_again_is_kept_once_also_after_a_restart(tmp_path):
    body = {"source": "watch_ecg", "records": [{**rec("ecg_report", NOW), "id": "s1"}]}
    assert hs.ingest(tmp_path, body, NOW)["stored"] == 1
    assert hs.ingest(tmp_path, body, NOW) == {"stored": 0, "duplicate": 1, "rejected": []}
    hs.forget()                                                        # the server was started again: the file is what remembers
    assert hs.ingest(tmp_path, body, NOW)["duplicate"] == 1
    other = {"source": "watch_ecg", "records": [{**rec("ecg_report", NOW), "id": "s2"}]}
    assert hs.ingest(tmp_path, other, NOW)["stored"] == 1              # same time, another id: another record
    assert len(hs.tail(tmp_path / "health" / "ecg_report.jsonl", 10)) == 2


@pytest.mark.parametrize("bad,why", [
    ({"kind": "Vitals", "at": NOW, "data": {}}, "kind"),
    ({"kind": "../x", "at": NOW, "data": {}}, "kind"),
    ({"kind": "vitals", "at": "now", "data": {}}, "at"),
    ({"kind": "vitals", "at": True, "data": {}}, "at"),
    ({"kind": "vitals", "at": NOW + 3 * 24 * 3600 * 1000, "data": {}}, "future"),
    ({"kind": "vitals", "at": NOW, "data": [1]}, "data"),
    ({"kind": "vitals", "at": NOW, "data": {"x": "a" * (hs.RECORD_BYTES_MAX + 1)}}, "too large"),
    ("text", "object"),
])
def test_a_record_that_is_not_well_formed_is_refused_with_its_reason_and_the_others_are_kept(tmp_path, bad, why):
    out = hs.ingest(tmp_path, {"source": "watch", "records": [rec(), bad]}, NOW)
    assert out["stored"] == 1 and len(out["rejected"]) == 1
    assert out["rejected"][0]["index"] == 1 and why in out["rejected"][0]["reason"]


@pytest.mark.parametrize("body", [None, [], {"records": []}, {"source": "Watch", "records": []}, {"source": "watch", "records": "x"}, {"source": "watch", "records": [{}] * (hs.RECORDS_MAX + 1)}])
def test_a_request_that_is_not_well_formed_is_refused_whole(tmp_path, body):
    with pytest.raises(ValueError):
        hs.ingest(tmp_path, body, NOW)
    assert not (tmp_path / "health").exists()


def test_the_latest_records_are_read_from_the_end_of_a_large_file_across_blocks(tmp_path):
    records = [rec("vitals", NOW + i, hr=60 + i % 40, pad="x" * 200) for i in range(2000)]
    hs.ingest(tmp_path, {"source": "watch", "records": records}, NOW + 10_000)
    path = tmp_path / "health" / "vitals.jsonl"
    assert path.stat().st_size > 3 * (1 << 16)
    last = hs.tail(path, 5)
    assert [r["at"] for r in last] == [NOW + i for i in range(1995, 2000)]
    assert len(hs.tail(path, 5000)) == 2000
    assert hs.tail(path, 0) == [] and hs.tail(tmp_path / "health" / "none.jsonl", 3) == []


def test_a_line_cut_by_a_crash_is_skipped_and_the_rest_is_read(tmp_path):
    hs.ingest(tmp_path, {"source": "watch", "records": [rec(at=NOW), rec(at=NOW + 1)]}, NOW + 5)
    path = tmp_path / "health" / "vitals.jsonl"
    with open(path, "ab") as fh:
        fh.write(b'{"at": 17')
    assert [r["at"] for r in hs.tail(path, 5)] == [NOW, NOW + 1]


def test_the_overview_counts_each_kind_with_its_first_and_last_time(tmp_path):
    assert hs.overview(tmp_path) == {"kinds": {}}
    hs.ingest(tmp_path, {"source": "watch", "records": [rec("vitals", NOW), rec("vitals", NOW + 60_000), rec("event", NOW + 5, note="x")]}, NOW + 100_000)
    assert hs.overview(tmp_path)["kinds"] == {"event": {"records": 1, "first": NOW + 5, "last": NOW + 5}, "vitals": {"records": 2, "first": NOW, "last": NOW + 60_000}}


def test_unicode_survives_the_file(tmp_path):
    hs.ingest(tmp_path, {"source": "watch", "records": [rec("event", NOW, text="fibrillazione atriale, sì")]}, NOW)
    assert json.loads((tmp_path / "health" / "event.jsonl").read_text(encoding="utf-8").strip())["data"]["text"] == "fibrillazione atriale, sì"
