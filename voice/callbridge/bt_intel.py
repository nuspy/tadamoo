"""Bumble driver for Intel USB Bluetooth radios: loads their firmware so Bumble can drive the radio directly.

The radios come up in their bootloader at every power-on. This driver follows what Linux's btintel does for each family:
  - older radios (hardware variants 0x0b-0x14) answer Intel Read Version with a fixed 9-byte record and take an RSA image
    named ibt-<variant>-<dev revid> or ibt-<variant>-<hw revision>-<fw revision>;
  - newer radios (0x17 onwards) answer with TLV records and take ibt-<cnvi>-<cnvr>, with an RSA or ECDSA header chosen by
    the radio's secure-boot engine, or a hybrid ECDSA+LMS header;
  - Blazar and later (0x1e onwards) boot an intermediate image (ibt-<cnvi>-<cnvr>-iml) first, then the operational one.
It also works around Bumble's USB transport, which reassembles the bulk channel as ACL data: in the bootloader the radio
answers commands there, formatted as events, so during a download that channel is reassembled as events.

The firmware files come from linux-firmware (intel/); fetch_firmware() downloads one by name, following that repository's
links; the driver downloads a missing file by itself into Bumble's firmware folder, unless BUMBLE_INTEL_FIRMWARE_DIR names
another one. driver_factory(source) is the factory to give Host.reset().

    python -m voice.callbridge.bt_intel probe|load|fetch [--transport usb:8087:0026] [--firmware-dir DIR]
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import logging
import os
import pathlib
import struct
import urllib.request

from bumble import drivers, hci
from bumble.drivers import intel

log = logging.getLogger(__name__)

# The radios Linux's btusb loads with btintel (USB vendor 0x8087). The name is the usual product; the radio itself says
# which family it is, and the same product id can carry an older or a newer family.
USB_PRODUCTS = {
    0x0025: "Intel Wireless-AC 9260",
    0x0026: "Intel Wi-Fi 6 AX201",
    0x0029: "Intel Wi-Fi 6 AX200",
    0x0032: "Intel Wi-Fi 6E AX210",
    0x0033: "Intel Wi-Fi 6E AX211",
    0x0035: "Intel Bluetooth (0x0035)",
    0x0036: "Intel Wi-Fi 7 BE200",
    0x0037: "Intel Bluetooth (0x0037)",
    0x0038: "Intel Bluetooth (0x0038)",
    0x0039: "Intel Bluetooth (0x0039)",
    0x0040: "Intel Bluetooth (Lizard Peak 2)",
    0x0043: "Intel Bluetooth (0x0043)",
    0x0A2B: "Intel Wireless 8260/8265",
    0x0AAA: "Intel Wireless-AC 9460/9560",
}
INTEL_VENDOR = 0x8087

HW_PLATFORM = 0x37
# older radios: firmware variant in the 9-byte version record
FW_VARIANT_BOOTLOADER = 0x06
FW_VARIANT_OPERATIONAL = 0x23
VARIANTS_BY_DEV_REVID = {0x0B, 0x0C}               # SfP, WsP
VARIANTS_BY_REVISION = {0x11, 0x12, 0x13, 0x14}    # JfP, ThP, HrP, CcP
# newer radios: image type in the TLV records
IMG_BOOTLOADER, IMG_IML, IMG_OP = 0x01, 0x02, 0x03
FIRST_TLV_VARIANT = 0x17                            # TyP
FIRST_IML_VARIANT = 0x1E                            # BlazarI

TLV_CNVI_TOP, TLV_CNVR_TOP, TLV_CNVI_BT = 0x10, 0x11, 0x12
TLV_IMAGE_TYPE, TLV_SBE_TYPE, TLV_FW_ID = 0x1C, 0x2F, 0x50

RSA_HEADER_LEN, ECDSA_HEADER_LEN, CSS_HEADER_OFFSET = 644, 320, 8
RSA_HEADER_VER, ECDSA_HEADER_VER, HYBRID_HEADER_VER = 0x00010000, 0x00020000, 0x00069700
HYBRID_CMD_BUFFER_OFFSET = 2116


@dataclasses.dataclass(frozen=True)
class Section:
    kind: int    # secure-send fragment type
    offset: int
    size: int


# (sections sent first, offset of the command payload)
RSA_IMAGE = ((Section(0x00, 0, 128), Section(0x03, 128, 256), Section(0x02, 388, 256)), RSA_HEADER_LEN)
RSA_IN_DUAL_IMAGE = (RSA_IMAGE[0], RSA_HEADER_LEN + ECDSA_HEADER_LEN)
ECDSA_IN_DUAL_IMAGE = ((Section(0x00, 644, 128), Section(0x03, 772, 96), Section(0x02, 868, 96)),
                       RSA_HEADER_LEN + ECDSA_HEADER_LEN)
HYBRID_IMAGE = ((Section(0x00, 0, 128), Section(0x03, 128, 96), Section(0x02, 224, 96),
                 Section(0x05, 320, 52), Section(0x04, 372, 1744)), HYBRID_CMD_BUFFER_OFFSET)

DOWNLOAD_TIMEOUT = 10.0
BOOT_TIMEOUT = 5.0
MAX_STAGES = 3

LINUX_FIRMWARE = "https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/"


class DriverError(intel.DriverError):
    pass


@dataclasses.dataclass
class HCI_Intel_Read_Boot_Params_ReturnParameters(hci.HCI_StatusReturnParameters):
    data: bytes = hci.field(metadata=hci.metadata('*'))


@hci.HCI_SyncCommand.sync_command(HCI_Intel_Read_Boot_Params_ReturnParameters)
@dataclasses.dataclass
class HCI_Intel_Read_Boot_Params_Command(hci.HCI_SyncCommand[HCI_Intel_Read_Boot_Params_ReturnParameters]):
    name = "HCI_INTEL_READ_BOOT_PARAMS_COMMAND"
    op_code = hci.hci_vendor_command_op_code(0x000D)


# ------------------------------------------------------------------ what the radio says
@dataclasses.dataclass
class OldVersion:
    """The 9-byte Intel Read Version record of the older radios."""
    hw_platform: int
    hw_variant: int
    hw_revision: int
    fw_variant: int
    fw_revision: int
    fw_build_num: int
    fw_build_ww: int
    fw_build_yy: int
    fw_patch_num: int

    @staticmethod
    def parse(record: bytes) -> "OldVersion | None":
        if len(record) != 9 or record[0] != HW_PLATFORM:
            return None
        return OldVersion(*record)


@dataclasses.dataclass
class BootParams:
    dev_revid: int
    limited_cce: int

    @staticmethod
    def parse(data: bytes) -> "BootParams":
        if len(data) < 21:
            raise DriverError(f"boot params too short ({len(data)} bytes)")
        (dev_revid,) = struct.unpack_from("<H", data, 3)
        return BootParams(dev_revid=dev_revid, limited_cce=data[20])


@dataclasses.dataclass
class TlvVersion:
    """The TLV records of the newer radios, the fields the firmware choice needs."""
    platform: int
    variant: int
    cnvi: int
    cnvr: int
    image_type: int
    sbe_type: int
    fw_id: str

    @staticmethod
    def parse(record: bytes) -> "TlvVersion":
        tlv, data = {}, record
        while len(data) >= 2:
            kind, length = data[0], data[1]
            if kind == 0x00:
                break
            tlv[kind] = data[2:2 + length]
            data = data[2 + length:]
        for need in (TLV_CNVI_TOP, TLV_CNVR_TOP, TLV_CNVI_BT, TLV_IMAGE_TYPE):
            if need not in tlv:
                raise DriverError(f"version record without TLV 0x{need:02x}")
        (bt,) = struct.unpack("<I", tlv[TLV_CNVI_BT][:4].ljust(4, b"\0"))
        return TlvVersion(platform=(bt >> 8) & 0xFF, variant=(bt >> 16) & 0x3F,
                          cnvi=top_id(tlv[TLV_CNVI_TOP]), cnvr=top_id(tlv[TLV_CNVR_TOP]),
                          image_type=tlv[TLV_IMAGE_TYPE][0], sbe_type=tlv.get(TLV_SBE_TYPE, b"\0")[0],
                          fw_id=tlv.get(TLV_FW_ID, b"").split(b"\0")[0].decode("ascii", "replace"))


def top_id(value: bytes) -> int:
    """The CNVi/CNVr top word as the firmware file names it: type and step, byte-swapped."""
    (v,) = struct.unpack("<I", value[:4].ljust(4, b"\0"))
    kind, step = v & 0xFFF, (v >> 24) & 0xF
    packed = (kind << 4) | step
    return ((packed & 0xFF) << 8) | ((packed >> 8) & 0xFF)


def old_firmware_name(version: OldVersion, boot: BootParams) -> str:
    if version.hw_variant in VARIANTS_BY_DEV_REVID:
        return f"ibt-{version.hw_variant}-{boot.dev_revid}"
    if version.hw_variant in VARIANTS_BY_REVISION:
        return f"ibt-{version.hw_variant}-{version.hw_revision}-{version.fw_revision}"
    raise DriverError(f"hardware variant 0x{version.hw_variant:02x} not supported")


def tlv_firmware_name(version: TlvVersion) -> str:
    base = f"ibt-{version.cnvi:04x}-{version.cnvr:04x}"
    if version.variant >= FIRST_IML_VARIANT:
        if version.image_type == IMG_BOOTLOADER:
            return base + "-iml"
        if version.fw_id:
            return f"{base}-{version.fw_id}"
    return base


def image_layout(image: bytes, variant: int, sbe_type: int):
    """Which header sections to send and where the commands start, from the image's CSS header version."""
    if len(image) < RSA_HEADER_LEN:
        raise DriverError("firmware image too small")
    (css,) = struct.unpack_from("<I", image, CSS_HEADER_OFFSET)
    if variant <= 0x14:
        if css != RSA_HEADER_VER:
            raise DriverError(f"CSS header version 0x{css:08x} not RSA")
        return RSA_IMAGE
    if css == RSA_HEADER_VER:
        if len(image) < RSA_HEADER_LEN + ECDSA_HEADER_LEN or image[RSA_HEADER_LEN] != 0x06:
            raise DriverError("image without the ECDSA header after the RSA one")
        (ecdsa,) = struct.unpack_from("<I", image, RSA_HEADER_LEN + CSS_HEADER_OFFSET)
        if ecdsa != ECDSA_HEADER_VER:
            raise DriverError(f"ECDSA CSS header version 0x{ecdsa:08x}")
        if sbe_type == 0x00:
            return RSA_IN_DUAL_IMAGE
        if sbe_type == 0x01:
            return ECDSA_IN_DUAL_IMAGE
        raise DriverError(f"secure boot engine {sbe_type} not supported")
    if css == HYBRID_HEADER_VER:
        return HYBRID_IMAGE
    raise DriverError(f"CSS header version 0x{css:08x} not supported")


