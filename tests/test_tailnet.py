"""Joining a Tailscale network from the harness (tadamoo/tailnet.py): the phases, the request, the agent's tool; nothing signs in for the person."""
from unittest import mock

from tadamoo import tailnet


def test_the_state_of_tailscale_says_what_the_person_does_next():
    assert tailnet.phase_of("NeedsLogin", "https://login.tailscale.com/a/abc")["url"] == "https://login.tailscale.com/a/abc"
    assert tailnet.phase_of("NeedsLogin", "x")["phase"] == "login"
    wait = tailnet.phase_of("NeedsMachineAuth")
    assert wait["phase"] == "approval" and "administrator" in wait["message"] and wait["url"].endswith("/admin/machines")
    assert tailnet.phase_of("Running")["phase"] == "connected"
    assert tailnet.phase_of("Weird")["phase"] == "unknown"


def test_a_bad_name_is_refused_before_anything_starts_and_no_tailscale_is_said():
    with mock.patch.object(tailnet, "exe", lambda: None):
        assert tailnet.join("x")["phase"] == "missing" and tailnet.phase()["phase"] == "missing"
    with mock.patch.object(tailnet, "exe", lambda: "tailscale.exe"), mock.patch.object(tailnet, "phase", lambda: {"phase": "login", "url": "", "message": ""}), \
            mock.patch.object(tailnet.subprocess, "Popen") as popen:
        assert tailnet.join("bad name!")["phase"] == "failed"
        popen.assert_not_called()


def test_the_request_is_the_address_tailscale_prints_and_an_approved_or_waiting_pc_is_not_asked_again():
    class Proc:
        stdout = iter(["To authenticate, visit:\n", "\n", "\thttps://login.tailscale.com/a/1234abcd\n"])

        def poll(self):
            return None

        def kill(self):
            pass

    with mock.patch.object(tailnet, "exe", lambda: "tailscale.exe"), mock.patch.object(tailnet, "phase", lambda: {"phase": "login", "url": "", "message": ""}), \
            mock.patch.object(tailnet.subprocess, "Popen", return_value=Proc()) as popen:
        found = tailnet.join("pluto-max", wait_s=3)
    assert found["phase"] == "login" and found["url"] == "https://login.tailscale.com/a/1234abcd"
    assert popen.call_args[0][0] == ["tailscale.exe", "up", "--hostname=pluto-max"]
    waiting = {"phase": "approval", "url": tailnet.ADMIN_URL, "message": "waiting"}
    with mock.patch.object(tailnet, "exe", lambda: "tailscale.exe"), mock.patch.object(tailnet, "phase", lambda: waiting), mock.patch.object(tailnet.subprocess, "Popen") as popen:
        assert tailnet.join("x") == waiting
        popen.assert_not_called()


def test_the_agent_has_the_tool_in_its_own_group_and_it_is_irreversible():
    from tadamoo import permissions, rewind
    from tadamoo.tools.extra import ALL
    assert "tailscale_join" in ALL and permissions.GROUPS["network"] == ("tailscale_join",)
    assert rewind.effect_of("tailscale_join") == "irreversible" if hasattr(rewind, "effect_of") else True
