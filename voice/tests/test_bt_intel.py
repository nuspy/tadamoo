"""bt_intel: firmware names from what the radio says, the image layouts, linux-firmware links, and a download against a
fake radio (one secure send in flight at a time, boot address taken from the image, reset after the radio accepts)."""
import asyncio
import struct

import pytest

from callbridge import bt_intel as B
from bumble import hci
from bumble.drivers import intel

# The TLV answer of a real AX201 radio (USB 8087:0026) in its bootloader.
AX201_RECORD = bytes.fromhex(
    "100401040800110404053001120400371900150211111602020017028780180226001c01011d0228131e01011f04260000002701"
    "002801012901002a01012b01012c01002d03010a0e2e01002f01003006be57524f034c310100")


def test_the_real_ax201_answer_names_its_firmware():
    v = B.TlvVersion.parse(AX201_RECORD)
    assert (v.platform, v.variant, v.image_type, v.sbe_type) == (0x37, 0x19, B.IMG_BOOTLOADER, 0)
    assert B.tlv_firmware_name(v) == "ibt-1040-4150"
    assert B.OldVersion.parse(AX201_RECORD) is None


def test_older_radios_are_named_like_linux_names_them():
    v = B.OldVersion.parse(bytes([0x37, 0x13, 0, 0x06, 4, 0, 0, 0, 0]))
    assert B.old_firmware_name(v, B.BootParams(dev_revid=0, limited_cce=0)) == "ibt-19-0-4"
    v = B.OldVersion.parse(bytes([0x37, 0x0B, 0, 0x06, 0, 0, 0, 0, 0]))
    assert B.old_firmware_name(v, B.BootParams(dev_revid=5, limited_cce=0)) == "ibt-11-5"
    with pytest.raises(B.DriverError):
        B.old_firmware_name(B.OldVersion.parse(bytes([0x37, 0x07, 0, 0x06, 0, 0, 0, 0, 0])), B.BootParams(0, 0))


def test_blazar_loads_its_intermediate_image_first_then_the_one_its_id_names():
    v = B.TlvVersion(platform=0x37, variant=0x1E, cnvi=0x2050, cnvr=0x2050, image_type=B.IMG_BOOTLOADER, sbe_type=1, fw_id="")
    assert B.tlv_firmware_name(v) == "ibt-2050-2050-iml"
    v.image_type, v.fw_id = B.IMG_IML, "0190-0291"
    assert B.tlv_firmware_name(v) == "ibt-2050-2050-0190-0291"
    v.fw_id = ""
    assert B.tlv_firmware_name(v) == "ibt-2050-2050"


def image(css: int, ecdsa: int | None = None, size: int = 3000) -> bytearray:
    data = bytearray(size)
    struct.pack_into("<I", data, B.CSS_HEADER_OFFSET, css)
    if ecdsa is not None:
        data[B.RSA_HEADER_LEN] = 0x06
        struct.pack_into("<I", data, B.RSA_HEADER_LEN + B.CSS_HEADER_OFFSET, ecdsa)
    return data


def test_the_header_layout_follows_the_image_and_the_secure_boot_engine():
    assert B.image_layout(image(B.RSA_HEADER_VER), 0x13, 0) == B.RSA_IMAGE
    dual = image(B.RSA_HEADER_VER, B.ECDSA_HEADER_VER)
    assert B.image_layout(dual, 0x19, 0) == B.RSA_IN_DUAL_IMAGE
    assert B.image_layout(dual, 0x19, 1) == B.ECDSA_IN_DUAL_IMAGE
    assert B.image_layout(image(B.HYBRID_HEADER_VER), 0x20, 1) == B.HYBRID_IMAGE
    with pytest.raises(B.DriverError):
        B.image_layout(image(B.RSA_HEADER_VER), 0x19, 0)        # no ECDSA header after the RSA one
    with pytest.raises(B.DriverError):
        B.image_layout(image(0x12345678), 0x19, 0)
    # the sections of each layout lie inside the header that precedes the commands
    for sections, payload in (B.RSA_IMAGE, B.RSA_IN_DUAL_IMAGE, B.ECDSA_IN_DUAL_IMAGE, B.HYBRID_IMAGE):
        assert all(s.offset + s.size <= payload for s in sections)


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.data


def test_fetch_follows_the_links_and_skips_a_missing_ddc(tmp_path):
    files = {"WHENCE": b"File: intel/ibt-1040-0041.sfi\nFile: intel/ibt-1040-0041.ddc\nFile: intel/ibt-19-0-4.sfi\n"
                       b"Link: intel/ibt-1040-4150.sfi -> ibt-1040-0041.sfi\nLink: intel/ibt-1040-4150.ddc -> ibt-1040-0041.ddc\n",
             "intel/ibt-1040-0041.sfi": b"SFI", "intel/ibt-1040-0041.ddc": b"DDC", "intel/ibt-19-0-4.sfi": b"OLD"}
    asked = []

    def opener(request):
        assert request.get_header("User-agent")
        path = request.full_url[len("https://fw/"):]
        asked.append(path)
        return FakeResponse(files[path])

    got = B.fetch_firmware("ibt-1040-4150", tmp_path, base="https://fw/", opener=opener)
    assert [p.name for p in got] == ["ibt-1040-4150.sfi", "ibt-1040-4150.ddc"]
    assert (tmp_path / "ibt-1040-4150.sfi").read_bytes() == b"SFI" and (tmp_path / "ibt-1040-4150.ddc").read_bytes() == b"DDC"
    assert [p.name for p in B.fetch_firmware("ibt-19-0-4", tmp_path, base="https://fw/", opener=opener)] == ["ibt-19-0-4.sfi"]
    with pytest.raises(B.DriverError):
        B.fetch_firmware("ibt-99-0-0", tmp_path, base="https://fw/", opener=opener)


