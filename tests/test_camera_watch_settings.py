"""The Smart Home settings document: what `clean` keeps, drops and fills in, and the file written by `save`."""
import json

from tadamoo.camera_watch import settings

URL = "rtsp://192.168.50.236:554/live/ch0"


def test_an_empty_document_is_complete_and_nothing_is_on():
    d = settings.clean({})
    assert d["cameras"] == [] and d["watch"]["on"] is False and d["alarm"]["armed"] is False
    assert d["alarm"]["emergency_call"]["enabled"] is False and d["alarm"]["emergency_call"]["number"] == "112"
    assert d["alarm"]["emergency_call"]["confirm"] == {"required": False, "timeout_s": 60, "on_timeout": "call"}


def test_a_camera_needs_an_rtsp_address_and_gets_an_id():
    d = settings.clean({"cameras": [{"url": URL, "name": "Ingresso"}, {"url": "http://x/y"}, {"url": "rtsp://a b"}, "no"]})
    assert [c["name"] for c in d["cameras"]] == ["Ingresso"] and d["cameras"][0]["id"].startswith("cam") and d["cameras"][0]["enabled"] is True


def test_two_cameras_never_share_an_id():
    d = settings.clean({"cameras": [{"id": "a", "url": URL}, {"id": "a", "url": URL}]})
    assert len({c["id"] for c in d["cameras"]}) == 2


def test_the_emergency_call_needs_an_address_and_the_owner_call_a_number():
    d = settings.clean({"alarm": {"emergency_call": {"enabled": True}, "owner_call": {"enabled": True}}})
    assert d["alarm"]["emergency_call"]["enabled"] is False and d["alarm"]["owner_call"]["enabled"] is False
    d = settings.clean({"alarm": {"emergency_call": {"enabled": True, "address": "Nagymező utca 18"}, "owner_call": {"enabled": True, "number": "+36 30 123 4567"}}})
    assert d["alarm"]["emergency_call"]["enabled"] is True and d["alarm"]["owner_call"]["enabled"] is True


def test_numbers_languages_and_ranges_are_checked():
    d = settings.clean({"alarm": {"emergency_call": {"number": "not a number", "language": "xx", "confirm": {"required": True, "timeout_s": 99999, "on_timeout": "x"}},
                                  "person_seconds": -4, "person_confidence": 5},
                        "watch": {"pre_s": 999, "max_s": 1, "motion_area": 0}})
    e = d["alarm"]["emergency_call"]
    assert e["number"] == "112" and e["language"] == "hu" and e["confirm"] == {"required": True, "timeout_s": 600, "on_timeout": "call"}
    assert d["alarm"]["person_seconds"] == 0 and d["alarm"]["person_confidence"] == 0.95
    assert (d["watch"]["pre_s"], d["watch"]["max_s"], d["watch"]["motion_area"]) == (60, 10, 0.0005)


def test_the_upload_needs_a_target():
    assert settings.clean({"watch": {"upload": {"enabled": True, "target": ""}}})["watch"]["upload"]["enabled"] is False


def test_the_lines_and_the_shout_words_are_short_plain_text():
    d = settings.clean({"alarm": {"messages": {"texts": ["  A  b ", "", 5, "x" * 900]}, "emergency_call": {"shout": {"enabled": True, "phrases": ["emergenza", ""]}}}})
    assert d["alarm"]["messages"]["texts"][0] == "A b" and len(d["alarm"]["messages"]["texts"][-1]) == 400
    assert d["alarm"]["emergency_call"]["shout"] == {"enabled": True, "phrases": ["emergenza"]}


def test_save_keeps_a_password_that_the_page_did_not_send_and_public_hides_it(tmp_path):
    first = settings.save(tmp_path, {"cameras": [{"id": "c1", "url": URL, "user": "u", "password": "p@ss"}]})
    assert first["cameras"][0]["password"] == "p@ss"
    second = settings.save(tmp_path, {"cameras": [{"id": "c1", "url": URL, "user": "u", "name": "Nuova"}]})
    assert second["cameras"][0]["password"] == "p@ss" and second["cameras"][0]["name"] == "Nuova"
    pub = settings.public(second)
    assert "password" not in pub["cameras"][0] and pub["cameras"][0]["has_password"] is True
    assert settings.load(tmp_path) == second and json.loads(settings.path(tmp_path).read_text(encoding="utf-8"))["cameras"][0]["password"] == "p@ss"


def test_a_broken_file_reads_as_the_defaults(tmp_path):
    settings.path(tmp_path).write_text("{not json", encoding="utf-8")
    assert settings.load(tmp_path) == settings.clean({})


def test_the_stream_address_carries_the_user_and_the_password_escaped():
    cam = {"url": URL, "user": "a.b@c", "password": "p:/ss"}
    assert settings.stream_url(cam) == "rtsp://a.b%40c:p%3A%2Fss@192.168.50.236:554/live/ch0"
    assert settings.stream_url({"url": URL, "user": "", "password": ""}) == URL
