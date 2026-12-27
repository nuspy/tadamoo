"""Finding the MinIO and PostgreSQL that are already here, and starting our own copies so that they are never lost."""
from pathlib import Path

import pytest

from serve import rag_images_api, rag_postgres_api
from tadamoo import local_services as ls, minio_setup, postgres_setup
from tadamoo.rag import RagError, RagStore

DATA = r"C:\Users\Me\My Data\minio"


@pytest.fixture(autouse=True)
def fresh():
    ls.forget()
    yield
    ls.forget()
    rag_images_api._SHARED.clear()
    rag_postgres_api._SHARED.clear()


def test_a_command_line_keeps_quoted_paths_whole_and_netstat_is_read_in_any_language():
    assert ls.split_command(rf'"C:\Program Files\silo.exe" server "{DATA}" --address :9400') == [r"C:\Program Files\silo.exe", "server", DATA, "--address", ":9400"]
    text = "  TCP    127.0.0.1:9400   0.0.0.0:0   IN ASCOLTO   42\n  TCP    [::]:5433   [::]:0   LISTENING   7\n  TCP    127.0.0.1:50000  127.0.0.1:9400  ESTABLISHED  9\n"
    assert ls.parse_netstat(text) == {42: [("127.0.0.1", 9400)], 7: [("::", 5433)]}


def test_running_servers_are_found_by_their_process_on_any_port(monkeypatch):
    rows = [{"pid": 1, "name": "silo.exe", "exe": r"C:\x\silo.exe", "args": [r"C:\x\silo.exe", "server", "--console-address", ":9401", DATA, "--address", ":9400"]},
            {"pid": 2, "name": "minio.exe", "exe": "", "args": []},                      # a service of another user: only its port can be seen
            {"pid": 3, "name": "postgres.exe", "exe": r"C:\pg\bin\postgres.exe", "args": ["postgres", "-D", r"C:\pg\data"]},
            {"pid": 4, "name": "postgres.exe", "exe": r"C:\pg\bin\postgres.exe", "args": []}, {"pid": 5, "name": "other.exe", "exe": "", "args": []}]
    monkeypatch.setattr(ls, "_processes", lambda: rows)
    monkeypatch.setattr(ls, "_listening", lambda: {2: [("0.0.0.0", 7000)], 3: [("127.0.0.1", 5433), ("::1", 5433)], 5: [("127.0.0.1", 5432)]})
    found = ls.minio_running(answers=lambda e: e.endswith(":9400"))
    assert [(r["pid"], r["endpoint"], r["ready"], r["data"]) for r in found] == [(1, "127.0.0.1:9400", True, DATA), (2, "127.0.0.1:7000", False, "")]
    assert [(r["pid"], r["endpoint"], r["data"]) for r in ls.postgres_running()] == [(3, "127.0.0.1:5433", r"C:\pg\data")]
    ours = ls.without({"running": found, "listening": ["127.0.0.1:9400", "127.0.0.1:7000"], "programs": [{"path": r"C:\x\silo.exe"}]}, DATA)
    assert ours["listening"] == ["127.0.0.1:7000"] and ours["programs"] == [] and len(ours["running"]) == 1


class Proc:
    def __init__(self):
        self.alive = True

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False


class S3:
    refuse = 0

    def __init__(self, *a):
        pass

    def ensure_bucket(self):
        if S3.refuse:
            S3.refuse -= 1
            raise rag_images_api.S3Error("the image service answered HTTP 503 for the bucket")


def images(tmp_path, monkeypatch, vault, running=()):
    exe = tmp_path / minio_setup.NAMES[1]
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(minio_setup, "bundled_program", lambda: exe)
    monkeypatch.setattr(minio_setup, "_listening", lambda h, p, timeout=0.5: False)
    seen = []

    def get(entry):
        if entry not in vault:
            raise RagError("not in the vault")
        return vault[entry]
    api = rag_images_api.RagImagesApi(RagStore(tmp_path / "rag"), None, tmp_path / "minio", detect=lambda: {"programs": [], "broken": [], "listening": [], "running": list(running)},
                                      launcher=lambda cmd, env: (seen.append(env), Proc())[1], s3_factory=S3, put_secret=vault.__setitem__, get_secret=get)
    return api, seen


def test_start_prepares_minio_when_it_never_was_waits_for_it_and_keeps_its_key_apart(tmp_path, monkeypatch):
    vault = {}
    S3.refuse = 2                                                                            # it answers, but its data is not open yet
    api, seen = images(tmp_path, monkeypatch, vault)
    own = api.start_own()["minio"]["own"]
    assert own["running"] and own["ready"] and api.store.settings.read()["images_store"] == "s3"
    assert vault["minio-own"] == vault["images-s3"] == seen[0]["MINIO_ROOT_PASSWORD"]


