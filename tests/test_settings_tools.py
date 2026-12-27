"""The settings dictionary and the tools that change a setting from a conversation (docs/setting-dictionary.md)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from tadamoo import awareness, settings_book as sb
from tadamoo.integrations._http import ServiceError
from tadamoo.integrations.settings_tools import PROMPT_LINE, register_settings_tools
from tadamoo.permissions import PermissionLevel, PermissionManager
from tadamoo.tools.registry import EffectClass, ToolRegistry

ROOT = Path(__file__).resolve().parents[1]


class Fake:
    """The server's routes a few settings use."""

    def __init__(self) -> None:
        self.wake = {"action": "off", "sensitivity": 0.5}
        self.presets = [{"name": "Machine Default", "id": "machine", "settings": {"system": "Be kind."}}]
        self.levels = {"chat": "default"}
        self.sent = []

    def call(self, method, path, payload=None):
        if method == "POST":
            self.sent.append((path, payload))
        if path == "/api/voice/wake":
            self.wake.update(payload or {})
            return dict(self.wake)
        if path == "/api/profiles":
            if payload and payload["kind"] == "inference":
                self.presets[0]["settings"] = payload["settings"]
            return {"inference": self.presets, "load": [{"name": "Valori sicuri", "builtin": True, "default": True, "values": {"engine.kv": "nvfp4"}}, {"name": "Mine", "values": {"engine.kv": "int8"}}]}
        if path == "/api/inference/profiles":
            return {"profiles": [{**p, "functions": []} for p in self.presets]}
        if path == "/api/inference/component/session/abc":
            return {"settings": {"temperature": 0.3}, "functions": []}
        if path == "/api/permission-level":
            if payload:
                self.levels[payload["channel"]] = payload["level"]
            return {"levels": self.levels}
        raise ServiceError("not_found", path)


def tools(fake):
    reg = ToolRegistry()
    register_settings_tools(reg, fake, lambda: "abc")
    return reg


def test_the_dictionary_is_what_the_program_says():
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "settings" / "gen.py"), "--check"], capture_output=True, text=True, cwd=ROOT, encoding="utf-8", errors="replace")
    assert out.returncode == 0, out.stdout + out.stderr


def test_every_setting_says_what_it_is_its_limits_its_file_and_how_it_is_changed():
    book = sb.load()
    assert len(book) > 550
    for e in book.values():
        assert e.name and e.what and e.tags and e.file and e.who in sb.WHO and e.page, e.id
        assert e.who == "person" or (e.read and e.write.startswith("/api/") and e.body and e.applies and sb.describe(e.kind)), e.id


def test_no_inference_setting_and_no_load_setting_is_forgotten():
    from serve import engines, profiles, settings
    have = set(sb.load())
    keys = {e.base for e in sb.load().values() if e.body == "$PRESET"}
    assert set(profiles.INFERENCE_KEYS) <= keys
    assert {f"load.{s}.{k}" for s, k in settings.LOADER_FIELDS} <= have
    assert {"strata." + c for c in engines.controls("strata")} <= have


@pytest.mark.parametrize("words, wanted", [("voice wake sensitivity", "voice.wake.sensitivity"), ("temperatura", "chat.temperature"), ("lingua dell'app", "app.lang"), ("phone rings", "phone.answer_after_rings"),
                                           ("modello di sintesi vocale", "voice.model.tts"), ("livello di permesso voce", "permission.voice"), ("strata context", "strata.max_context"), ("crea personalità", "personality.create")])
def test_a_setting_is_found_by_plain_words_in_both_languages(words, wanted):
    assert wanted in [e.id for e in sb.search(sb.load(), words)][:8]


def test_a_tag_narrows_the_search():
    found = sb.search(sb.load(), tag="#phone", limit=100)
    assert found and all(any(t.startswith("phone") for t in e.tags) for e in found)


