import json
from pathlib import Path
from tadamoo import stack

def test_the_browser_is_visible_only_when_browser_json_says_so(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr("tadamoo.desktop.outside_desktop", lambda: True)
    monkeypatch.setattr("tadamoo.desktop.bridge.call", lambda op, args=None, timeout=0: calls.append((op, args)))
    monkeypatch.setattr("tadamoo.browser.find_browser", lambda explicit="": "C:/chrome.exe")
    assert stack._visible_browser(tmp_path, None, wait=0.1) == ""                         # no browser.json: invisible
    (tmp_path / "browser.json").write_text(json.dumps({"visible": False}), encoding="utf-8")
    assert stack._visible_browser(tmp_path, None, wait=0.1) == "" and not calls
    (tmp_path / "browser.json").write_text(json.dumps({"visible": True}), encoding="utf-8")
    monkeypatch.setattr(stack, "VISIBLE_BROWSER_PORT", 59)                                 # nothing answers there
    assert stack._visible_browser(tmp_path, None, wait=0.1) == ""
    assert calls and calls[0][0] == "run_visible" and calls[0][1]["command"][0] == "C:/chrome.exe"   # started in the person's session by the helper
    assert "--remote-debugging-port=59" in calls[0][1]["command"]
