"""verify_output: the check made on a file the agent offers to the person. An archive or a sound is not text: it is opened as what it is, and a kind with no reader
here is not called damaged."""
import io
import tarfile
import zipfile

import pytest

from tadamoo.attachments import verify_output


def make_zip(path, files=None):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in (files or {"a.txt": b"hello"}).items():
            z.writestr(name, data)
    return path


def test_a_zip_opens_as_a_zip_and_a_tiny_one_too(tmp_path):
    small = make_zip(tmp_path / "t.zip")
    big = make_zip(tmp_path / "docs.zip", {f"d{i}.txt": bytes(range(256)) * 40 for i in range(12)})
    for z in (small, big):
        ok, how = verify_output(z)
        assert ok is True and "opens correctly" in how


def test_a_zip_that_is_damaged_or_is_not_one_is_refused(tmp_path):
    good = make_zip(tmp_path / "g.zip", {"a.bin": bytes(range(256)) * 100})
    data = bytearray(good.read_bytes())
    data[60] ^= 0xFF                                           # a byte inside the stored data
    damaged = tmp_path / "d.zip"
    damaged.write_bytes(bytes(data))
    assert verify_output(damaged)[0] is False
    text = tmp_path / "x.zip"
    text.write_text("this is not an archive", encoding="utf-8")
    ok, how = verify_output(text)
    assert ok is False and "does not open as .zip" in how


@pytest.mark.parametrize("ext", [".epub", ".odt", ".ods", ".odp"])
def test_the_other_kinds_made_of_a_zip_are_opened_as_one(tmp_path, ext):
    assert verify_output(make_zip(tmp_path / f"b{ext}"))[0] is True


def test_tar_files_and_single_compressed_files(tmp_path):
    for name, mode in (("a.tar", "w"), ("a.tar.gz", "w:gz"), ("a.tgz", "w:gz")):
        with tarfile.open(tmp_path / name, mode) as t:
            info = tarfile.TarInfo("x.txt")
            info.size = 3
            t.addfile(info, io.BytesIO(b"abc"))
        assert verify_output(tmp_path / name)[0] is True, name
    import gzip
    (tmp_path / "log.txt.gz").write_bytes(gzip.compress(b"abc"))
    assert verify_output(tmp_path / "log.txt.gz")[0] is True
    (tmp_path / "bad.gz").write_bytes(b"plain text, not gzip")
    ok, how = verify_output(tmp_path / "bad.gz")
    assert ok is False and "gz" in how


def test_sounds_and_archives_with_a_fixed_start(tmp_path):
    good = {"a.wav": b"RIFF\x00\x00\x00\x00WAVE", "a.mp3": b"ID3\x04\x00", "b.mp3": bytes([0xFF, 0xFB, 0x90]), "a.ogg": b"OggS\x00", "a.flac": b"fLaC\x00",
            "a.m4a": b"\x00\x00\x00\x20ftypM4A ", "a.7z": bytes([0x37, 0x7A, 0xBC, 0xAF, 0x27, 0x1C, 0, 4]), "a.rar": b"Rar!" + bytes([0x1A, 0x07, 0x01, 0x00])}
    for name, data in good.items():
        (tmp_path / name).write_bytes(data)
        assert verify_output(tmp_path / name)[0] is True, name
        (tmp_path / ("bad_" + name)).write_bytes(b"this is only text")
        assert verify_output(tmp_path / ("bad_" + name))[0] is False, name


def test_a_binary_kind_with_no_reader_is_not_called_damaged_and_says_it_was_not_checked(tmp_path):
    (tmp_path / "model.bin").write_bytes(bytes(range(256)) * 4)
    ok, how = verify_output(tmp_path / "model.bin")
    assert ok is True and "not checked inside" in how


def test_text_files_are_still_read_as_text(tmp_path):
    (tmp_path / "a.txt").write_text("caffè", encoding="utf-8")
    assert verify_output(tmp_path / "a.txt") == (True, "6 bytes, opens correctly")
    (tmp_path / "b.json").write_text("{not json", encoding="utf-8")
    assert verify_output(tmp_path / "b.json")[0] is False