def test_a_change_goes_through_the_servers_route_and_says_old_and_new():
    fake = Fake()
    said = tools(fake).execute("settings_change", {"id": "voice.wake.sensitivity", "value": 0.7})
    assert "0.5 -> 0.7" in said and "voice.json" in said and fake.sent == [("/api/voice/wake", {"sensitivity": 0.7})]


def test_a_value_beyond_the_limits_is_not_sent():
    fake = Fake()
    said = tools(fake).execute("settings_change", {"id": "voice.wake.sensitivity", "value": 7})
    assert "from 0.05 to 0.95" in said and not fake.sent


def test_an_inference_setting_keeps_the_rest_of_the_preset():
    fake = Fake()
    tools(fake).execute("settings_change", {"id": "chat.temperature", "value": 0.4})
    assert fake.presets[0]["settings"] == {"system": "Be kind.", "temperature": 0.4}
    tools(fake).execute("settings_change", {"id": "chat.temperature", "value": 0.3, "target": "conversation"})
    assert fake.sent[-1] == ("/api/inference/component/session/abc", {"set": {"temperature": 0.3}})


def test_a_built_in_load_profile_is_copied_not_changed():
    fake = Fake()
    reg = tools(fake)
    assert "built in" in reg.execute("settings_change", {"id": "load.engine.kv", "value": "fp16"}) and not fake.sent
    settings = sb.Settings(fake.call)
    settings._send(settings.entry("load.engine.kv"), "fp16", "Longer")
    assert fake.sent[-1][1]["name"] == "Longer" and fake.sent[-1][1]["values"] == {"engine.kv": "fp16"}


def test_what_widens_the_agents_reach_asks_and_what_is_the_persons_is_refused():
    fake = Fake()
    reg = tools(fake)
    assert "settings_change_confirmed" in reg.execute("settings_change", {"id": "permission.chat", "value": "auto"}) and not fake.sent
    assert "default" in reg.execute("settings_change_confirmed", {"id": "permission.chat", "value": "auto"}) and fake.levels["chat"] == "auto"
    for name in ("settings_change", "settings_change_confirmed"):
        assert "only by the person" in reg.execute(name, {"id": "person.server_key", "value": "x"})
    book = sb.load()
    for ident in ("phone.outgoing_approval", "chat_access.autonomy", "checks.verify_commands", "media.image_python", "capabilities.skill_dirs", "terminal.server", "provider.chat", "contacts.groups", "darkweb.darkweb"):
        assert book[ident].who == "ask", ident
    assert book["memory_cloud.cloud_ok"].who == "person"


def test_the_permissions_of_the_tools():
    asked = []
    pm = PermissionManager(level=PermissionLevel.DEFAULT, confirm_callback=lambda *a, **k: asked.append(a) or False)
    assert pm.evaluate("settings_change", EffectClass.REVERSIBLE, {"id": "app.lang", "value": "en"})[0] and not asked
    assert not pm.evaluate("settings_change_confirmed", EffectClass.IRREVERSIBLE, {"id": "permission.chat", "value": "auto"})[0] and len(asked) == 1
    pm.two.note_untrusted("browse_url")                      # a page was read: its words must not end up in the settings unseen
    assert not pm.evaluate("settings_change", EffectClass.REVERSIBLE, {"id": "chat.system", "value": "x"})[0] and len(asked) == 2


def test_the_prompt_points_to_the_dictionary_only_with_the_tools():
    assert awareness.settings_line(["read_file"]) == "" and awareness.settings_line(["settings_change"]) == PROMPT_LINE
    assert "docs/setting-dictionary.md" in PROMPT_LINE and sb.BOOK.is_file()


def test_what_was_made_comes_back_with_its_id():
    view = {"groups": [{"id": "g1", "name": "Work"}, {"id": "g2", "name": "Family"}], "contacts": []}
    assert sb.named_row(view, {"action": "add", "name": "Family"}) == {"id": "g2", "name": "Family"}
    assert sb.named_row(view, {"action": "add", "name": "Nobody"}) == {} and sb.named_row(None, {"name": "x"}) == {}
