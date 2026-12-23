"""What the heavy voice engines download depends on the card of the PC (serve/hw_profile.py, serve/voice_engines_env.py): CUDA only where there is an NVIDIA
card, the CPU build of PyTorch everywhere else, an engine whose native part is a CUDA build refused where there is none, and the size shown for the PC's own
download."""
import re
from pathlib import Path

import pytest

from serve import voice_engines_env as env
from serve import voice_engines_jobs as jobs

CUDA_PROFILES = ("blackwell", "nvidia")
OTHER_PROFILES = ("amd", "cpu", "apple")


def packages_step(name, profile):
    steps = env.plan([name], Path("R"), base_python="BASE", have_uv=True, profile=profile)
    return steps, next(s for s in steps if s["what"] == "packages")


@pytest.mark.parametrize("profile", CUDA_PROFILES)
def test_with_an_nvidia_card_the_requirements_are_the_cuda_ones_and_nothing_is_rewritten(profile):
    steps, packages = packages_step("cohere", profile)
    assert "requirements" not in [s["what"] for s in steps]
    assert str(env.ENGINES_DIR / "requirements" / "cohere.txt") in packages["argv"]
    assert packages["argv"][packages["argv"].index("--extra-index-url") + 1].endswith("/cu130")
    assert "torch==2.14.1+cu130" in env.requirements_file("cohere", profile)


@pytest.mark.parametrize("profile", OTHER_PROFILES)
def test_without_an_nvidia_card_pytorch_is_the_cpu_build_and_no_cuda_package_is_asked(profile):
    steps, packages = packages_step("cohere", profile)
    kinds = [s["what"] for s in steps]
    assert kinds.index("requirements") < kinds.index("packages")                    # the CPU requirements are written before they are installed from
    written = steps[kinds.index("requirements")]["argv"][-1]
    assert str(Path(written)) in packages["argv"] and packages["argv"][packages["argv"].index("--extra-index-url") + 1].endswith("/cpu")
    text = env.requirements_file("cohere", profile)
    assert "torch==2.14.1+cpu" in text and "+cu" not in text


def test_every_engine_that_can_be_made_without_cuda_asks_for_no_cuda_package_there():
    for name, spec in env.manifest()["engines"].items():
        for profile in OTHER_PROFILES:
            if profile == "apple" and "platform" in spec:
                continue                                                           # the Mac has its own requirements file
            text = env.requirements_file(name, profile)
            live = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
            assert not [line for line in live if re.match(r"(nvidia-|triton|flash-linear-attention)", line, re.I)], (name, profile)
            assert not [line for line in live if re.match(r"torch(audio)?==\S+\+cu", line, re.I)], (name, profile)


def test_the_conversion_changes_only_the_cuda_lines():
    text = "numpy==2.0\ntorch==2.11.0+cu130\ntorchaudio==2.11.0+cu128\ntorchcodec==0.15.0\nnvidia-cudnn-cu12==9\ntriton-windows==3.5; sys_platform == \"win32\"\n"
    out = env.cpu_requirements(text).splitlines()
    assert out[:2] == ["numpy==2.0", "torch==2.11.0+cpu"] and out[2] == "torchaudio==2.11.0+cpu" and out[3] == "torchcodec==0.15.0"
    assert out[4].startswith("# not on this PC") and out[5].startswith("# not on this PC")


def test_no_engine_is_refused_for_the_card_it_is_made_on():
    for name in env.manifest()["engines"]:
        for profile in CUDA_PROFILES + OTHER_PROFILES:
            steps = env.plan([name], Path("R"), base_python="BASE", have_uv=True, profile=profile)
            assert steps and steps[0]["what"] in ("environment", "exists") and all(s["argv"] or s["note"] for s in steps), (name, profile)


def test_the_avatar_is_made_on_a_cpu_with_mmcv_built_without_cuda_and_the_page_says_it_is_not_real_time():
    for profile, backend in (("blackwell", "cuda"), ("nvidia", "cuda"), ("amd", "cpu"), ("cpu", "cpu"), ("apple", "cpu")):
        then = next(s for s in env.plan(["avatar"], Path("R"), base_python="BASE", have_uv=True, profile=profile) if s["what"] == "then")
        assert then["note"].endswith(f"build_mmcv.ps1 -Backend {backend}"), profile
    assert env.manifest()["engines"]["avatar"]["slow_on_cpu"] is True


