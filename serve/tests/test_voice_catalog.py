"""The catalog of voice models: its shape, what is grounded in the voice code, what is marked to verify and what may be downloaded."""
import os
import re
import tempfile
import unittest
from pathlib import Path

from serve import voice_catalog as vc

ROOT = Path(__file__).resolve().parents[2]
SHA = re.compile(r"^[0-9a-f]{64}$")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
SIZED = {"chatterbox", "xtts-v2", "cosyvoice-3", "qwen3tts-0.6b", "qwen3tts-1.7b", "orpheus-3b", "dia-1.6b"}                                                                          # entries whose pinned sources record each file's size
PINNED = {"piper", "musetalk-v15", "sherpa-diarization", "multilingual-e5-small", "chatterbox", "xtts-v2", "cosyvoice-3", "qwen3tts-0.6b", "qwen3tts-1.7b", "orpheus-3b", "dia-1.6b"}              # entries whose Hugging Face sources are grounded
CHOSEN_REPOS = {"rhasspy/piper-voices", "vivym/face-parsing-bisenet", "csukuangfj/sherpa-onnx-pyannote-segmentation-3-0",
                "intfloat/multilingual-e5-small", "ResembleAI/chatterbox", "descript/dac_44khz"}                                              # repositories chosen from a search, not named by the voice code


class CatalogShapeTest(unittest.TestCase):
    def test_every_entry_has_the_fields_the_page_and_the_downloader_read(self):
        for e in vc.CATALOG:
            for key in ("id", "service", "engine", "name", "family", "size", "license", "noncommercial", "sources", "languages", "notes", "venv", "verify", "probe"):
                self.assertIn(key, e, e["id"])
            self.assertIn(e["service"], vc.SERVICES)
            self.assertIn(e["license"], vc.LICENSES)
            self.assertTrue(e["notes"]["en"] and e["notes"]["it"], e["id"])
            self.assertTrue(e["venv"]["en"] and e["venv"]["it"], e["id"])
            self.assertTrue(re.match(r"^[a-z0-9][a-z0-9.-]{0,40}$", e["id"]))

    def test_every_license_has_both_languages(self):
        for key, lic in vc.LICENSES.items():
            self.assertTrue(lic["name"] and lic["en"] and lic["it"], key)

    def test_the_services_and_engines_of_the_plan_are_all_there(self):
        engines = {(e["service"], e["engine"]) for e in vc.CATALOG}
        for want in [("tts", n) for n in ("kokoro", "piper", "chatterbox", "xtts", "cosyvoice", "qwen3tts", "orpheus", "dia")] + [
                ("avatar", "musetalk"), ("diarization", "sherpa-onnx"), ("vad", "silero"), ("stt", "whisper")]:
            self.assertIn(want, engines)
        self.assertEqual({e["id"] for e in vc.models_of("stt")}, {f"whisper-{s}" for s in ("tiny", "base", "small", "medium", "large-v3")})

    def test_the_embedding_service_has_the_proposed_model_and_no_default(self):
        (e,) = vc.models_of("embedding")
        self.assertEqual((e["id"], e["license"], e["noncommercial"], e["verify"], e["languages"]), ("multilingual-e5-small", "mit", False, (), ["it", "en"]))
        self.assertEqual(vc.DEFAULTS["embedding"], "")                              # nothing reads it yet: the RAG consumer is a later step
        self.assertIn("onnx/model.onnx", e["probe"])

    def test_the_defaults_name_models_of_their_own_service(self):
        for service, model in vc.DEFAULTS.items():
            if model:
                self.assertEqual(vc.find(model)["service"], service)

    def test_the_tts_engines_match_the_voice_services_own_catalog(self):
        text = (ROOT / "voice/callbridge/engines/catalog.py").read_text(encoding="utf-8")
        ids = set(re.findall(r'EngineSpec\(\s*id="(\w+)"', text))
        self.assertEqual({e["engine"] for e in vc.models_of("tts")}, ids)
        langs = {m.group(1): re.findall(r'"(\w\w)"', m.group(2)) for m in
                 re.finditer(r'id="(xtts|cosyvoice|qwen3tts|orpheus|dia|chatterbox)".*?langs=\(([^)]*)\)', text, re.S)}
        for e in vc.models_of("tts"):
            if e["engine"] in langs:
                self.assertEqual(sorted(e["languages"]), sorted(langs[e["engine"]]), e["id"])


