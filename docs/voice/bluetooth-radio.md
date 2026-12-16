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

## Driver

The call's audio crosses the radio's isochronous USB endpoints. WinUSB does not carry them continuously (a short burst, then nothing),
so a radio that carries calls needs libusbK, the driver Zadig and libwdi install. The WinUSB step of setup above is therefore not
enough for the audio; moving it to libusbK is not done yet. The PC's own Bluetooth is never touched: only a radio on that driver can be
opened, and `bt_radio` names which one.

## Realtek

`voice/callbridge/bt_realtek.py` makes Bumble's Realtek driver work on the common dongles: it reads both firmware layouts (the older
one and the newer sectioned one), asks the chip for its ROM version and key id, and loads the file in 252-byte pieces; the radio need not
be in Bumble's list of USB ids. The firmware file of the chip goes in the radio's folder (below). A radio that already runs its firmware is
left as it is. CSR radios need no firmware.

    python -m voice.callbridge.bt_realtek probe|load [--transport usb:VID:PID] [--firmware-dir DIR]

## Which phone

The radio knows the phones paired with it (`bluetooth/keys.json`, the pairing keys Bumble keeps) and the one on the line. When the hands-free link
comes up it asks the phone for its name and keeps it in `bluetooth/phones.json`, so the list shows the name when the phone is away.
`GET /call/phone` gives the radio, the phone on the line (address, name) and the list; Settings > Voice > Phone calls shows it and the person chooses:

- **Automatic** (no address): the phone that connects is the one used. When none has connected the radio calls the paired phones one after the other at each quiet
  spell, the one that was on the line last first.
- **A phone chosen** (`bluetooth_phone`): the radio calls only that one. The choice is read while the radio runs, with no restart.

The old phone is not forgotten when a new one is paired: both stay in the list. With adb as the control (no radio of its own) the phone is the first on the cable.

## The phone line

`voice/callbridge/bumble_phone.py` (`BumblePhone`) presents the radio as a hands-free to the phone. It is the phone CallBridge talks to
(dial with `ATD`, answer, hang up, the state from the phone's call indicators: no adb) and the audio of the call (`audio_io()`, 8 kHz).
Settings > Voice > Phone calls > Bluetooth radio switches it on: off, automatic (the only radio that can be opened) or `VID:PID`,
with the phone's Bluetooth address when the radio should connect by itself.

- **The radio's folder** is `bluetooth/` in the app's data folder: `keys.json` is the pairing with the phone (made once, from the phone),
  `firmware/` holds the firmware file the chip needs.
- **The link.** The phone connects to a radio it knows. When it does not, the radio calls the phone after a short quiet spell, with a time
  limit on every step; the link is authenticated and encrypted before the phone is asked for its hands-free channel, and a link
  the phone is making is never cancelled by a call of the radio's own.
- **The audio.** The controller takes SCO packets of exactly 48 bytes; they are written as isochronous transfers queued back to back
  (`usb_sco.py`) and paced by the PC's clock, with the radio's own counts correcting the drift, because the radio hands over what it
  received in batches. The link is accepted with the classic accept and the HFP S4 settings (latency 12 ms, retransmissions on, EV3 and
  2-EV3): left to the peer, it comes up without retransmissions.
- **A phone that keeps the audio.** When a call this radio placed or answered has no audio here after a few seconds, the radio asks the phone once
  to move it (`AT+BCC`).
- **The first reset** of a radio can go unanswered; the radio is opened again and the reset repeated.