def test_the_native_libraries_are_built_for_the_backend_of_the_card():
    from serve import hw_profile
    assert [hw_profile.native_backend(p) for p in ("blackwell", "nvidia", "amd", "cpu", "apple")] == ["cuda", "cuda", "vulkan", "cpu", "cpu"]
    for profile, tag in (("blackwell", "cu13win"), ("nvidia", "cu13win"), ("amd", "vulkanwin"), ("cpu", "cpuwin")):
        steps = env.plan(["dia"], Path("R"), base_python="BASE", have_uv=True, profile=profile)
        wheel = next(s for s in steps if s["what"] == "wheel")
        assert f"+{tag}-" in wheel["note"] and f"-Backend {hw_profile.native_backend(profile)}" in wheel["note"], profile
        assert "unsupported" not in [s["what"] for s in steps]
        zonos = next(s for s in env.plan(["zonos3"], Path("R"), base_python="BASE", have_uv=True, profile=profile) if s["what"] == "then")
        assert zonos["note"].endswith(f"build_zonos3.ps1 -Backend {hw_profile.native_backend(profile)}"), profile


def test_the_kernels_are_built_only_where_there_is_cuda():
    cpu = [s["what"] for s in env.plan(["decision"], Path("R"), base_python="BASE", have_uv=True, profile="cpu")]
    gpu = [s["what"] for s in env.plan(["decision"], Path("R"), base_python="BASE", have_uv=True, profile="nvidia")]
    assert "then" not in cpu and "then" in gpu


def test_the_size_is_the_download_of_this_pc_not_the_one_with_cuda():
    for name, spec in env.manifest()["engines"].items():
        assert env.size_gb(name, "blackwell") == spec["size_gb"]
        pins_cuda = "+cu" in (env.ENGINES_DIR / spec["requirements"]).read_text(encoding="utf-8")
        assert 0 < env.size_gb(name, "cpu") <= spec["size_gb"] and (env.size_gb(name, "cpu") < spec["size_gb"] or not pins_cuda), name


def test_the_listing_follows_the_card(monkeypatch):
    monkeypatch.setattr(env, "current_profile", lambda: "cpu")
    rows = {r["id"]: r for r in jobs.Installer(lambda: Path("R")).listing()}
    assert rows["avatar"]["slow_on_cpu"] is True and rows["cohere"]["slow_on_cpu"] is False and rows["cohere"]["size_gb"] == env.size_gb("cohere", "cpu")
    assert rows["decision"]["builds"] is None and rows["avatar"]["builds"] and rows["cohere"]["profile"] == "cpu"
    monkeypatch.setattr(env, "current_profile", lambda: "nvidia")
    rows = {r["id"]: r for r in jobs.Installer(lambda: Path("R")).listing()}
    assert rows["avatar"]["slow_on_cpu"] is False and rows["decision"]["builds"]


def test_uv_is_found_beside_the_python_of_the_server(tmp_path, monkeypatch):
    fake = tmp_path / "Scripts"
    fake.mkdir()
    (fake / "python.exe").write_text("")
    (fake / "uv.exe").write_text("")
    monkeypatch.setattr(env.shutil, "which", lambda name: None)
    monkeypatch.setattr(env.sys, "executable", str(fake / "python.exe"))
    assert env.find_uv() == str(fake / "uv.exe")
    steps = env.plan(["voxcpm"], Path("R"), base_python="BASE", profile="nvidia")          # uv decides: no `py -3.12`
    assert steps[0]["argv"][0] == str(fake / "uv.exe") and steps[0]["argv"][1:4] == ["venv", "--python", "3.12"]
    (fake / "uv.exe").unlink()
    assert env.find_uv() is None