def find_firmware(file_name: str) -> pathlib.Path:
    path = intel._find_binary_path(file_name)
    if path is None:
        raise DriverError(f"firmware file {file_name} not found")
    return path


async def firmware_image(name: str, fetch: bool) -> bytes:
    """<name>.sfi from the usual places; when it is missing and fetch is on, downloaded first into Bumble's firmware folder."""
    if intel._find_binary_path(name + ".sfi") is None and fetch and intel.INTEL_FIRMWARE_DIR_ENV not in os.environ:
        log.info("intel: downloading %s from linux-firmware", name)
        await asyncio.to_thread(fetch_firmware, name, intel.intel_firmware_dir())
    return find_firmware(name + ".sfi").read_bytes()


# ------------------------------------------------------------------ the driver
def is_supported(host) -> bool:
    return host.hci_metadata.get("vendor_id") == INTEL_VENDOR and host.hci_metadata.get("product_id") in USB_PRODUCTS


def driver_factory(source):
    """Host.reset()'s driver factory: this driver for the radios above, Bumble's own drivers for the others."""
    async def factory(host):
        if is_supported(host):
            return Driver(host, source)
        return await drivers.get_driver_for_host(host)
    return factory


class Driver(intel.Driver):
    def __init__(self, host, source=None, fetch: bool = True) -> None:
        super().__init__(host)
        self.source = source
        self.fetch = fetch

    async def read_version_record(self) -> bytes:
        """Resets the radio and returns its Intel Read Version answer after the status."""
        self.host.ready = True
        reset = await self.host.send_sync_command_raw(hci.HCI_Reset_Command())
        status = getattr(reset.return_parameters, "status", None)
        if status not in (hci.HCI_SUCCESS, hci.HCI_UNKNOWN_HCI_COMMAND_ERROR):
            raise DriverError(f"unexpected HCI reset answer (status {status}); the radio may need a hard reset")
        answer = await self.host.send_sync_command_raw(intel.HCI_Intel_Read_Version_Command(param0=0xFF))
        if getattr(answer.return_parameters, "status", None) != 0:
            raise DriverError("Intel Read Version failed")
        return bytes(answer.return_parameters.tlv)

    async def read_boot_params(self) -> BootParams:
        answer = await self.host.send_sync_command_raw(HCI_Intel_Read_Boot_Params_Command())
        if getattr(answer.return_parameters, "status", None) != 0:
            raise DriverError("Intel Read Boot Params failed")
        return BootParams.parse(bytes(answer.return_parameters.data))

    async def init_controller(self) -> None:
        await self.load_firmware()

    async def load_firmware(self) -> None:
        record = await self.read_version_record()
        old = OldVersion.parse(record)
        if old is not None:
            await self.load_old(old)
        else:
            await self.load_tlv(TlvVersion.parse(record))

    async def load_old(self, version: OldVersion) -> None:
        log.info("intel: variant 0x%02x revision %d, firmware variant 0x%02x revision %d",
                 version.hw_variant, version.hw_revision, version.fw_variant, version.fw_revision)
        if version.fw_variant == FW_VARIANT_OPERATIONAL:
            log.info("intel: firmware already running")
            return
        if version.fw_variant != FW_VARIANT_BOOTLOADER:
            raise DriverError(f"firmware variant 0x{version.fw_variant:02x} not supported")
        boot = await self.read_boot_params()
        if boot.limited_cce != 0:
            raise DriverError(f"firmware loading method {boot.limited_cce} not supported")
        name = old_firmware_name(version, boot)
        image = await firmware_image(name, self.fetch)
        await self.download(image, image_layout(image, version.hw_variant, 0))
        await self.load_ddc_if_any(name)

    async def load_tlv(self, version: TlvVersion) -> None:
        if version.platform != HW_PLATFORM:
            raise DriverError(f"hardware platform 0x{version.platform:02x} not supported")
        if version.variant < FIRST_TLV_VARIANT:
            raise DriverError(f"hardware variant 0x{version.variant:02x} not supported")
        for _ in range(MAX_STAGES):
            name = tlv_firmware_name(version)
            log.info("intel: variant 0x%02x image type %d, firmware %s", version.variant, version.image_type, name)
            if version.image_type == IMG_OP:
                break
            image = await firmware_image(name, self.fetch)
            await self.download(image, image_layout(image, version.variant, version.sbe_type))
            version = TlvVersion.parse(await self.read_version_record())
        else:
            raise DriverError("the radio did not reach its operational firmware")
        await self.load_ddc_if_any(tlv_firmware_name(version))

    async def download(self, image: bytes, layout) -> None:
        """Sends the signed image, waits for the radio to accept it, and boots into it."""
        sections, payload = layout
        loop = asyncio.get_running_loop()
        loaded, booted = loop.create_future(), loop.create_future()

        def on_vendor_event(event):
            kind = event.parameters[0]
            if kind == 0x06 and not loaded.done():
                loaded.set_result(event.parameters[1] if len(event.parameters) > 1 else 0)
            elif kind == 0x02 and not booted.done():
                booted.set_result(True)

        self.host.on("vendor_event", on_vendor_event)
        saved_on_packet = self.host.on_packet
        self.host.on_packet = self.on_packet
        saved_splitter = self.bulk_as_events()
        try:
            for s in sections:
                await self.send_firmware_data(s.kind, image[s.offset:s.offset + s.size])
            # the payload is a run of commands, sent in groups whose length is a multiple of 4
            boot_address, offset, size = 0, payload, 0
            while offset + size + 3 <= len(image):
                (opcode,) = struct.unpack_from("<H", image, offset + size)
                length = image[offset + size + 2]
                if opcode == intel.HCI_INTEL_WRITE_BOOT_PARAMS_COMMAND:
                    (boot_address,) = struct.unpack_from("<I", image, offset + size + 3)
                size += 3 + length
                if size % 4 == 0:
                    await self.send_firmware_data(0x01, image[offset:offset + size])
                    offset, size = offset + size, 0
            result = await asyncio.wait_for(loaded, DOWNLOAD_TIMEOUT)
            if result != 0:
                raise DriverError(f"the radio refused the firmware (result {result})")
        finally:
            self.restore_bulk(saved_splitter)
            self.host.on_packet = saved_on_packet
        try:
            self.host.send_hci_packet(intel.HCI_Intel_Reset_Command(
                reset_type=0x00, patch_enable=0x01, ddc_reload=0x00, boot_option=0x01, boot_address=boot_address))
            await asyncio.wait_for(booted, BOOT_TIMEOUT)
        finally:
            self.host.remove_listener("vendor_event", on_vendor_event)
        await asyncio.sleep(intel._POST_RESET_DELAY)
        log.info("intel: image booted")

    def bulk_as_events(self):
        """Reassembles the bulk channel as events for the download; returns what to put back."""
        splitters = getattr(self.source, "splitters", None)
        if not isinstance(splitters, dict) or hci.HCI_ACL_DATA_PACKET not in splitters:
            return None
        from bumble.transport.usb import EventPacketSplitter
        saved = splitters[hci.HCI_ACL_DATA_PACKET]
        splitters[hci.HCI_ACL_DATA_PACKET] = EventPacketSplitter(
            lambda packet: self.source.queue_packet(hci.HCI_EVENT_PACKET, packet))
        return saved

    def restore_bulk(self, saved) -> None:
        if saved is not None:
            self.source.splitters[hci.HCI_ACL_DATA_PACKET] = saved

    def on_packet(self, packet: bytes) -> None:
        """Download answers. One secure send at a time, as Linux does: the bootloader advertises more than it handles."""
        event = hci.HCI_Event.from_bytes(packet)
        if not isinstance(event, hci.HCI_Command_Complete_Event) or not self.pending_firmware_load_commands:
            self.host.on_hci_event_packet(event)
            return
        status = getattr(event.return_parameters, "status", hci.HCI_SUCCESS)
        if status != hci.HCI_SUCCESS:
            raise DriverError(f"secure send failed (status {status})")
        self.pending_firmware_load_commands.popleft()
        if not self.pending_firmware_load_commands:
            self.can_send_firmware_load_command.set()


