from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tadamoo.media import ltxapi
from tadamoo.media.errors import Cancelled, MediaError


class Fake:
    """A stand-in for LTX Studio's API: remembers what it was sent and answers a lot that finishes after `rounds` looks."""

    def __init__(self, files, rounds=1, refuse=None):
        self.files, self.rounds, self.refuse = files, rounds, refuse
        self.sent, self.deleted, self.looks = [], [], 0
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path == "/health":
                    return self._send(200, {"ok": True})
                fake.looks += 1
                done = fake.looks >= fake.rounds
                jobs = []
                for i, (jid, f) in enumerate(fake.files.items()):
                    if f is None:
                        jobs.append({"id": jid, "stato": "errore", "errore": "out of memory", "classe_errore": "vram"})
                    elif done or i == 0:
                        jobs.append({"id": jid, "stato": "ok", "file": [str(f)], "secondi": 3.0, "secondi_generazione": 2.0, "secondi_caricamento": 1.0})
                    else:
                        jobs.append({"id": jid, "stato": "in_coda"})
                self._send(200, {"stato": "con_errori" if done and None in fake.files.values() else "finito" if done else "in corso", "jobs": jobs})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.sent.append(body)
                if fake.refuse:
                    return self._send(422, {"detail": fake.refuse})
                if body["dry_run"]:
                    return self._send(200, {"piano": [{"id": j["id"], "gruppo": 1 if j["kind"].startswith("image") else 2} for j in body["jobs"]]})
                self._send(200, {"batch_id": "20261129_x"})

            def do_DELETE(self):
                fake.deleted.append(self.path)
                self._send(200, {})

        self.server = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def made(tmp_path):
    a, b = tmp_path / "x.mp4", tmp_path / "y.mp4"
    a.write_bytes(b"A")
    b.write_bytes(b"B")
    return a, b


def test_the_jobs_have_the_shapes_the_api_takes():
    edit = ltxapi.image_job("c03", "angle", ["a.png", ltxapi.out("c02")], seed=101)
    assert edit == {"id": "c03", "kind": "image.edit", "params": {"arch": "qwen_image21", "prompt": "angle", "images": ["a.png", "@out:c02"], "seed": 101}}
    assert ltxapi.image_job("c05", "farmer", purpose="interview")["params"]["purpose"] == "interview" and "purpose" not in ltxapi.image_job("c05", "farmer")["params"]
    assert ltxapi.image_job("c05", "farmer")["kind"] == "image.generate" and "images" not in ltxapi.image_job("c05", "farmer")["params"]
    talk = ltxapi.video_job("v1", "p", ltxapi.out("c01"), "a.wav", seed=7, purpose="studio")
    assert talk["kind"] == "video.generate" and talk["params"] == {"prompt": "p", "image_path": "@out:c01", "purpose": "studio", "audio_path": "a.wav", "seed": 7}      # no recipe: it is LTX Studio's
    assert "audio_path" not in ltxapi.video_job("v2", "p", "a.png")["params"]
    assert ltxapi.video_job("v3", "p", "a.png", recipe="x")["params"]["recipe"] == "x"


def test_a_lot_with_two_jobs_of_one_id_or_a_wrong_order_is_refused_before_it_is_sent():
    with pytest.raises(MediaError):
        ltxapi.lot([ltxapi.image_job("a", "p"), ltxapi.image_job("a", "q")])
    with pytest.raises(MediaError):
        ltxapi.lot([], order="random")


def test_the_plan_runs_nothing_and_a_field_the_server_refuses_says_why(made):
    fake = Fake({"i1": made[0]})
    try:
        api = ltxapi.Api(fake.base)
        plan = api.plan([ltxapi.image_job("i1", "p"), ltxapi.video_job("v1", "p", ltxapi.out("i1"))])
        assert [p["gruppo"] for p in plan] == [1, 2] and fake.sent[0]["dry_run"] is True
    finally:
        fake.close()
    refusing = Fake({}, refuse="unknown field audio")
    try:
        with pytest.raises(MediaError) as err:
            ltxapi.Api(refusing.base).plan([ltxapi.image_job("i1", "p")])
        assert err.value.code == "rejected" and "unknown field audio" in str(err.value)
    finally:
        refusing.close()


def test_follow_copies_every_file_under_its_id_and_reports_what_failed(tmp_path, made):
    fake = Fake({"v_c01": made[0], "v_c02": made[1], "v_c03": None}, rounds=2)
    try:
        api = ltxapi.Api(fake.base)
        batch = api.submit([ltxapi.video_job(i, "p", "a.png") for i in ("v_c01", "v_c02", "v_c03")], resume="old")
        assert batch == "20261129_x" and fake.sent[0]["resume"] == "old" and fake.sent[0]["dry_run"] is False
        seen = []
        end = api.follow(batch, tmp_path / "out", poll_s=0.01, progress=seen.append)
    finally:
        fake.close()
    assert end["state"] == "con_errori"
    assert (tmp_path / "out" / "v_c01.mp4").read_bytes() == b"A" and (tmp_path / "out" / "v_c02.mp4").read_bytes() == b"B"
    assert end["failed"] == {"v_c03": {"error": "out of memory", "class": "vram"}}
    assert end["times"]["v_c01"]["secondi_caricamento"] == 1.0 and seen[-1]["done"] == 3


def test_a_cancel_stops_the_lot_on_the_server_and_raises(tmp_path, made):
    fake = Fake({"v_c01": made[0]}, rounds=99)
    try:
        api = ltxapi.Api(fake.base)
        with pytest.raises(Cancelled):
            api.follow("20261129_x", tmp_path / "out", poll_s=0.01, cancel=lambda: True)
        assert fake.deleted == ["/batch/20261129_x"]
    finally:
        fake.close()


def test_an_api_that_is_down_is_a_media_error_with_its_own_code():
    api = ltxapi.Api("http://127.0.0.1:9", timeout=1.0)
    assert api.health() is False
    with pytest.raises(MediaError) as err:
        api.status("x")
    assert err.value.code == "api_down"
