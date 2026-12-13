"""bt_realtek: Bumble's Realtek driver reads the second firmware format (RTBTCore) as well as the first, takes the patch of the radio's ROM version, and a radio that
is not in Bumble's USB list is driven all the same. No hardware: the firmware files are made here, and the radio is a stand-in that records what it is sent."""
import asyncio
import os
import struct
import unittest
from pathlib import Path

from bumble import hci
from bumble.drivers import rtk

from callbridge import bt_realtek

TAIL = bytes([0x0E, 0x01, 0x00, 0x51, 0x04, 0xFD, 0x77])      # the last 7 bytes of a firmware file: not part of any section


def subsection(eco, priority, data, third=0):
    return struct.pack("<BBBBI", eco, priority, third, 0, len(data)) + data


def section(opcode, subsections):
    body = struct.pack("<HH", len(subsections), 0) + b"".join(subsections)
    return struct.pack("<II", opcode, len(body)) + body


def firmware_v2(sections, version=0x01350061):
    return bt_realtek.SIGNATURE_V2 + struct.pack("<II", version, 0xB5A50001) + struct.pack("<I", len(sections)) + b"".join(sections) + TAIL


def firmware_v1(patch=b"P" * 40, chip_id=2, project_id=0x0B, version=0x0A0B0C0D):
    """The first format, as Bumble reads it: header, the three tables, the patch (its last 8 bytes carry a version), then the project id instruction and the signature."""
    header = b"Realtech" + struct.pack("<IH", version, 1)
    offset = 14 + 8
    tables = struct.pack("<H", chip_id) + struct.pack("<H", len(patch) + 4) + struct.pack("<I", offset)
    return header + tables + patch + struct.pack("<I", 0) + struct.pack("<I", 7) + bytes([project_id, 1, 0]) + bytes([0x51, 0x04, 0xFD, 0x77])


class FirmwareV2Test(unittest.TestCase):
    def test_the_patch_of_a_radio_is_the_subsections_of_its_eco_in_priority_order(self):
        fw = firmware_v2([section(1, [subsection(2, 15, b"B" * 5), subsection(2, 3, b"A" * 4), subsection(3, 1, b"X" * 7)])])
        parsed = bt_realtek.FirmwareV2(fw)
        self.assertEqual(dict(parsed.patches), {2: b"AAAABBBBB", 3: b"X" * 7})

    def test_equal_priorities_put_the_later_subsection_first_as_the_kernel_does(self):
        fw = firmware_v2([section(1, [subsection(2, 5, b"1" * 2), subsection(2, 5, b"2" * 2)])])
        self.assertEqual(dict(bt_realtek.FirmwareV2(fw).patches), {2: b"2211"})

    def test_the_dummy_header_counts_like_the_snippets(self):
        fw = firmware_v2([section(1, [subsection(2, 10, b"S" * 3)]), section(2, [subsection(2, 1, b"D" * 3)])])
        self.assertEqual(dict(bt_realtek.FirmwareV2(fw).patches), {2: b"DDDSSS"})

    def test_an_unknown_or_empty_section_is_passed_over(self):
        fw = firmware_v2([section(1, [subsection(2, 15, b"P" * 6)]), struct.pack("<II", 8, 0)])        # the pack of the UB600 ends with an empty section 8
        self.assertEqual(dict(bt_realtek.FirmwareV2(fw).patches), {2: b"P" * 6})

    def test_security_headers_are_for_a_radio_that_has_a_key_and_only_its_key(self):
        fw = firmware_v2([section(1, [subsection(2, 15, b"P" * 4)]), section(3, [subsection(2, 1, b"k1" * 2, third=1), subsection(2, 2, b"k2" * 2, third=2)])])
        self.assertEqual(dict(bt_realtek.FirmwareV2(fw, key_id=0).patches), {2: b"P" * 4})          # no key: they are ignored
        self.assertEqual(dict(bt_realtek.FirmwareV2(fw, key_id=2).patches), {2: b"k2k2" + b"P" * 4})
        self.assertEqual(dict(bt_realtek.FirmwareV2(fw, key_id=7).patches), {2: b"P" * 4})          # a key no header is for

    def test_it_says_what_is_wrong_with_a_file(self):
        with self.assertRaises(rtk.RtkFirmwareError):
            bt_realtek.FirmwareV2(b"Realtech" + bytes(40))
        with self.assertRaises(rtk.RtkFirmwareError):
            bt_realtek.FirmwareV2(bt_realtek.SIGNATURE_V2 + bytes(4))
        with self.assertRaises(rtk.RtkFirmwareError):
            bt_realtek.FirmwareV2(firmware_v2([struct.pack("<II", 1, 9999) + b"x"]))                  # a section longer than the file
        with self.assertRaises(rtk.RtkFirmwareError):
            bt_realtek.FirmwareV2(firmware_v2([]))                                                    # no patch at all

    def test_the_real_pack_of_the_ub600_when_it_is_on_this_machine(self):
        path = os.environ.get("TADAMOO_TEST_RTK_V2_FIRMWARE") or r"C:\Windows\System32\DriverStore\FileRepository\rtkbtfilterd.inf_amd64_eda650ccbac118b7\rtl8761b_mp_chip_bt40_fw_asic_rom_patch_new"
        if not Path(path).is_file():
            self.skipTest("the Windows driver pack of the UB600 is not here")
        parsed = bt_realtek.FirmwareV2(Path(path).read_bytes())
        self.assertEqual([(eco, len(patch)) for eco, patch in parsed.patches], [(2, 29156)])