class GroundingTest(unittest.TestCase):
    def test_the_repositories_are_the_ones_the_voice_code_names(self):
        code = "".join((ROOT / "voice/callbridge/engines" / n).read_text(encoding="utf-8") for n in
                       ("cosyvoice_tts_helper.py", "xtts_tts_helper.py", "dia_tts_helper.py", "orpheus_tts_helper.py", "qwen3tts_tts_helper.py"))
        code += (ROOT / "voice/avatar/musetalk/download_weights.sh").read_text(encoding="utf-8")
        for e in vc.CATALOG:
            for s in e["sources"]:
                if s["type"] != "hf" or e["kind"] == "engine-pack":                  # the packs' repositories are checked in test_avatar_engine_packs.py
                    continue
                repo = s["repo"]
                if repo.startswith("Qwen/Qwen3-TTS-12Hz-"):
                    self.assertIn("Qwen/Qwen3-TTS-12Hz-", code)
                    self.assertRegex(repo, r"^Qwen/Qwen3-TTS-12Hz-(0\.6B|1\.7B)-(Base|CustomVoice)$")
                elif repo not in CHOSEN_REPOS:
                    self.assertIn(repo, code, repo)
                if s["revision"] == "main":
                    self.assertNotIn(e["id"], PINNED, e["id"])

    def test_the_whisper_addresses_carry_the_sha256_of_the_file(self):
        for e in vc.models_of("stt"):
            (s,) = e["sources"]
            self.assertEqual(s["url"].split("/")[-2], s["sha256"])
            self.assertTrue(s["url"].endswith("/" + s["name"]))
            self.assertRegex(s["sha256"], r"^[0-9a-f]{64}$")

    def test_the_kokoro_diarization_and_silero_files_are_the_ones_the_voice_code_names(self):
        names = {s["name"] for e in vc.CATALOG for s in e["sources"] if s["type"] == "url"}
        for name in ("kokoro-v1.0.fp16.onnx", "voices-v1.0.bin", "3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx", "silero_vad_v4.onnx"):
            self.assertIn(name, names)
        self.assertEqual(vc.find("sherpa-diarization")["probe"][0], "sherpa-onnx-pyannote-segmentation-3-0/model.onnx")
        hosts = {s["url"].split("/")[2] for e in vc.CATALOG for s in e["sources"]
                 if s["type"] == "url" and e["kind"] == "model" and not s["url"].startswith(vc._WHISPER_HOST)}
        self.assertEqual(hosts, {"github.com", "raw.githubusercontent.com", "download.pytorch.org", "www.adrianbulat.com"})
        self.assertIn("/915dd3d639b8333a52e001af095f87c5b7f1e0ac/", vc.find("silero-vad-v4")["sources"][0]["url"])        # the v4.0 tag's commit, not a branch

    def test_a_size_is_given_only_where_the_voice_code_states_it(self):
        sized = {e["id"] for e in vc.CATALOG if e["size"]}
        packs = {e["id"] for e in vc.CATALOG if e["kind"] == "engine-pack"}                  # their sizes are those of the pinned blobs
        self.assertTrue(SIZED <= sized)                                                       # the pinned entries carry the bytes of their files
        self.assertEqual(sized - packs - SIZED, {f"whisper-{n}" for n in ("tiny", "base", "small", "medium", "large-v3")} | {
            "kokoro", "piper", "musetalk-v15", "sherpa-diarization", "wav2lip-int8", "silero-vad-v4", "multilingual-e5-small", "openwakeword-features"})
        for e in vc.CATALOG:
            if e["size"] is None and e["kind"] == "model":
                self.assertIn("size", e["verify"], e["id"])


