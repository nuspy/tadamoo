"""Which files of an exported avatar the server gives a phone (serve/voice_avatar.py)."""


def test_the_server_relays_the_package_files_to_a_phone_and_not_a_path_that_climbs():
    from serve import voice_avatar
    base = "/api/voice/avatar/ada/engines/feathertalk/files/"
    assert all(voice_avatar.DEVICE_FILES.fullmatch(base + rel) for rel in ("phone.json", "phone/template.bin", "phone/selftest/audio.f32", "frames/0.jpg"))
    assert not any(voice_avatar.DEVICE_FILES.fullmatch(base + rel) for rel in ("../manifest.json", "a/../b", "x" * 200, "a b", ""))
    assert not voice_avatar.DEVICE_FILES.fullmatch("/api/voice/avatar/ada/engines/files/phone.json")