async def hard_reset(transport: str) -> None:
    """Intel Reset (hard): the radio re-enumerates into its bootloader. The transport is closed afterwards."""
    from bumble.host import Host
    from bumble.transport import open_transport
    async with await open_transport(transport) as (source, sink):
        host = Host(source, sink)
        host.send_hci_packet(intel.HCI_Intel_Reset_Command(
            reset_type=0x01, patch_enable=0x01, ddc_reload=0x01, boot_option=0x00, boot_address=0))
        await asyncio.sleep(1)


# ------------------------------------------------------------------ firmware files
def fetch_firmware(name: str, dest: pathlib.Path, base: str = LINUX_FIRMWARE, opener=urllib.request.urlopen) -> list[pathlib.Path]:
    """Downloads <name>.sfi and <name>.ddc (when it exists) from linux-firmware into dest, following its links."""
    def get(url):
        # kernel.org refuses urllib's default user agent
        with opener(urllib.request.Request(url, headers={"User-Agent": "TaDaMoo-bt-intel"})) as r:
            return r.read()

    dest.mkdir(parents=True, exist_ok=True)
    whence = get(base + "WHENCE").decode("utf-8", "replace")
    links = {}
    for line in whence.splitlines():
        if line.startswith("Link: intel/") and " -> " in line:
            src, target = line[len("Link: intel/"):].split(" -> ", 1)
            links[src.strip()] = target.strip()
    got = []
    for suffix in (".sfi", ".ddc"):
        file_name = name + suffix
        real = links.get(file_name, file_name)
        if f"intel/{real}" not in whence and file_name not in links:
            if suffix == ".sfi":
                raise DriverError(f"{file_name} is not in linux-firmware")
            continue
        (dest / file_name).write_bytes(get(base + "intel/" + real))
        got.append(dest / file_name)
    return got


