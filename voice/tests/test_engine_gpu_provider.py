"""The GPU of the onnxruntime engines is CUDA on an NVIDIA card, DirectML on an AMD one, and the CPU where the onnxruntime installed has neither
(callbridge/engines/device.py). The setup installs the onnxruntime that matches the card (serve/hw_profile.py)."""
import sys
import types
import unittest
from unittest import mock

from callbridge.engines import device


def ort(*providers):
    fake = types.ModuleType("onnxruntime")
    fake.get_available_providers = lambda: list(providers)
    fake.preload_dlls = mock.Mock()
    return fake


class GpuProviderTest(unittest.TestCase):
    def test_the_provider_is_the_one_of_the_onnxruntime_the_setup_installed(self):
        with mock.patch.dict(sys.modules, {"onnxruntime": ort("CUDAExecutionProvider", "CPUExecutionProvider")}):
            self.assertEqual(device.gpu_provider(), "CUDAExecutionProvider")
            self.assertEqual(device.ort_providers("cuda"), ["CUDAExecutionProvider", "CPUExecutionProvider"])
        with mock.patch.dict(sys.modules, {"onnxruntime": ort("DmlExecutionProvider", "CPUExecutionProvider")}):
            self.assertEqual(device.gpu_provider(), "DmlExecutionProvider")
            self.assertEqual(device.ort_providers("cuda"), ["DmlExecutionProvider", "CPUExecutionProvider"])
        with mock.patch.dict(sys.modules, {"onnxruntime": ort("CPUExecutionProvider")}):
            self.assertIsNone(device.gpu_provider())
            self.assertEqual(device.ort_providers("cuda"), ["CPUExecutionProvider"])

    def test_the_cpu_is_asked_for_by_the_device_not_by_the_library(self):
        with mock.patch.dict(sys.modules, {"onnxruntime": ort("CUDAExecutionProvider", "CPUExecutionProvider")}):
            self.assertEqual(device.ort_providers("cpu"), ["CPUExecutionProvider"])

    def test_the_cuda_libraries_are_loaded_only_where_there_is_the_cuda_provider(self):
        for providers in (("DmlExecutionProvider", "CPUExecutionProvider"), ("CPUExecutionProvider",)):
            fake = ort(*providers)
            with mock.patch.dict(sys.modules, {"onnxruntime": fake}), mock.patch.object(device, "_preloaded", False):
                self.assertFalse(device.ensure_ort_cuda())
                fake.preload_dlls.assert_not_called()

    def test_no_onnxruntime_at_all_is_no_gpu_here(self):
        with mock.patch.dict(sys.modules, {"onnxruntime": None}):
            self.assertIsNone(device.gpu_provider())


if __name__ == "__main__":
    unittest.main()