class LicenseAndVerifyTest(unittest.TestCase):
    def test_the_known_licenses(self):
        want = {"xtts-v2": "cpml-1.0", "cosyvoice-3": "apache-2.0", "chatterbox": "mit", "qwen3tts-0.6b": "apache-2.0", "qwen3tts-1.7b": "apache-2.0",
                "musetalk-v15": "musetalk", "kokoro": "apache-2.0", "piper": "piper-voices", "silero-vad-v4": "mit", "whisper-small": "mit",
                "whisper-large-v3": "mit", "sherpa-diarization": "pyannote-camplus", "multilingual-e5-small": "mit"}
        for model, lic in want.items():
            self.assertEqual(vc.find(model)["license"], lic)
        self.assertEqual((vc.find("orpheus-3b")["license"], vc.find("orpheus-3b")["verify"]), ("orpheus-llama", ("license",)))     # the Llama 3.2 base terms are unchecked
        self.assertIn("Llama 3.2 Community License", vc.license_of(vc.find("orpheus-3b"))["en"])
        self.assertEqual(vc.find("dia-1.6b")["license"], "dia-dac")
        self.assertFalse(vc.find("orpheus-3b")["noncommercial"] or vc.find("dia-1.6b")["noncommercial"])

    def test_the_non_commercial_entries_say_so_in_their_license_text(self):
        self.assertEqual([e["id"] for e in vc.CATALOG if e["noncommercial"]], ["xtts-v2", "musetalk-v15", "wav2lip-int8", "wav2lipv2-weights", "ernerf-face-parsing"])
        for e in vc.CATALOG:
            text = (vc.license_of(e)["en"] + " " + e["notes"]["en"]).lower()
            if e["noncommercial"]:
                self.assertRegex(text, r"non-commercial|research use only", e["id"])
        self.assertIn("CelebAMask-HQ", vc.LICENSES["musetalk"]["en"])
        self.assertIn("GPL", vc.LICENSES["piper-voices"]["en"])
        self.assertIn("gated", vc.find("sherpa-diarization")["notes"]["en"])             # the original pyannote repository: say how it differs

    def test_the_wav2lip_file_is_for_the_phones_with_a_known_place_and_hash_and_no_source(self):
        e = vc.find("wav2lip-int8")
        self.assertEqual((e["service"], e["engine"], e["license"], e["noncommercial"], e["selectable"]), ("avatar", "wav2lip", "wav2lip-research", True, False))
        self.assertEqual((e["size"], e["sha256"]), (36664106, "2e297b310dcd397ac94e467814570eaf18edec322c29abd14565dcd3b6896f97"))
        self.assertEqual((e["probe"], vc.folder_of(e)), (["wav2lip_int8.onnx"], "avatar/wav2lip-int8"))
        self.assertEqual(set(e["verify"]), {"license", "source"})                                      # provenance is undeclared: verify is on
        self.assertEqual(vc.downloadable(e), (False, "no_source"))
        self.assertTrue(all(m["selectable"] for m in vc.models_of("avatar") if m["id"] != "wav2lip-int8" and m["kind"] == "model"))
        self.assertEqual(vc.DEFAULTS["avatar"], "musetalk-v15")
        with tempfile.TemporaryDirectory() as root:
            self.assertFalse(vc.public(e, root)["installed"])
            os.makedirs(os.path.join(root, "avatar", "wav2lip-int8"))
            open(os.path.join(root, "avatar", "wav2lip-int8", "wav2lip_int8.onnx"), "wb").close()
            self.assertTrue(vc.public(e, root)["installed"])
            self.assertEqual((vc.public(e, root)["selectable"], vc.public(e, root)["sha256"]), (False, e["sha256"]))

    def test_an_entry_the_code_does_not_complete_is_marked_and_not_downloadable(self):
        for model, why in (("wav2lip-int8", "no_source"), ("ultralight-wenet-encoder", "no_source")):
            e = vc.find(model)
            self.assertTrue(e["verify"], model)
            self.assertEqual(vc.downloadable(e), (False, why), model)

    def test_every_url_source_that_can_be_downloaded_has_a_sha256_and_a_size(self):
        for e in vc.CATALOG:
            for s in e["sources"]:
                if s["type"] == "url" and s["sha256"]:
                    self.assertRegex(s["sha256"], SHA, e["id"])
                    self.assertTrue(s["size"], (e["id"], s["name"]))
                elif s["type"] == "url":
                    self.assertEqual(vc.downloadable(e), (False, "no_sha256"))
        for model in ("kokoro", "silero-vad-v4", "sherpa-diarization", "musetalk-v15"):      # a hash that Hugging Face copies give, not the author: to check
            self.assertIn("sha256", vc.find(model)["verify"], model)
        for model in ("piper", "multilingual-e5-small", "whisper-small"):                      # everything is the author's own or a pinned commit
            self.assertEqual(vc.find(model)["verify"], (), model)

    def test_the_grounded_hugging_face_sources_are_pinned_to_a_commit_with_every_file_hashed(self):
        for model in PINNED:
            e = vc.find(model)
            hf = [s for s in e["sources"] if s["type"] == "hf"]
            self.assertTrue(hf, model)
            for s in hf:
                self.assertRegex(s["revision"], COMMIT, (model, s["repo"]))
                self.assertTrue(s["files"] and set(s["pins"]) == set(s["files"]), (model, s["repo"]))
                for path, sha in s["pins"].items():
                    self.assertRegex(sha, SHA, (model, path))
            self.assertEqual(vc.downloadable(e), (True, ""), model)

    def test_every_pinned_source_has_a_commit_a_hash_and_a_size_for_each_file_and_lands_once(self):
        for e in vc.CATALOG:
            landing = []
            for s in (x for x in e["sources"] if x["type"] == "hf" and x["revision"] != "main"):
                self.assertRegex(s["revision"], COMMIT, (e["id"], s["repo"]))
                self.assertEqual(sorted(s["files"]), sorted(s["pins"]), (e["id"], s["repo"]))
                self.assertEqual(len(set(s["files"])), len(s["files"]), (e["id"], s["repo"]))
                for sha in s["pins"].values():
                    self.assertRegex(sha, SHA, (e["id"], s["repo"]))
                if e["id"] in SIZED:
                    self.assertEqual(sorted(s["sizes"]), sorted(s["files"]), (e["id"], s["repo"]))
                    self.assertTrue(all(isinstance(n, int) and n > 0 for n in s["sizes"].values()), (e["id"], s["repo"]))
                landing += ["/".join(x for x in (s["subdir"], p[len(s["strip"]):] if s["strip"] else p) if x) for p in s["files"]]
            self.assertEqual(len(set(landing)), len(landing), e["id"])                  # two sources must not write the same file
            if e["id"] in SIZED:
                self.assertEqual(e["size"], sum(n for s in e["sources"] for n in s["sizes"].values()), e["id"])

    def test_chatterbox_has_the_files_the_package_loads_from_a_folder(self):
        (s,) = vc.find("chatterbox")["sources"]
        self.assertEqual((s["repo"], s["subdir"]), ("ResembleAI/chatterbox", ""))
        for name in ("ve.pt", "t3_mtl23ls_v2.safetensors", "s3gen.pt", "grapheme_mtl_merged_expanded_v1.json", "conds.pt"):      # from_local of chatterbox-tts 0.1.7
            self.assertIn(name, s["files"])
        self.assertEqual(s["revision"], "5bb1f6ee58e50c3b8d408bc82a6d3740c2db6e18")
        self.assertEqual(s["pins"]["s3gen.pt"], "9b9ff07e60b20c136e2b1b3d7563a24604e8d2c4c267888d1ee929dd0151d2a3")

    def test_xtts_has_the_files_the_helper_loads_and_the_license_text_in_its_folder(self):
        e = vc.find("xtts-v2")
        (s,) = e["sources"]
        self.assertEqual((s["repo"], s["subdir"], s["revision"]), ("coqui/XTTS-v2", "", "6c2b0d75eae4b7047358e3b6bd9325f857d43f77"))
        self.assertEqual(sorted(s["files"]), ["LICENSE.txt", "config.json", "dvae.pth", "mel_stats.pth", "model.pth", "speakers_xtts.pth", "vocab.json"])
        self.assertEqual(s["pins"]["model.pth"], "c7ea20001c6a0a841c77e252d8409f6a74fb423e79b3206a0771ba5989776187")
        self.assertTrue(e["noncommercial"])

    def test_cosyvoice_has_the_files_cosyvoice3_reads_at_the_top_of_its_folder(self):
        e = vc.find("cosyvoice-3")
        (s,) = e["sources"]
        self.assertEqual((s["repo"], s["subdir"], s["revision"]), ("FunAudioLLM/Fun-CosyVoice3-0.5B-2512", "", "29e01c4e8d000f4bcd70751be16fa94bf3d85a18"))
        for name in ("cosyvoice3.yaml", "campplus.onnx", "speech_tokenizer_v3.onnx", "llm.pt", "flow.pt", "hift.pt", "CosyVoice-BlankEN/model.safetensors",
                     "CosyVoice-BlankEN/vocab.json", "CosyVoice-BlankEN/merges.txt"):                           # CosyVoice3.__init__ and the Qwen tokenizer
            self.assertIn(name, s["files"])
        self.assertFalse([n for n in s["files"] if n.startswith("flow.decoder") or n.endswith("batch.onnx") or n == "llm.rl.pt"])
        self.assertEqual(e["verify"], ())

    def test_qwen3tts_has_the_base_and_custom_voice_repositories_in_the_folders_the_helper_reads(self):
        for size in ("0.6B", "1.7B"):
            e = vc.find(f"qwen3tts-{size.lower()}")
            self.assertEqual([(s["repo"], s["subdir"]) for s in e["sources"]],
                             [(f"Qwen/Qwen3-TTS-12Hz-{size}-Base", "base"), (f"Qwen/Qwen3-TTS-12Hz-{size}-CustomVoice", "custom-voice")])
            for s in e["sources"]:
                for name in ("config.json", "model.safetensors", "speech_tokenizer/model.safetensors", "speech_tokenizer/config.json", "vocab.json", "merges.txt"):
                    self.assertIn(name, s["files"])
                self.assertNotIn("README.md", s["files"])
            self.assertEqual(e["verify"], ())
        a, b = (vc.find(f"qwen3tts-{n}")["sources"][0]["pins"] for n in ("0.6b", "1.7b"))
        self.assertEqual(a["speech_tokenizer/model.safetensors"], b["speech_tokenizer/model.safetensors"])      # the same codec in every repository
        self.assertNotEqual(a["model.safetensors"], b["model.safetensors"])

    def test_orpheus_has_the_model_and_the_snac_codec_in_the_folders_the_helper_reads(self):
        e = vc.find("orpheus-3b")
        model, snac = e["sources"]
        self.assertEqual((model["repo"], model["subdir"], snac["repo"], snac["subdir"]), ("unsloth/orpheus-3b-0.1-ft", "", "hubertsiuzdak/snac_24khz", "snac_24khz"))
        for name in ("config.json", "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors", "model.safetensors.index.json", "tokenizer.json"):
            self.assertIn(name, model["files"])
        self.assertEqual(sorted(snac["files"]), ["config.json", "pytorch_model.bin"])
        self.assertTrue(all(not s["repo"].startswith("canopylabs/") for s in e["sources"]))                   # the official repositories are gated and hide the hashes
        self.assertIn("gated", e["notes"]["en"])

    def test_dia_has_the_transformers_files_of_the_0626_release_and_the_dac_codec(self):
        e = vc.find("dia-1.6b")
        model, dac = e["sources"]
        self.assertEqual((model["repo"], model["subdir"], dac["repo"], dac["subdir"]), ("nari-labs/Dia-1.6B-0626", "", "descript/dac_44khz", "dac_44khz"))
        for name in ("config.json", "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors", "audio_tokenizer_config.json", "tokenizer_config.json"):
            self.assertIn(name, model["files"])
        self.assertFalse([n for n in model["files"] if n in ("dia-v1.pth", "pytorch_model.bin")])           # 6.4 GB duplicates
        self.assertEqual(sorted(dac["files"]), ["config.json", "model.safetensors", "preprocessor_config.json"])
        self.assertEqual(e["verify"], ("dac-local",))                                                         # the helper does not point the processor to the local codec yet

    def test_the_piper_voices_are_onnx_and_json_pairs_that_land_flat_in_the_folder(self):
        e = vc.find("piper")
        names = [p[len(s["strip"]):] for s in e["sources"] for p in s["files"]]
        self.assertEqual(len(names), 8)
        for probe in e["probe"]:
            self.assertIn(probe, names)
            self.assertIn(probe + ".json", names)
        for s in e["sources"]:
            self.assertEqual(s["repo"], "rhasspy/piper-voices")
            self.assertTrue(all(p.startswith(s["strip"]) and "/" not in p[len(s["strip"]):] for p in s["files"]))
        self.assertEqual(sorted(e["probe"]), sorted(f"{v}.onnx" for v in ("it_IT-riccardo-x_low", "it_IT-serena-medium", "en_US-ljspeech-medium", "en_GB-cori-medium")))

    def test_musetalk_has_the_eleven_files_the_avatar_worker_requires_and_no_syncnet(self):
        from voice.callbridge import avatar_weights
        e = vc.find("musetalk-v15")
        got = set()
        for s in e["sources"]:
            if s["type"] == "url":
                got.add(s["name"])
            else:
                got |= {"/".join(x for x in (s["subdir"], p) if x) for p in s["files"]}
        self.assertEqual(got, set(avatar_weights.REQUIRED))
        self.assertNotIn("syncnet", " ".join(got).lower())
        self.assertTrue(e["noncommercial"])

    def test_a_url_source_without_a_sha256_or_with_an_archive_is_refused(self):
        e = {"sources": [vc._url("https://x.test/a.bin", "a.bin")]}
        self.assertEqual(vc.downloadable(e), (False, "no_sha256"))
        e = {"sources": [vc._url("https://x.test/a.tgz", "a.tgz", "a" * 64, archive="tar.bz2")]}
        self.assertEqual(vc.downloadable(e), (False, "archive"))
        e = {"sources": [vc._url("https://x.test/a.bin", "a.bin", "a" * 64)]}
        self.assertEqual(vc.downloadable(e), (True, ""))

    def test_the_download_entry_of_a_voice_model_and_of_a_stranger(self):
        d = vc.download_entry("xtts-v2")
        self.assertEqual((d["folder"], d["noncommercial"], d["kind"], d["marker"]), ("tts/xtts-v2", True, "voice", True))
        self.assertIsNone(d["why_not"])
        self.assertEqual(vc.download_entry("wav2lip-int8")["why_not"]["code"], "no_source")
        self.assertIsNone(vc.download_entry("kokoro")["why_not"])
        self.assertIsNone(vc.download_entry("nope"))
        self.assertIsNone(vc.download_entry(None))


class InstalledTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.addCleanup(self.tmp.cleanup)

    def folder(self, model):
        d = os.path.join(self.root, *vc.folder_of(vc.find(model)).split("/"))
        os.makedirs(d, exist_ok=True)
        return d

    def test_nothing_there_is_not_installed(self):
        self.assertFalse(vc.installed(vc.find("kokoro"), self.root))
        self.assertFalse(vc.installed(vc.find("xtts-v2"), self.root))

    def test_a_model_put_there_by_hand_is_recognised_by_its_probe_files(self):
        d = self.folder("kokoro")
        Path(d, "kokoro-v1.0.fp16.onnx").write_bytes(b"x")
        self.assertFalse(vc.installed(vc.find("kokoro"), self.root))
        Path(d, "voices-v1.0.bin").write_bytes(b"x")
        self.assertTrue(vc.installed(vc.find("kokoro"), self.root))

    def test_the_marker_of_a_finished_download_must_match_the_files(self):
        d = self.folder("xtts-v2")
        Path(d, "model.pth").write_bytes(b"abcd")
        Path(d, vc.MARKER).write_text('{"files": [{"name": "model.pth", "size": 4}, {"name": "sub/config.json", "size": 2}]}', encoding="utf-8")
        self.assertFalse(vc.installed(vc.find("xtts-v2"), self.root))               # a file is missing
        os.makedirs(os.path.join(d, "sub"))
        Path(d, "sub", "config.json").write_bytes(b"{}")
        self.assertTrue(vc.installed(vc.find("xtts-v2"), self.root))
        Path(d, "model.pth").write_bytes(b"abc")                                      # truncated
        self.assertFalse(vc.installed(vc.find("xtts-v2"), self.root))

    def test_a_broken_marker_is_not_installed(self):
        d = self.folder("xtts-v2")
        Path(d, vc.MARKER).write_text("{not json", encoding="utf-8")
        self.assertFalse(vc.installed(vc.find("xtts-v2"), self.root))

    def test_the_public_form_has_no_source_address(self):
        text = repr(vc.public(vc.find("whisper-small"), self.root))
        self.assertNotIn("http", text)
        self.assertNotIn("sources", text)


if __name__ == "__main__":
    unittest.main()
