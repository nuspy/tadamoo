"""A Hugging Face folder on a drive that is not connected does not stop the downloads."""
import string
from pathlib import Path

import pytest

from serve.hf_cache import drop_missing_drive


def test_a_folder_on_a_missing_drive_is_left_out_and_one_that_can_be_made_stays(tmp_path):
    free = next((c for c in reversed(string.ascii_uppercase) if not Path(f"{c}:/").exists()), None)
    if Path(tmp_path).drive == "" or free is None:
        pytest.skip("drives with a letter only")
    env = {"HF_HOME": f"{free}:\\HF", "HF_HUB_CACHE": str(tmp_path / "not yet"), "PATH": "x"}
    assert drop_missing_drive(env) == ["HF_HOME"]
    assert env == {"HF_HUB_CACHE": str(tmp_path / "not yet"), "PATH": "x"}
    assert drop_missing_drive({}) == []
