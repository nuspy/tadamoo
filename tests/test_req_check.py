"""serve/req_check.py: an update installs only the libraries that are missing."""
from types import SimpleNamespace

import pytest

from serve import req_check


@pytest.fixture
def env(monkeypatch):
    have = {"kokoro-onnx": ("0.7.0", ["onnxruntime>=1.20.1"]), "onnxruntime-gpu": ("1.32.0", ["numpy>=1.21"]), "numpy": ("2.5.3", []),
            "opencv-python-headless": ("4.14.0.94", ["numpy>=2; python_version >= '3.9'"]), "half": ("1.0", ["gone>=1"])}

    def distribution(name):
        if name not in have:
            raise req_check.metadata.PackageNotFoundError(name)
        return SimpleNamespace(version=have[name][0], requires=have[name][1])

    monkeypatch.setattr(req_check.metadata, "distribution", distribution)
    return have


def test_the_cards_onnxruntime_takes_the_place_of_the_plain_one(env):
    assert req_check.missing("kokoro-onnx>=0.4   # speech\n# a comment\n\nnumpy>=1.24\n") == []
    del env["onnxruntime-gpu"]
    assert req_check.missing("kokoro-onnx>=0.4\nnumpy>=1.24\n") == ["kokoro-onnx>=0.4"]


def test_only_what_is_missing_or_too_old_is_named(env):
    assert req_check.missing("opencv-python-headless>=4.10,<5\nnumpy>=3\nmsal>=1.28\nhalf\n") == ["numpy>=3", "msal>=1.28", "half"]


def test_a_requirement_for_another_system_is_left_out(env):
    assert req_check.missing('pywin32>=306; sys_platform == "none"\n') == []
