"""The Microsoft Store edition: what it does not offer, and the manifest of its package."""
import importlib.util
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from serve import installs
from tadamoo import edition

HERE = Path(__file__).resolve().parents[1] / "tools" / "windows" / "msix"
spec = importlib.util.spec_from_file_location("make_msix", HERE / "make_msix.py")
mm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mm)
IDENTITY = {"name": "1234Someone.TaDaMoo", "publisher": "CN=ABCD-1", "publisher_display_name": "A & B", "display_name": "TaDaMoo"}


def test_only_the_store_edition_leaves_functions_out(monkeypatch):
    monkeypatch.setattr(installs.ENGINE, "view", lambda f, ctx: {"id": f.id})
    monkeypatch.delenv("TADAMOO_EDITION", raising=False)
    full = {f["id"] for f in installs.overview(installs.Context())["functions"]}
    monkeypatch.setenv("TADAMOO_EDITION", "store")
    assert full - {f["id"] for f in installs.overview(installs.Context())["functions"]} == {"darkweb", "phone"}
    assert installs.route("POST", "/api/installs", {"install": [{"id": "darkweb"}]}, installs.Context())[0] == 404
    assert not edition.offered("darkweb") and edition.offered("knowledge")


def test_the_manifest_is_whole_and_the_version_ends_with_zero():
    text = mm.manifest((HERE / "AppxManifest.template.xml").read_text(encoding="utf-8"), IDENTITY, mm.package_version({"version": 5, "subversion": 6, "patch": 2}))
    root = ET.fromstring(text)
    ns = {"m": "http://schemas.microsoft.com/appx/manifest/foundation/windows10"}
    who = root.find("m:Identity", ns).attrib
    assert (who["Name"], who["Publisher"], who["Version"]) == (IDENTITY["name"], "CN=ABCD-1", "5.6.2.0")
    assert root.find("m:Properties/m:PublisherDisplayName", ns).text == "A & B" and "{" not in text


@pytest.mark.parametrize("bad", [{"name": ""}, {"name": "with space"}, {"publisher": "ABCD"}])
def test_an_identity_not_copied_as_it_is_shown_is_refused(bad):
    with pytest.raises(SystemExit):
        mm.manifest("", {**IDENTITY, **bad}, "1.0.0.0")
    assert json.loads((HERE / "identity.json").read_text(encoding="utf-8"))["publisher"].startswith("CN=")


def test_names_the_package_format_refuses_are_found_before_packing(tmp_path):
    (tmp_path / "a" / "_rels").mkdir(parents=True)
    (tmp_path / "a" / "perch\u00e9.txt").write_text("")
    (tmp_path / "a" / "good [1].txt").write_text("")
    assert sorted(Path(n).name for n in mm.refused(tmp_path)) == ["_rels", "perch\u00e9.txt"]
