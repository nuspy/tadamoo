"""A .basalt that holds one dense model in its own GGUF section (Muse Glimmer) is a valid model for the Loader and its profiles; a pack with neither experts nor that section is not."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from model_file import ModelWriter  # noqa: E402
from serve import models  # noqa: E402


def pack(path: Path, **sections: bytes) -> str:
    w = ModelWriter(str(path))
    for name, data in sections.items():
        w.add_bytes(name.replace("__", "/"), data)
    w.close()
    return str(path)


def test_a_dense_pack_with_its_own_gguf_section_has_no_missing_sections(tmp_path):
    info = models.basalt_info(pack(tmp_path / "dense.basalt", meta=b"{}", gguf=b"x" * 4096), (tmp_path / "dense.basalt").stat().st_size)
    assert "error" not in info and info["experts_bytes"] == 0


def test_a_pack_with_experts_still_needs_their_layout(tmp_path):
    path = pack(tmp_path / "moe.basalt", meta=b"{}", dense=b"x" * 4096, experts=b"y" * 4096)
    info = models.basalt_info(path, Path(path).stat().st_size)
    assert info["error"] == "sections" and info["missing"] == ["experts.layout"]


def test_a_pack_with_neither_experts_nor_a_gguf_section_is_refused(tmp_path):
    path = pack(tmp_path / "bare.basalt", meta=b"{}", dense=b"x" * 4096)
    info = models.basalt_info(path, Path(path).stat().st_size)
    assert info["error"] == "sections" and "experts" in info["missing"]