class DispatchTest(unittest.TestCase):
    def test_the_signature_says_which_reader_a_file_gets(self):
        self.assertIsInstance(bt_realtek.Firmware(firmware_v2([section(1, [subsection(2, 1, b"x")])])), bt_realtek.FirmwareV2)
        old = bt_realtek.Firmware(firmware_v1())
        self.assertIsInstance(old, bt_realtek._BumbleFirmware)
        self.assertEqual([patch[0] for patch in old.patches], [2])

    def test_install_puts_the_reader_into_bumbles_driver_and_is_repeatable(self):
        saved = rtk.Firmware
        try:
            bt_realtek.install()
            bt_realtek.install()
            self.assertIs(rtk.Firmware, bt_realtek.Firmware)
        finally:
            rtk.Firmware = saved


class FakeRadio:
    """What Bumble's driver talks to: a ROM version, a key id, and the download fragments it is handed."""

    def __init__(self, rom_version=1, key_id=0):
        self.rom_version, self.key_id, self.sent, self.downloads, self.resets, self.ready = rom_version, key_id, [], [], 0, False

    async def send_sync_command_raw(self, command):
        self.sent.append(command)
        if isinstance(command, rtk.HCI_RTK_Read_ROM_Version_Command):
            return type("R", (), {"return_parameters": rtk.HCI_RTK_Read_ROM_Version_ReturnParameters(status=hci.HCI_SUCCESS, version=self.rom_version)})()
        return type("R", (), {"return_parameters": bytes([0, self.key_id, 0])})()

    async def send_sync_command(self, command, **_):
        if isinstance(command, rtk.HCI_RTK_Download_Command):
            self.downloads.append((command.index, bytes(command.payload)))
        elif isinstance(command, hci.HCI_Reset_Command):
            self.resets += 1
        return None


class DownloadTest(unittest.TestCase):
    def setUp(self):
        self.saved = rtk.Firmware
        bt_realtek.install()

    def tearDown(self):
        rtk.Firmware = self.saved
        bt_realtek.Firmware.key_id = 0

    def run_download(self, firmware, rom_version=1):
        radio = FakeRadio(rom_version)
        info = rtk.Driver.find_driver_info(0x0A, 0x000B, 0x8761)
        self.assertEqual(info.fw_name, "rtl8761bu_fw.bin")
        driver = rtk.Driver(radio, info, firmware, None)
        asyncio.run(driver.download_firmware())
        return radio

    def test_bumbles_driver_downloads_the_patch_of_the_roms_eco_in_fragments(self):
        patch = bytes(range(256)) * 3                                              # 768 bytes: three fragments of 252 and a rest
        radio = self.run_download(firmware_v2([section(1, [subsection(2, 15, patch), subsection(3, 15, b"WRONG" * 50)])]))
        self.assertEqual(b"".join(payload for _, payload in radio.downloads)[:len(patch)], patch)
        self.assertNotIn(b"WRONG", b"".join(payload for _, payload in radio.downloads))
        self.assertEqual([index for index, _ in radio.downloads], [0, 1, 2, 0x83])
        self.assertEqual(len(radio.downloads[0][1]), rtk.RTK_FRAGMENT_LENGTH)

    def test_a_radio_whose_rom_has_no_patch_in_the_file_downloads_nothing(self):
        radio = self.run_download(firmware_v2([section(1, [subsection(2, 15, b"P" * 10)])]), rom_version=5)
        self.assertEqual(radio.downloads, [])


class FactoryTest(unittest.TestCase):
    def test_the_key_id_is_read_from_the_radio_and_kept_for_the_parser(self):
        self.assertEqual(asyncio.run(bt_realtek.read_key_id(FakeRadio(key_id=4))), 4)
        self.assertEqual(asyncio.run(bt_realtek.read_key_id(FakeRadio(key_id=0))), 0)
        command = FakeRadio(key_id=0)
        asyncio.run(bt_realtek.read_key_id(command))
        raw = bytes(command.sent[0])
        self.assertEqual(raw[:4], bytes([0x01, 0x61, 0xFC, 0x05]))
        self.assertEqual(raw[4:], bt_realtek.SECURITY_PROJECT)

    def test_the_factory_reads_the_key_then_lets_bumbles_driver_work_without_its_usb_list(self):
        calls = []
        saved_for_host, saved_fw, saved_env = rtk.Driver.for_host, rtk.Firmware, os.environ.get(rtk.RTK_FIRMWARE_DIR_ENV)

        async def for_host(host, force=False):
            calls.append(("for_host", force, bt_realtek.Firmware.key_id))
            return "driver"
        rtk.Driver.for_host = staticmethod(for_host)
        try:
            factory = bt_realtek.driver_factory("C:/somewhere/firmware")
            self.assertIs(rtk.Firmware, bt_realtek.Firmware)
            self.assertEqual(os.environ[rtk.RTK_FIRMWARE_DIR_ENV], "C:/somewhere/firmware")
            radio = FakeRadio(key_id=3)
            self.assertEqual(asyncio.run(factory(radio)), "driver")
            self.assertEqual(calls, [("for_host", True, 3)])
            self.assertTrue(radio.ready, "the host holds back every command until it is ready: the key id is read after the reset sets it")
            self.assertEqual(radio.resets, 1)
        finally:
            rtk.Driver.for_host, rtk.Firmware = saved_for_host, saved_fw
            bt_realtek.Firmware.key_id = 0
            if saved_env is None:
                os.environ.pop(rtk.RTK_FIRMWARE_DIR_ENV, None)
            else:
                os.environ[rtk.RTK_FIRMWARE_DIR_ENV] = saved_env


if __name__ == "__main__":
    unittest.main()