def test_a_copy_of_ours_left_running_is_replaced_and_never_someone_elses(tmp_path, monkeypatch):
    stopped = []
    monkeypatch.setattr(ls, "stop_pid", stopped.append)
    api, _ = images(tmp_path, monkeypatch, {}, [{"pid": 7, "program": "", "data": str(tmp_path / "minio" / "data"), "endpoint": "127.0.0.1:9400", "ready": True},
                                                {"pid": 8, "program": "", "data": str(tmp_path / "theirs"), "endpoint": "127.0.0.1:9000", "ready": True}])
    api.start_own()
    assert stopped == [7]


def test_the_bundled_program_is_found_under_either_name(tmp_path, monkeypatch):
    from serve import addons
    (tmp_path / "minio").mkdir()
    (tmp_path / "minio" / minio_setup.NAMES[1]).write_bytes(b"MZ")
    monkeypatch.setattr(addons, "addons_dir", lambda: tmp_path)
    assert minio_setup.bundled_program().name == minio_setup.NAMES[1]


class Done:
    returncode, stdout, stderr = 0, "", ""


def test_postgres_is_prepared_by_start_and_data_nobody_can_open_is_kept_aside(tmp_path, monkeypatch):
    exe = tmp_path / "bin" / postgres_setup.EXE
    exe.parent.mkdir()
    for n in ("postgres", "initdb", "pg_ctl"):
        (exe.parent / (n + exe.suffix)).write_bytes(b"MZ")
    monkeypatch.setattr(postgres_setup, "bundled_program", lambda: exe)
    monkeypatch.setattr(postgres_setup, "_listening", lambda h, p, timeout=0.5: False)
    vault, up = {}, []

    def runner(argv, **kw):
        tool = Path(argv[0]).stem
        if tool == "initdb":
            data = Path(argv[argv.index("-D") + 1])
            (data / "PG_VERSION").write_text("18")
        if argv[1] == "start":
            assert kw.get("stdout") is not None and not kw.get("capture_output")       # the server inherits what it is given: never a pipe
            up.append(1)
        out = Done()
        out.returncode = 3 if argv[1] == "status" and not up else 0
        return out

    def get(entry):
        if entry not in vault:
            raise RagError("not in the vault")
        return vault[entry]
    tools = tmp_path / "pg"
    api = rag_postgres_api.RagPostgresApi(RagStore(tmp_path / "rag"), None, tools, detect=lambda: {"programs": [], "broken": [], "listening": [], "running": []}, runner=runner,
                                          put_secret=vault.__setitem__, get_secret=get)
    assert api.overview()["own"]["installed"] and not api.overview()["own"]["ready"]
    own = api.start_own()["own"]
    assert own["running"] and own["ready"] and vault["rag-postgres-super"]
    (tools / "own.json").unlink()
    vault.clear()
    up.clear()
    api._service = None
    api.start_own()
    assert [p.name for p in tools.iterdir() if p.name.startswith("data-old-")] and (tools / "data" / "PG_VERSION").is_file()


def test_a_project_with_nothing_yet_gets_the_default_database_and_one_that_has_its_own_keeps_it(tmp_path):
    from tadamoo.rag.backends import Router
    opened = []

    class B:
        def prepare(self):
            if opened[-1]["kind"] == "postgres" and broken:
                raise RagError("it does not answer")

        def close(self):
            pass
    broken = [1]
    r = Router(tmp_path, open_fn=lambda cfg, pw: (opened.append(cfg), B())[1])
    r.set_default({"kind": "postgres", "host": "127.0.0.1", "port": 5500, "dbname": "tadamoo_rag", "user": "tadamoo"})
    assert r.projects() == [] and r.has_default()
    r.for_project("a" * 12)
    assert r.config("a" * 12)["kind"] == "sqlite"                                            # the default did not answer: its own file, nothing is lost
    broken.clear()
    r.for_project("b" * 12)
    assert r.config("b" * 12)["prefix"] == "rag_" + "b" * 12 + "_" and r.projects() == ["a" * 12, "b" * 12]
    (tmp_path / "db" / ("c" * 12 + ".sqlite")).write_bytes(b"")
    r.for_project("c" * 12)
    assert opened[-1]["kind"] == "sqlite"


def test_a_connection_kept_from_before_the_server_was_started_again_is_not_used(tmp_path):
    from tadamoo.rag.backends import Router
    made, closed = [], []

    class B:
        def prepare(self):
            made.append(self)

        def close(self):
            closed.append(self)
    r = Router(tmp_path, open_fn=lambda cfg, pw: B())
    again = [False]
    r.on_open = lambda cfg: again[0]
    first = r.for_project("a" * 12)
    assert r.for_project("a" * 12) is first
    again[0] = True
    assert r.for_project("a" * 12) is not first and closed == [first]
