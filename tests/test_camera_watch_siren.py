"""The siren's sound file: written into a folder that does not exist yet, and only when the siren first plays."""
import wave

from tadamoo.camera_watch.siren import Siren, make_siren


def test_the_file_is_written_into_a_new_folder_as_a_valid_wav(tmp_path):
    path = make_siren(tmp_path / "not" / "yet" / "siren.wav", seconds=0.5)
    with wave.open(str(path)) as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getnframes()) == (1, 2, 11025)


def test_making_the_siren_object_writes_nothing(tmp_path):
    Siren(tmp_path / "camera_watch")
    assert not (tmp_path / "camera_watch").exists()
