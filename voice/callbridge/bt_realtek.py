"""Bumble driver additions for Realtek USB Bluetooth radios: the firmware format Bumble does not read, and radios that are not in its USB list.

Bumble's Realtek driver (bumble.drivers.rtk) reads the old firmware file, the one that starts with "Realtech". The newer packs, and the driver packages of the
radios sold today, carry the second format, which starts with "RTBTCore": after a header of 20 bytes (signature, firmware version, number of sections) come
sections {opcode, length, data}; the patch sections hold {count, reserved} and then subsections {eco, priority, 2 bytes, length, data}. This follows what
Linux's btrtl does: a radio takes the subsections of its ROM version (eco = ROM version + 1; the security ones only when the radio's key id is not zero and
equals theirs), in priority order, joined. The tail of 7 bytes is not part of any section. Downloading is the same as for the old format.

install() makes Bumble's driver read both formats. driver_factory() is the factory to give Host.reset(): it reads the radio's key id and then lets Bumble's
driver do its usual work, without asking for the radio's USB id to be in Bumble's list. The firmware file is named as Bumble expects (rtl8761bu_fw.bin for
the RTL8761B family) and sits in BUMBLE_RTK_FIRMWARE_DIR or Bumble's own firmware folder.

    python -m voice.callbridge.bt_realtek probe|load [--transport usb:37ad:0600]
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import struct

from bumble import hci
from bumble.drivers import rtk

log = logging.getLogger(__name__)

SIGNATURE_V2 = b"RTBTCore"
HEADER_V2 = 20                     # signature 8, firmware version 8, number of sections 4
TAIL_V2 = 7                        # after the sections: the extension signature and what goes with it
PATCH_SNIPPETS, PATCH_DUMMY_HEADER, PATCH_SECURITY_HEADER = 1, 2, 3
READ_REG16 = 0xFC61                # the vendor command that reads a 16-bit register
SECURITY_PROJECT = bytes([0x10, 0xA4, 0xAD, 0x00, 0xB0])      # the register that holds the key id


class FirmwareV2:
    """The same shape as bumble.drivers.rtk.Firmware: patches is a list of (eco, patch bytes), the radio picks the one of its ROM version + 1."""

    def __init__(self, data: bytes, key_id: int = 0) -> None:
        if not data.startswith(SIGNATURE_V2):
            raise rtk.RtkFirmwareError("Firmware does not start with the RTBTCore signature")
        if len(data) < HEADER_V2 + TAIL_V2:
            raise rtk.RtkFirmwareError("Firmware too short")
        self.project_id = 0
        self.version, = struct.unpack_from("<I", data, 8)
        sections, = struct.unpack_from("<I", data, 16)
        body, offset = data[:len(data) - TAIL_V2], HEADER_V2
        by_eco: dict[int, list[tuple[int, bytes]]] = {}
        for _ in range(sections):
            if offset + 8 > len(body):
                break
            opcode, length = struct.unpack_from("<II", body, offset)
            offset += 8
            if offset + length > len(body):
                raise rtk.RtkFirmwareError("Firmware too short")
            section, offset = body[offset:offset + length], offset + length
            if opcode not in (PATCH_SNIPPETS, PATCH_DUMMY_HEADER, PATCH_SECURITY_HEADER) or len(section) < 4:
                continue
            if opcode == PATCH_SECURITY_HEADER and not key_id:
                continue                                   # a radio with no key id ignores the security headers
            count, = struct.unpack_from("<H", section, 0)
            at = 4
            for _ in range(count):
                if at + 8 > len(section):
                    break
                eco, priority, third, _fourth, size = struct.unpack_from("<BBBBI", section, at)
                at += 8
                if at + size > len(section):
                    break
                payload, at = section[at:at + size], at + size
                if opcode == PATCH_SECURITY_HEADER and third != key_id:      # for these the third byte is the key id
                    continue
                subsections = by_eco.setdefault(eco, [])
                place = next((i for i, (p, _) in enumerate(subsections) if p >= priority), len(subsections))     # ahead of the first of equal or higher priority
                subsections.insert(place, (priority, payload))
        if not by_eco:
            raise rtk.RtkFirmwareError("No patch in the firmware")
        self.patches = [(eco, b"".join(p for _, p in subsections)) for eco, subsections in sorted(by_eco.items())]


class Firmware:
    """Bumble's Firmware reader, taught the second format: the signature says which one a file is. key_id is the radio's, read before the download."""

    key_id = 0

    def __new__(cls, data: bytes):
        return FirmwareV2(data, cls.key_id) if data.startswith(SIGNATURE_V2) else _BumbleFirmware(data)


_BumbleFirmware = rtk.Firmware


def install() -> None:
    """Bumble's Realtek driver reads firmware through rtk.Firmware: from here on it reads both formats."""
    rtk.Firmware = Firmware


