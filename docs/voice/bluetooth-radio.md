# The phone line's Bluetooth radio

The phone line can drive a Bluetooth radio of its own through Bumble (Google, Apache 2.0) instead of Windows' Bluetooth
stack. That radio leaves Windows: it runs on Windows' own WinUSB driver, and Bumble talks HCI to it over USB.

## Choosing the radio (setup)

`TaDaMooSetup.exe` looks for the supported radios (`tools/windows/setup/BluetoothRadio.cs`) and asks before changing anything:
a radio Windows does not use is offered first; when there is only one, the question says that Windows loses its Bluetooth.
On a yes it installs `winusb.inf` on that radio the way Device Manager's "Have Disk" does (the device moves to the USBDevice
class first): no INF of ours, nothing to sign, no certificate. `--phone-radio none|INSTANCE-ID` answers without the question;
with `--no-ui` and no answer nothing changes. To give the radio back: Device Manager, uninstall the device, scan for
hardware changes (`BluetoothRadio.GiveBack` does the same).

## Firmware (Intel)

Intel radios start in their bootloader at every power-on, so the firmware is loaded each time the radio is opened.
`voice/callbridge/bt_intel.py` is the Bumble driver; it follows Linux's btintel for every family:

- variants 0x0b-0x14 (8260/8265, 9260, 9560, AX200, AX201 on older platforms): 9-byte version record, RSA image
  `ibt-<variant>-<dev revid>` or `ibt-<variant>-<hw revision>-<fw revision>`;
- variants 0x17-0x1d (AX210, AX211, AX201 on chipset CNVi, BE200): TLV records, RSA or ECDSA header by the radio's secure-boot
  engine, `ibt-<cnvi>-<cnvr>`;
- variants 0x1e onwards (Blazar and later): an intermediate image `ibt-<cnvi>-<cnvr>-iml` first, then the operational one,
  hybrid ECDSA+LMS header when the image has it.

The USB ids are the ones Linux's btusb loads this way (`USB_PRODUCTS`). The legacy-ROM radios (7260, 7265, 3168) patch
differently and are not covered. A missing firmware file is downloaded from linux-firmware into Bumble's firmware folder,
following that repository's links; `BUMBLE_INTEL_FIRMWARE_DIR` names another folder and turns the download off.

Two things differ from Bumble's own Intel driver: its USB transport reassembles the bulk channel as ACL data, while in the
bootloader the radio answers there with events, so during a download that channel is reassembled as events; and the
secure sends go one at a time, because the bootloader advertises more commands in flight than it handles.

    python -m voice.callbridge.bt_intel probe|load|fetch|reset [--transport usb:8087:0026] [--firmware-dir DIR]

Tried on a real radio: the AX201 of an ASUS TUF B760M-PLUS WIFI D4 (chipset CNVi, variant 0x19, `ibt-1040-4150`).
The other families follow Linux's code and have not met a radio yet.
