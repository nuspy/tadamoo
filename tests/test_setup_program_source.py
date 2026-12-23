"""The setup's own windows (tools/windows/setup/Program.cs): every question stands in front of InstallForge's window, and what the voice question says about the download
follows the card of this PC."""
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "tools" / "windows" / "setup" / "Program.cs").read_text(encoding="utf-8")


def test_every_question_and_form_is_in_front():
    assert "MessageBox.Show(" not in SRC.replace("return MessageBox.Show(owner,", "")
    assert SRC.count("TopMost = true; Shown += (_, _) => Activate();") >= 3          # the three forms: voice choices, skills, progress


def test_the_voice_question_names_cuda_only_where_there_is_an_nvidia_card():
    at = SRC.index("Vuoi installare il servizio voce?")
    text = SRC[at:at + 1800]
    assert "Hardware.HasNvidia()" in text and "niente CUDA" in text
    assert "PyTorch con CUDA per le schede NVIDIA" not in SRC and "PyTorch with CUDA for NVIDIA cards" not in SRC


def test_a_setup_that_could_not_do_something_says_so_at_the_end():
    assert "public readonly List<string> Warnings" in SRC and 'text.StartsWith("Avviso:") || text.StartsWith("Warning:")' in SRC
    assert "cose non sono riuscite" in SRC and "things did not work" in SRC


def test_an_unwritable_user_profile_falls_to_the_one_every_user_loads_and_the_tests_are_not_compiled():
    assert 'Path.Combine(winDir, "System32", "WindowsPowerShell", "v1.0", "profile.ps1")' in SRC and "Command line written for every user of this PC in" in SRC
    assert SRC.count('compileall -q -j 0 -x ') == 2 and SRC.count(']tests[') == 2


def test_a_path_in_a_sentence_of_the_setup_has_its_backslash_doubled():
    """voice\\venv written with one backslash reads as \\v, a vertical tab, and shows as a box in the question."""
    import re
    for line in SRC.splitlines():
        if "Vuoi installare il servizio voce" in line or "Do you want to install the voice service" in line:
            assert not re.search(r"(?<!\\)\\(?!\\)[vV]env", line), line[:120]


def test_the_voice_choices_keep_a_model_whose_compiled_part_is_published():
    assert "Published(root, env)" in SRC and "native.json" in SRC