class FakeRadio:
    """A host whose radio answers each secure send on the bulk channel, says when the image is in, and boots on reset."""

    def __init__(self):
        self.listeners = {}
        self.sent, self.in_flight, self.most_in_flight, self.reset = [], 0, 0, None
        self.driver = None
        self.on_packet = lambda packet: None
        self.hci_metadata = {"vendor_id": 0x8087, "product_id": 0x0026}

    def on(self, name, fn):
        self.listeners[name] = fn

    def remove_listener(self, name, fn):
        assert self.listeners.pop(name) is fn

    def on_hci_event_packet(self, event):
        raise AssertionError(f"unexpected event {event}")

    def vendor(self, *params):
        self.listeners["vendor_event"](hci.HCI_Vendor_Event(data=bytes(params)))

    def send_hci_packet(self, packet):
        loop = asyncio.get_running_loop()
        if isinstance(packet, intel.Hci_Intel_Secure_Send_Command):
            self.sent.append((packet.data_type, bytes(packet.data)))
            self.in_flight += 1
            self.most_in_flight = max(self.most_in_flight, self.in_flight)
            cc = bytes([hci.HCI_EVENT_PACKET, 0x0E, 0x04, 31]) + struct.pack("<H", packet.op_code) + b"\x00"

            def answer():
                self.in_flight -= 1
                self.on_packet(cc)
                if packet.data_type == 0x01 and self.in_flight == 0 and self.payload_done():
                    self.vendor(0x06, 0x00)
            loop.call_soon(answer)
        elif isinstance(packet, intel.HCI_Intel_Reset_Command):
            self.reset = packet
            loop.call_soon(self.vendor, 0x02)

    def payload_done(self):
        return sum(len(d) for k, d in self.sent if k == 0x01) == self.payload_size


def commands_image(boot_address=0x00123456):
    sections, payload = B.RSA_IMAGE
    data = bytearray(i % 251 for i in range(payload))
    struct.pack_into("<I", data, B.CSS_HEADER_OFFSET, B.RSA_HEADER_VER)
    # commands: a 1-byte one, the boot params one, and enough others to need several groups
    data += struct.pack("<HB", 0xFC09, 1) + b"\xAA"
    data += struct.pack("<HB", intel.HCI_INTEL_WRITE_BOOT_PARAMS_COMMAND, 4) + struct.pack("<I", boot_address)
    data += struct.pack("<HB", 0xFC09, 2) + b"\xBB\xCC"
    for n in range(40):
        data += struct.pack("<HB", 0xFC09, 9) + bytes([n]) * 9
    return bytes(data), payload


def test_download_sends_one_secure_send_at_a_time_and_boots_at_the_image_address():
    async def run():
        host = FakeRadio()
        drv = B.Driver(host)
        data, payload = commands_image()
        host.payload_size = len(data) - payload
        saved = object()
        host.on_packet = saved
        await asyncio.wait_for(drv.download(data, B.RSA_IMAGE), 5)
        return host, data, payload, saved

    host, data, payload, saved = asyncio.run(run())
    kinds = [k for k, _ in host.sent]
    assert kinds[:5] == [0x00, 0x03, 0x03, 0x02, 0x02] and set(kinds[5:]) == {0x01}
    assert b"".join(d for k, d in host.sent if k == 0x01) == data[payload:]
    assert all(len(d) % 4 == 0 for k, d in host.sent if k == 0x01) and max(len(d) for _, d in host.sent) <= 252
    assert host.most_in_flight == 1
    assert host.reset.boot_address == 0x00123456 and host.reset.boot_option == 0x01
    assert host.on_packet is saved and "vendor_event" not in host.listeners


def test_a_refused_image_stops_before_the_reset():
    async def run():
        host = FakeRadio()
        drv = B.Driver(host)
        data, payload = commands_image()
        host.payload_size = len(data) - payload
        original = host.vendor
        host.vendor = lambda *p: original(0x06, 0x03) if p[0] == 0x06 else original(*p)
        with pytest.raises(B.DriverError, match="refused"):
            await asyncio.wait_for(drv.download(data, B.RSA_IMAGE), 5)
        return host

    host = asyncio.run(run())
    assert host.reset is None


def test_only_the_intel_radios_get_this_driver():
    class H:
        hci_metadata = {"vendor_id": 0x8087, "product_id": 0x0036}
    assert B.is_supported(H())
    H.hci_metadata = {"vendor_id": 0x8087, "product_id": 0x07DC}     # legacy ROM radios patch differently
    assert not B.is_supported(H())
    H.hci_metadata = {"vendor_id": 0x2357, "product_id": 0x0604}
    assert not B.is_supported(H())