async def read_key_id(host) -> int:
    """The radio's key id (0 for most): which of the security patches, if the file has any, are for it."""
    command = hci.HCI_Packet.from_bytes(bytes([0x01, READ_REG16 & 0xFF, READ_REG16 >> 8, len(SECURITY_PROJECT)]) + SECURITY_PROJECT)
    response = await host.send_sync_command_raw(command)
    data = bytes(response.return_parameters)
    return data[1] if len(data) >= 3 and data[0] == hci.HCI_SUCCESS else 0


def driver_factory(firmware_dir: str | None = None):
    """The factory for Host.reset(): the radio need not be in Bumble's list of USB ids. A radio that already runs its firmware is left as it is."""
    install()
    if firmware_dir:
        os.environ[rtk.RTK_FIRMWARE_DIR_ENV] = str(firmware_dir)

    async def factory(host):
        await host.send_sync_command(hci.HCI_Reset_Command(), response_timeout=rtk.Driver.POST_RESET_DELAY)
        host.ready = True                                  # until it is set the host holds back every other command, as Bumble's own driver does after its reset
        Firmware.key_id = await read_key_id(host)
        return await rtk.Driver.for_host(host, force=True)
    return factory


async def probe(transport: str) -> None:
    from bumble.host import Host
    from bumble.transport import open_transport

    async def none(_host):
        return None
    async with await open_transport(transport) as (source, sink):
        host = Host(source, sink)
        await asyncio.wait_for(host.reset(driver_factory=none), timeout=30)
        version = (await host.send_sync_command_raw(hci.HCI_Read_Local_Version_Information_Command())).return_parameters
        rom = (await host.send_sync_command_raw(rtk.HCI_RTK_Read_ROM_Version_Command())).return_parameters
        info = rtk.Driver.find_driver_info(version.hci_version, version.hci_subversion, version.lmp_subversion)
        print(f"company 0x{version.company_identifier:04X}  lmp subversion 0x{version.lmp_subversion:04X}  hci version 0x{version.hci_version:02X}  "
              f"hci revision 0x{version.hci_subversion:04X}  rom version {getattr(rom, 'version', '?')}  key id {await read_key_id(host)}")
        print("Bumble's row:", info.fw_name if info else "none (the radio may already run its firmware)")


async def load(transport: str, firmware_dir: str | None) -> None:
    from bumble.host import Host
    from bumble.transport import open_transport
    async with await open_transport(transport) as (source, sink):
        host = Host(source, sink)
        await asyncio.wait_for(host.reset(driver_factory=driver_factory(firmware_dir)), timeout=120)
        version = (await host.send_sync_command_raw(hci.HCI_Read_Local_Version_Information_Command())).return_parameters
        address = (await host.send_sync_command_raw(hci.HCI_Read_BD_ADDR_Command())).return_parameters.bd_addr
        print(f"radio up: hci revision 0x{version.hci_subversion:04X}  lmp subversion 0x{version.lmp_subversion:04X}  address {address}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=("probe", "load"))
    ap.add_argument("--transport", default="usb:37ad:0600")
    ap.add_argument("--firmware-dir", default=None)
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    asyncio.run(probe(a.transport) if a.command == "probe" else load(a.transport, a.firmware_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
