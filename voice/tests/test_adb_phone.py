"""callbridge/adb_phone.py: the call control through adb, against a fake adb that only answers and records. No phone, no call."""
import pytest

from callbridge import adb_phone as ap
from callbridge.config import Config
from callbridge.phone_client import PhoneError, PhoneUnreachable

IDLE = "  Phone Id=0\n  mCallState=0\n  mRingingCallState=0\n  mForegroundCallState=0\n  mBackgroundCallState=0\n  mCallIncomingNumber=\n"
RINGING = "  Phone Id=0\n  mCallState=1\n  mRingingCallState=5\n  mForegroundCallState=0\n  mBackgroundCallState=0\n  mCallIncomingNumber=+393331234567\n"
DIALING = "  Phone Id=0\n  mCallState=2\n  mRingingCallState=0\n  mForegroundCallState=3\n  mBackgroundCallState=0\n"
ACTIVE = "  Phone Id=0\n  mCallState=2\n  mRingingCallState=0\n  mForegroundCallState=1\n  mBackgroundCallState=0\n"


class FakeAdb:
    def __init__(self, devices=(), connectable=()):
        self.devices = dict(devices)
        self.connectable = set(connectable)
        self.registry = IDLE
        self.ip = "3: tun0    inet 100.101.102.103/32 scope global tun0\n2: wlan0    inet 192.168.1.20/24 scope global wlan0"
        self.mdns = ""
        self.calls = []

    def __call__(self, cmd, timeout):
        args = cmd[1:]
        self.calls.append(args)
        if args == ["devices"]:
            return 0, "List of devices attached\n" + "".join(f"{s}\t{st}\n" for s, st in self.devices.items())
        if args == ["mdns", "services"]:
            return 0, "List of discovered mdns services\n" + self.mdns
        if args[0] == "connect":
            if args[1] in self.connectable:
                self.devices[args[1]] = "device"
                return 0, f"connected to {args[1]}"
            return 1, f"failed to connect to {args[1]}"
        rest = args[2:]
        if rest[0] == "tcpip":
            return 0, "restarting in TCP mode port: 5555"
        assert rest[0] == "shell"
        sh = rest[1:]
        if sh[:2] == ["dumpsys", "telephony.registry"]:
            return 0, self.registry
        if sh[:2] == ["ip", "-4"]:
            return 0, self.ip
        if sh[:1] == ["getprop"]:
            return 0, "SM-S938B"
        if sh[:3] == ["settings", "get", "secure"]:
            return 0, "Galaxy S25 Ultra"
        if sh[:2] == ["am", "start"]:
            return 0, "Starting: Intent { act=android.intent.action.CALL }"
        return 0, ""


def phone(fake, tmp_path, **cfg):
    c = Config()
    c.adb_exe = __file__                     # any existing file stands for adb
    for k, v in cfg.items():
        setattr(c, k, v)
    clock = [1000.0]
    p = ap.AdbPhoneControl(c, runner=fake, clock=lambda: clock[0], state_file=tmp_path / "adb.json")
    p.clock = clock
    return p


def test_the_registry_reads_idle_ringing_dialing_and_active():
    assert ap.parse_registry(IDLE) == {"state": "IDLE", "number": ""}
    assert ap.parse_registry(RINGING) == {"state": "RINGING", "number": "+393331234567"}
    assert ap.parse_registry(DIALING)["state"] == "DIALING"
    assert ap.parse_registry(ACTIVE)["state"] == "OFFHOOK"
    assert ap.parse_registry("mCallState=2\n")["state"] == "OFFHOOK"          # no precise state: the simple one
    assert ap.parse_registry("mPreciseCallState=Ringing call state: 0, Foreground call state: 4, Background call state: 0")["state"] == "DIALING"


def test_two_sims_take_the_busiest_line():
    assert ap.parse_registry(IDLE + "\n" + RINGING.replace("Phone Id=0", "Phone Id=1"))["state"] == "RINGING"


def test_the_cable_comes_first_and_teaches_the_tailscale_address(tmp_path):
    fake = FakeAdb({"R5CX123": "device", "100.101.102.103:5555": "offline"})
    p = phone(fake, tmp_path)
    assert p.locate() == "R5CX123"
    assert ["-s", "R5CX123", "tcpip", "5555"] in fake.calls
    assert p.address() == "100.101.102.103:5555"
    fake.calls.clear()
    p.locate()                                                              # not again at every look
    assert ["-s", "R5CX123", "tcpip", "5555"] not in fake.calls


def test_without_the_cable_the_network_address_is_connected(tmp_path):
    fake = FakeAdb({}, connectable={"100.101.102.103:5555"})
    p = phone(fake, tmp_path, phone_adb_address="100.101.102.103")
    assert p.locate() == "100.101.102.103:5555"
    assert ["connect", "100.101.102.103:5555"] in fake.calls


def test_a_phone_that_does_not_answer_is_retried_later_by_the_polls_but_at_once_by_an_action(tmp_path):
    fake = FakeAdb({})
    p = phone(fake, tmp_path, phone_adb_address="10.0.0.9:37000")
    assert not p.health()
    fake.calls.clear()
    assert not p.health()
    assert not any(c[0] == "connect" for c in fake.calls)                 # inside the pause
    with pytest.raises(PhoneUnreachable):
        p.hangup()
    assert ["connect", "10.0.0.9:37000"] in fake.calls