def test_the_requirements_command_writes_the_file_the_install_reads(tmp_path):
    out = tmp_path / "x.txt"
    assert env.main(["requirements", "cohere", "cpu", str(out)]) == 0
    assert "torch==2.14.1+cpu" in out.read_text(encoding="utf-8")


def test_a_pc_without_cuda_starts_the_speech_to_text_on_the_nano_and_never_offers_a_model_it_cannot_run(monkeypatch, tmp_path):
    from serve import engine_needs, hw_profile, native_fetch, voice_catalog
    (tmp_path / "none.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(native_fetch, "MANIFEST", tmp_path / "none.json")             # nothing published: the tools decide
    monkeypatch.setattr(hw_profile, "detect", lambda: "cpu")
    assert voice_catalog.default_of("stt") == "cohere-transcribe-2-nano" and voice_catalog.default_of("tts") == "kokoro"
    monkeypatch.setattr(hw_profile, "detect", lambda: "blackwell")
    assert voice_catalog.default_of("stt") == "cohere-transcribe-2"
    # ZONOS3 is built on the PC: without compilers it is not downloadable, and the reason names what is missing
    monkeypatch.setattr(engine_needs, "built", lambda engine, root=None: False)
    monkeypatch.setattr(engine_needs, "TOOLS", {"CMake": lambda: False, "Ninja": lambda: True})
    entry = voice_catalog.find("zonos3-mini-full")
    ok, why = voice_catalog.downloadable(entry)
    assert not ok and why == "needs:CMake" and "CMake" in voice_catalog.why_text(why)["en"] and "CMake" in voice_catalog.why_text(why)["it"]
    monkeypatch.setattr(engine_needs, "built", lambda engine, root=None: True)
    assert voice_catalog.downloadable(entry)[0]
    assert voice_catalog.downloadable(voice_catalog.find("kokoro"))[0]


def test_the_avatar_and_the_decision_kernels_count_as_installed_only_with_their_compiled_part(tmp_path, monkeypatch):
    """Same rule as ZONOS3: 'installed' is every file and binary present. The compiled part of MuseTalk's mmcv, and of the decision kernels where there is CUDA."""
    from serve import engine_needs, hw_profile
    assert engine_needs.environment_of("musetalk") == "avatar" and engine_needs.environment_of("zonos3full") == "zonos3"
    monkeypatch.setattr(hw_profile, "detect", lambda: "blackwell")
    for env_name, found in (("avatar", "avatar/Lib/site-packages/mmcv/_ext.cp310-win_amd64.pyd"), ("decision", "decision/Lib/site-packages/causal_conv1d_cuda.cp312-win_amd64.pyd")):
        assert engine_needs.built(env_name, tmp_path) is False, env_name
        target = tmp_path / found
        target.parent.mkdir(parents=True)
        target.write_text("x")
        assert engine_needs.built(env_name, tmp_path) is True, env_name
    monkeypatch.setattr(hw_profile, "detect", lambda: "cpu")
    assert engine_needs.built("decision", tmp_path / "nowhere") is True, "the decision kernels are built only where there is CUDA"


def test_the_descriptions_of_the_catalog_say_no_cuda_or_vram_on_a_pc_without_an_nvidia_card(monkeypatch):
    from serve import hw_profile, voice_catalog as vc
    entry = vc.find("zonos3-mini-full")
    monkeypatch.setattr(hw_profile, "detect", lambda: "blackwell")
    cuda = vc.public(entry, "D:/none")
    assert "VRAM" in cuda["notes"]["en"] and "ggml/CUDA" in cuda["venv"]["en"]
    monkeypatch.setattr(hw_profile, "detect", lambda: "cpu")
    for other in ("zonos3-mini", "zonos3-mini-full", "xtts-v2", "dia-1.6b", "whisper-small"):
        row = vc.public(vc.find(other), "D:/none")
        for field in ("notes", "venv"):
            for lang in ("en", "it"):
                text = (row[field] or {}).get(lang, "") if isinstance(row[field], dict) else str(row[field] or "")
                assert "VRAM" not in text and "CUDA" not in text.replace("CUDA, ", ""), (other, field, lang, text[:120])
