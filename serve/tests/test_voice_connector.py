"""The Android connector: the Bluetooth dongles found with their drivers, and Zadig opened for the one the person chooses (never for the PC's own Bluetooth without their yes, never
without Zadig). The listing of devices and the launching are stand-ins; nothing touches a driver."""
import json
import re
import unittest
from pathlib import Path

from serve import voice_connector as vc

WEB = Path(__file__).resolve().parent.parent / "web"
HANDLER = (Path(__file__).resolve().parent.parent / "handler.py").read_text(encoding="utf-8")
JS = (WEB / "telephony.js").read_text(encoding="utf-8")

ROWS = [
    {"InstanceId": "USB\\VID_0B05&PID_19AF&MI_00\\6&DE2EAF5&0&0000", "FriendlyName": "AURA LED Controller", "Class": "USBDevice", "Service": "WINUSB"},
    {"InstanceId": "USB\\VID_8087&PID_0036\\5&CC3F949&0&8", "FriendlyName": "Intel(R) Wireless Bluetooth(R)", "Class": "Bluetooth", "Service": "BTHUSB"},
    {"InstanceId": "USB\\VID_37AD&PID_0600\\A829DC5437F1", "FriendlyName": "TP-Link Bluetooth USB Adapter", "Class": "libusbk devices", "Service": "libusbK"},
    {"InstanceId": "USB\\VID_0A12&PID_0001\\5&1", "FriendlyName": "Generic Bluetooth Radio", "Class": "USBDevice", "Service": "WINUSB"},
    {"InstanceId": "USB\\VID_0A12&PID_0001\\5&1", "FriendlyName": "Generic Bluetooth Radio", "Class": "USBDevice", "Service": "WINUSB"},
]


def listing(rows=ROWS):
    return lambda script, timeout=30.0: json.dumps(rows)


class DevicesTest(unittest.TestCase):
    def test_the_dongles_come_with_their_driver_and_what_is_not_bluetooth_is_left_out(self):
        found = {(d["vid"], d["pid"]): d for d in vc.devices(listing())}
        self.assertEqual(set(found), {("8087", "0036"), ("37ad", "0600"), ("0a12", "0001")})
        self.assertEqual((found[("8087", "0036")]["driver"], found[("8087", "0036")]["windows_bluetooth"], found[("8087", "0036")]["ready"]), ("windows", True, False))
        self.assertEqual((found[("37ad", "0600")]["driver"], found[("37ad", "0600")]["ready"]), ("libusbK", True))
        self.assertEqual((found[("0a12", "0001")]["driver"], found[("0a12", "0001")]["ready"]), ("WinUSB", False))     # WinUSB does not carry the call's audio

    def test_a_single_device_and_an_empty_or_broken_answer(self):
        self.assertEqual(len(vc.devices(listing(ROWS[2]))), 1)
        self.assertEqual(vc.devices(lambda s, timeout=30.0: ""), [])
        self.assertEqual(vc.devices(lambda s, timeout=30.0: "not json"), [])

        def broken(script, timeout=30.0):
            raise OSError("no powershell")
        self.assertEqual(vc.devices(broken), [])


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.launched = []

    def install(self, req, zadig="C:/app/tools/zadig/zadig.exe"):
        return vc.install(req, run=listing(), zadig=lambda: zadig, launch=self.launched.append)

    def test_it_opens_zadig_for_the_dongle_and_says_the_three_steps(self):
        status, body = self.install({"vid": "0a12", "pid": "0001"})
        self.assertEqual((status, body["status"], self.launched), (200, "started", ["C:/app/tools/zadig/zadig.exe"]))
        self.assertEqual(len(body["steps"]), 3)
        self.assertIn("libusbK", body["steps"][1])
        self.assertIn("0A12 0001", body["steps"][0])

    def test_a_dongle_that_already_has_the_driver_needs_nothing(self):
        status, body = self.install({"vid": "37AD", "pid": "0600"})
        self.assertEqual((status, body["status"], self.launched), (200, "ready", []))

    def test_the_pcs_own_bluetooth_is_refused_until_the_person_confirms(self):
        status, body = self.install({"vid": "8087", "pid": "0036"})
        self.assertEqual((status, body["error"]["code"], self.launched), (409, "windows_radio", []))
        status, body = self.install({"vid": "8087", "pid": "0036", "confirm_windows_radio": True})
        self.assertEqual((status, body["status"], len(self.launched)), (200, "started", 1))

    def test_without_zadig_nothing_is_opened_and_the_reason_is_said(self):
        status, body = self.install({"vid": "0a12", "pid": "0001"}, zadig="")
        self.assertEqual((status, body["error"]["code"], self.launched), (404, "no_zadig", []))
        self.assertIn("zadig.akeo.ie", body["error"]["message"])

    def test_a_request_that_is_not_one_or_names_a_device_that_is_not_there_is_refused(self):
        for bad in ({}, {"vid": "zz", "pid": "0001"}, {"vid": "0a12"}, {"vid": "0a12", "pid": "0001", "extra": 1}, "x", None):
            self.assertEqual(self.install(bad)[0], 400, str(bad))
        self.assertEqual(self.install({"vid": "dead", "pid": "beef"})[0], 404)
        self.assertEqual(self.launched, [])

    def test_the_confirmation_must_be_true_not_just_present(self):
        self.assertEqual(self.install({"vid": "8087", "pid": "0036", "confirm_windows_radio": "yes"})[0], 409)


class WiringTest(unittest.TestCase):
    def test_zadig_is_found_from_the_environment_or_the_folders_and_otherwise_not(self, ):
        import os
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "zadig.exe"
            exe.write_bytes(b"MZ")
            old = os.environ.get("TADAMOO_ZADIG")
            os.environ["TADAMOO_ZADIG"] = str(exe)
            try:
                self.assertEqual(vc.find_zadig(), str(exe))
            finally:
                os.environ.pop("TADAMOO_ZADIG", None) if old is None else os.environ.__setitem__("TADAMOO_ZADIG", old)
            self.assertEqual(vc.find_zadig([str(Path(d) / "missing.exe")]) or "", vc.find_zadig() or "")

    def test_the_routes_are_in_the_handler_and_the_button_is_in_the_page(self):
        for needle in ('"/api/voice/connector"', "voice_connector.info()", '"/api/voice/connector/install"', "voice_connector.install(req)"):
            self.assertIn(needle, HANDLER)
        for needle in ("vo-tel-connector", "vo-tel-connector-install", "api/voice/connector/install", "confirm_windows_radio", 'T("vo.tel.conn.button")'):
            self.assertIn(needle, JS)
        self.assertEqual(len(re.findall(r'"vo\.tel\.conn\.button": "(?:[^"\\]|\\.)*"', (WEB / "i18n.js").read_text(encoding="utf-8"))), 2)


if __name__ == "__main__":
    unittest.main()