def test_wireless_debugging_is_found_in_the_local_network_and_teaches_the_tailscale_port(tmp_path):
    fake = FakeAdb({}, connectable={"192.168.1.20:38639", "100.101.102.103:38639"})
    fake.mdns = "adb-R5CX123-ab12cd\t_adb-tls-connect._tcp\t192.168.1.20:38639\n"
    p = phone(fake, tmp_path)
    assert p.locate() == "192.168.1.20:38639"
    assert ["connect", "192.168.1.20:38639"] in fake.calls
    assert p.address() == "100.101.102.103:38639"
    fake.calls.clear()
    assert p.locate() == "192.168.1.20:38639"                               # already connected: no new connect
    assert not any(c[0] == "connect" for c in fake.calls)
    fake.devices.clear()
    fake.mdns = ""                                                          # away from home: the Tailscale address
    assert p.locate() == "100.101.102.103:38639"


def test_the_known_wireless_phone_is_preferred(tmp_path):
    fake = FakeAdb({}, connectable={"192.168.1.30:40000", "192.168.1.20:38639"})
    fake.mdns = ("adb-OTHER-1\t_adb-tls-connect._tcp\t192.168.1.30:40000\n"
                 "adb-R5CX123-ab12cd\t_adb-tls-connect._tcp\t192.168.1.20:38639\n"
                 "adb-R5CX123-ab12cd\t_adb-tls-pairing._tcp\t192.168.1.20:41000\n")
    p = phone(fake, tmp_path)
    p._save(mdns="adb-R5CX123-ab12cd")
    assert p.locate() == "192.168.1.20:38639"
    assert ap.parse_mdns(fake.mdns) == [("adb-OTHER-1", "192.168.1.30:40000"), ("adb-R5CX123-ab12cd", "192.168.1.20:38639")]


def test_an_unauthorized_phone_says_what_to_do(tmp_path):
    p = phone(FakeAdb({"R5CX123": "unauthorized"}), tmp_path)
    with pytest.raises(PhoneUnreachable, match="debug USB"):
        p.locate()


def test_status_gives_the_direction_the_bridge_waits_for(tmp_path):
    fake = FakeAdb({"R5CX123": "device"})
    p = phone(fake, tmp_path, phone_adb_address="R5CX123")
    fake.registry = RINGING
    st = p.status()
    assert (st["state"], st["direction"], st["number"]) == ("RINGING", "INCOMING", "+393331234567")
    fake.registry = ACTIVE
    st = p.status()
    assert (st["direction"], st["number"]) == ("INCOMING", "+393331234567")
    fake.registry = IDLE
    st = p.status()
    assert (st["state"], st["direction"], st["number"]) == ("IDLE", "", "")
    p.call("+39 02 1234567")
    fake.registry = DIALING
    st = p.status()
    assert (st["state"], st["direction"]) == ("DIALING", "OUTGOING")


def test_call_answer_and_hangup_are_the_android_commands(tmp_path):
    fake = FakeAdb({"R5CX123": "device"})
    p = phone(fake, tmp_path, phone_adb_address="R5CX123")
    p.call("*123#")
    p.answer()
    p.hangup()
    shells = [c[3:] for c in fake.calls if c[:1] == ["-s"] and c[2] == "shell"]
    assert ["am", "start", "-a", "android.intent.action.CALL", "-p", "com.android.server.telecom", "-d", "'tel:*123%23'"] in shells
    assert ["input", "keyevent", "KEYCODE_CALL"] in shells
    assert ["input", "keyevent", "KEYCODE_ENDCALL"] in shells


def test_a_number_with_other_characters_is_refused_before_adb(tmp_path):
    fake = FakeAdb({"R5CX123": "device"})
    p = phone(fake, tmp_path)
    for bad in ("123; reboot", "'1'", "", "12a"):
        with pytest.raises(PhoneError):
            p.call(bad)
    assert not any("am" in c for c in fake.calls)


def test_the_bluetooth_name_comes_from_the_phone_unless_forced(tmp_path):
    p = phone(FakeAdb({"R5CX123": "device"}), tmp_path, phone_adb_address="R5CX123")
    assert p.bt_name == "Galaxy S25 Ultra"
    assert phone(FakeAdb({}), tmp_path, phone_bt_name="Mio").bt_name == "Mio"


def test_the_choice_follows_phone_control():
    c = Config()
    c.phone_control = "adb"
    assert isinstance(ap.make_phone(c), ap.AdbPhoneControl)
    c.phone_control = "auto"
    assert isinstance(ap.make_phone(c), ap.AutoPhone)


def test_auto_uses_adb_when_it_sees_the_phone_and_the_app_otherwise(tmp_path):
    class App:
        def health(self):
            return True

        def status(self):
            return {"state": "IDLE", "source": "app"}
    adb = phone(FakeAdb({"R5CX123": "device"}), tmp_path, phone_adb_address="R5CX123")
    assert "source" not in ap.AutoPhone(Config(), adb=adb, app=App()).status()
    assert ap.AutoPhone(Config(), adb=phone(FakeAdb({}), tmp_path), app=App()).status()["source"] == "app"


def test_the_address_gets_the_default_port():
    assert ap._with_port("100.1.2.3") == "100.1.2.3:5555"
    assert ap._with_port("100.1.2.3:41234") == "100.1.2.3:41234"
    assert ap._with_port("[fd7a::1]") == "[fd7a::1]:5555"
    assert ap.tailscale_ip("inet 10.0.0.2/24\ninet 100.64.0.23/32") == "100.64.0.23"
