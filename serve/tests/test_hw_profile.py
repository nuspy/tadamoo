"""The hardware profile that decides which GPU libraries a PC downloads (serve/hw_profile.py)."""
import json
import unittest
from unittest import mock

from serve import hardware, hw_profile


def pc(*families):
    return {"gpus": [], "families": list(families), "unified_memory": None, "os": "windows", "arch": "x86_64"}


class ProfileTest(unittest.TestCase):
    def test_each_family_gets_its_profile_and_the_strongest_one_wins(self):
        self.assertEqual(hw_profile.profile_of(pc("nvidia_blackwell")), "blackwell")
        for family in ("nvidia_ada", "nvidia_ampere", "nvidia_turing", "nvidia_other"):
            self.assertEqual(hw_profile.profile_of(pc(family)), "nvidia", family)
        self.assertEqual(hw_profile.profile_of(pc("amd")), "amd")
        self.assertEqual(hw_profile.profile_of(pc("apple")), "apple")
        self.assertEqual(hw_profile.profile_of(pc("amd", "nvidia_ada")), "nvidia")                 # a PC with both uses the NVIDIA libraries
        self.assertEqual(hw_profile.profile_of(pc("amd", "nvidia_blackwell", "nvidia_ada")), "blackwell")

    def test_a_pc_with_no_card_that_computes_is_cpu(self):
        self.assertEqual(hw_profile.profile_of(pc()), "cpu")
        self.assertEqual(hw_profile.profile_of(pc("intel")), "cpu")
        self.assertEqual(hw_profile.profile_of({}), "cpu")

    def test_only_the_nvidia_profiles_download_cuda_and_every_other_gets_the_cpu_build(self):
        for p in ("blackwell", "nvidia"):
            self.assertTrue(hw_profile.cuda(p))
            self.assertTrue(hw_profile.torch_index(p).endswith("/cu130"))
            self.assertEqual(hw_profile.ONNX[p], "onnxruntime-gpu")
        for p in ("amd", "apple", "cpu"):
            self.assertFalse(hw_profile.cuda(p))
            self.assertTrue(hw_profile.torch_index(p).endswith("/cpu"))
        self.assertEqual(hw_profile.ONNX["amd"], "onnxruntime-directml")
        self.assertEqual(hw_profile.ONNX["cpu"], "onnxruntime")
        self.assertEqual(set(hw_profile.ONNX), set(hw_profile.PROFILES))

    def test_the_command_line_says_the_profile_of_this_pc(self):
        with mock.patch.object(hardware, "machine", return_value=pc("nvidia_ampere")):
            self.assertEqual(hw_profile.detect(), "nvidia")
            with mock.patch("builtins.print") as shown:
                hw_profile.main([])
                shown.assert_called_once_with("nvidia")
            with mock.patch("builtins.print") as shown:
                hw_profile.main(["--json"])
                said = json.loads(shown.call_args[0][0])
        self.assertEqual(said, {"profile": "nvidia", "cuda": True, "torch_index": hw_profile.TORCH_CUDA_INDEX, "onnxruntime": "onnxruntime-gpu", "native_backend": "cuda", "cuda_arch": None})

    def test_the_architecture_to_build_for_is_the_newest_nvidia_card_and_nothing_without_one(self):
        two = pc("nvidia_ada", "nvidia_blackwell") | {"gpus": [{"sm": "8.9"}, {"sm": "12.0"}, {"sm": None}]}
        self.assertEqual(hw_profile.cuda_arch(two), "12.0")
        self.assertEqual(hw_profile.cuda_arch(pc("nvidia_ada") | {"gpus": [{"sm": "8.9"}]}), "8.9")
        self.assertIsNone(hw_profile.cuda_arch(pc("amd")))
        with mock.patch.object(hardware, "machine", return_value=two), mock.patch("builtins.print") as shown:
            self.assertEqual(hw_profile.main(["--arch"]), 0)
            shown.assert_called_once_with("12.0")
        with mock.patch.object(hardware, "machine", return_value=pc("amd")), mock.patch("builtins.print"):
            self.assertEqual(hw_profile.main(["--arch"]), 1)

    def test_a_faked_adapter_goes_through_the_real_machine_reading(self):
        env = {"TADAMOO_FAKE_SYSTEM_OK": "1", "TADAMOO_FAKE_ACCEL": json.dumps([{"vendor": "amd", "name": "AMD Radeon RX 7900 XTX"}])}
        with mock.patch.dict("os.environ", env), mock.patch.object(hardware, "gpu_list", return_value=[]):         # no NVIDIA card on this PC
            self.assertEqual(hw_profile.detect(), "amd")
        env["TADAMOO_FAKE_ACCEL"] = json.dumps([{"vendor": "intel", "name": "Intel(R) Iris(R) Xe Graphics"}])
        with mock.patch.dict("os.environ", env), mock.patch.object(hardware, "gpu_list", return_value=[]):
            self.assertEqual(hw_profile.detect(), "cpu")                                                          # the test PC: integrated graphics only


if __name__ == "__main__":
    unittest.main()
