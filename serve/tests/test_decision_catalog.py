"""The decision models that Models > Decisional installs: the catalog, what counts as installed, the download through the same plan and checks as the voice
models, and the environment that follows the first model. A local server stands in for Hugging Face."""
from __future__ import annotations

import json
import time
from pathlib import Path
from unittest import mock

import pytest

from serve import decision_catalog, downloads, models, voice_engines_jobs
from serve.decision_api import DecisionApi, DecisionApiError
from serve.tests.test_downloads import REV, FakeHF, sha


def api_in(tmp_path: Path) -> DecisionApi:
    data = tmp_path / "data"
    data.mkdir()
    (data / "decision.json").write_text(json.dumps({"models_dir": str(tmp_path / "models")}), encoding="utf-8")
    return DecisionApi(None, data, lambda: tmp_path / "envs", runtime=object(), ledger=object())


def tiny(files: dict) -> dict:
    triples = [(n, sha(b), len(b)) for n, b in sorted(files.items())]
    return decision_catalog._entry("tiny-1", "Tiny", "tiny", "o/r", REV, triples, "apache-2.0", ("causal-conv1d",), decision_catalog._t("a test model", "un modello di prova"))


def test_every_model_has_a_commit_a_license_and_a_hash_and_size_for_each_file():
    ids = [e["id"] for e in decision_catalog.CATALOG]
    assert ids == ["qwen3.5-0.8b", "granite-4.0-h-1b", "lfm2-700m"] and len(set(ids)) == 3
    for e in decision_catalog.CATALOG:
        assert len(e["revision"]) == 40 and e["license"] in decision_catalog.LICENSES and e["libs"]
        assert all(len(sha_) == 64 and size > 0 for _name, sha_, size in e["files"]) and e["size"] == sum(f[2] for f in e["files"])
        assert any(n.endswith(".safetensors") for n, _, _ in e["files"]) and "config.json" in [n for n, _, _ in e["files"]]
        src = decision_catalog.download_entry(e["id"])["sources"][0]
        assert src["pins"] == {n: s for n, s, _ in e["files"]} and src["revision"] == e["revision"]
    assert decision_catalog.LICENSES["lfm-open-1.0"]["name"].startswith("LFM Open License")


def test_a_model_is_installed_when_its_files_are_there_with_the_recorded_sizes(tmp_path):
    entry = tiny({"config.json": b"{}", "model.safetensors": b"x" * 40, "LICENSE": b"text"})
    folder = tmp_path / "tiny"
    folder.mkdir()
    assert not decision_catalog.installed(entry, str(tmp_path))
    (folder / "config.json").write_bytes(b"{}")
    (folder / "model.safetensors").write_bytes(b"x" * 40)
    assert decision_catalog.installed(entry, str(tmp_path))                  # the license text is not needed to run
    (folder / "model.safetensors").write_bytes(b"x" * 10)
    assert not decision_catalog.installed(entry, str(tmp_path))              # a cut file is not a model


def test_the_page_lists_the_catalog_with_what_is_installed(tmp_path):
    api = api_in(tmp_path)
    listed = {m["id"]: m for m in api.catalog()}
    assert set(listed) == {"qwen3.5-0.8b", "granite-4.0-h-1b", "lfm2-700m"} and not any(m["installed"] for m in listed.values())
    assert listed["lfm2-700m"]["path"].endswith("LFM2-700M") and listed["qwen3.5-0.8b"]["libs"] == ["flash-linear-attention", "causal-conv1d"]
    with pytest.raises(DecisionApiError):
        api.download_plan("not-a-model")
    with pytest.raises(DecisionApiError):
        api.download({"id": "xtts-v2"})                                      # a voice model is not a decision model


def test_a_download_needs_the_plan_and_the_license_then_installs_the_model_and_asks_for_the_environment(tmp_path):
    files = {"config.json": b"{}", "model.safetensors": b"w" * 5000, "LICENSE": b"Apache"}
    entry = tiny(files)
    hf = FakeHF(files)
    api = api_in(tmp_path)
    asked = []
    try:
        with mock.patch.object(downloads, "ENDPOINT", hf.url), mock.patch.object(decision_catalog, "CATALOG", [entry]), \
                mock.patch.object(decision_catalog, "BY_ID", {entry["id"]: entry}), \
                mock.patch.object(downloads, "ON_DONE", [lambda i: asked.append(i)]):
            plan = api.download_plan("tiny-1")
            assert plan["ok"] and plan["total_bytes"] == sum(len(b) for b in files.values()) and plan["folder"] == str(tmp_path / "models" / "tiny")
            assert plan["license"]["name"] == "Apache License 2.0"
            with pytest.raises(models.Refused) as refused:
                api.download({"id": "tiny-1", "token": plan["token"], "confirm": True})            # the license is not accepted
            assert refused.value.status == 409
            api.download({"id": "tiny-1", "token": plan["token"], "confirm": True, "ack": True})
            for _ in range(100):
                if downloads.DOWNLOADS.status()["phase"] not in ("running", "verifying"):
                    break
                time.sleep(0.05)
            assert downloads.DOWNLOADS.status()["phase"] == "done"
            assert api.catalog()[0]["installed"] and asked == ["tiny-1"]
            assert (tmp_path / "models" / "tiny" / "model.safetensors").read_bytes() == files["model.safetensors"]
    finally:
        hf.close()


def test_after_a_decision_model_the_environment_with_the_fast_libraries_is_made_if_it_is_missing():
    installer = voice_engines_jobs.Installer()
    started = []
    with mock.patch.object(installer, "start", side_effect=lambda names: started.append(names)):
        with mock.patch.object(installer, "installed", return_value=False):
            installer.after_download("granite-4.0-h-1b")
            assert started == [["decision"]]
        with mock.patch.object(installer, "installed", return_value=True):
            installer.after_download("lfm2-700m")
            assert started == [["decision"]]                                  # already there: nothing more