# ------------------------------------------------------------------ command line
async def _probe(transport: str) -> str:
    from bumble.host import Host
    from bumble.transport import open_transport
    async with await open_transport(transport) as (source, sink):
        drv = Driver(Host(source, sink), source)
        record = await drv.read_version_record()
        old = OldVersion.parse(record)
        if old is None:
            v = TlvVersion.parse(record)
            return tlv_firmware_name(v) if v.image_type != IMG_OP else "running"
        if old.fw_variant == FW_VARIANT_OPERATIONAL:
            return "running"
        return old_firmware_name(old, await drv.read_boot_params())


async def _load(transport: str) -> str:
    from bumble.host import Host
    from bumble.transport import open_transport
    async with await open_transport(transport) as (source, sink):
        host = Host(source, sink)
        await host.reset(driver_factory=driver_factory(source))
        address = await host.send_sync_command(hci.HCI_Read_BD_ADDR_Command())
        return str(address.bd_addr)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m voice.callbridge.bt_intel")
    ap.add_argument("action", choices=("probe", "load", "fetch", "reset"))
    ap.add_argument("--transport", default="usb:8087:0026")
    ap.add_argument("--firmware-dir", help="where the firmware files are (BUMBLE_INTEL_FIRMWARE_DIR)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if a.firmware_dir:
        os.environ[intel.INTEL_FIRMWARE_DIR_ENV] = a.firmware_dir
    if a.action == "reset":
        asyncio.run(asyncio.wait_for(hard_reset(a.transport), 15))
        print("reset")
    elif a.action == "probe":
        print(asyncio.run(asyncio.wait_for(_probe(a.transport), 15)))
    elif a.action == "load":
        print(asyncio.run(asyncio.wait_for(_load(a.transport), 60)))
    else:
        name = asyncio.run(asyncio.wait_for(_probe(a.transport), 15))
        if name == "running":
            print("firmware already running; nothing to fetch")
            return 0
        dest = pathlib.Path(a.firmware_dir) if a.firmware_dir else intel.intel_firmware_dir()
        for p in fetch_firmware(name, dest):
            print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
