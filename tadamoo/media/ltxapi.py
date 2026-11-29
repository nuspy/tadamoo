"""LTX Studio's batch API (http://127.0.0.1:8200 on this machine): lots of picture and video jobs run one after the other on the GPU, the files they make left on this disk.

A lot is a list of jobs, each `{id, kind, params}` (`kind`: `image.edit`, `image.generate`, `video.generate`, `video.enhance`, `video.rife`). A value `@out:<id>` in the params is the first
file another job of the lot made, and makes that job a dependency. With `order` "auto" the server puts the jobs that need the same model, release and LoRA next to each other, so a model is
loaded once for them all; "as_given" keeps the order of the list. A `dry_run` lot answers with the plan and the groups and runs nothing; a field with a wrong name is refused (422). The state of
a lot is kept on the server's disk, so a lot sent again with `resume` skips the jobs that had worked.

`follow` watches a lot until it ends and copies each file as soon as its job is done, under the job's id, so a stop loses nothing. The ids are the shots' places in the edit: the files come back in
order whatever order the server ran them in."""
from __future__ import annotations

import json
import os
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from tadamoo.media.errors import Cancelled, MediaError

BASE = "http://127.0.0.1:8200"
DONE_STATES = ("finito", "con_errori", "annullato")
JOB_FAILED = ("errore", "saltato")
Progress = Callable[[Dict[str, Any]], None]


def out(job_id: str) -> str:
    """The first file of another job of the same lot, as a value in params (it also makes that job a dependency)."""
    return f"@out:{job_id}"


def job(job_id: str, kind: str, params: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": job_id, "kind": kind, "params": params}


def image_job(job_id: str, prompt: str, refs: Sequence[str] = (), seed: Optional[int] = None, arch: str = "qwen_image21", purpose: str = "", **extra: Any) -> Dict[str, Any]:
    """A picture from words alone, or an edit of the pictures in `refs` (paths, or `out(id)` of an earlier job): the prompt names them `image 1`, `image 2`...
    `purpose` is what the picture is for, the same word as its clip's; the server chooses the LoRA of the picture from it."""
    params: Dict[str, Any] = {"arch": arch, "prompt": prompt}
    if purpose:
        params["purpose"] = purpose
    if refs:
        params["images"] = list(refs)
    if seed is not None:
        params["seed"] = int(seed)
    params.update(extra)
    return job(job_id, "image.edit" if refs else "image.generate", params)


def video_job(job_id: str, prompt: str, image: str, audio: str = "", seed: Optional[int] = None, purpose: str = "", negative: str = "", **extra: Any) -> Dict[str, Any]:
    """A clip that starts from `image` (a path or `out(id)`); with `audio` the lips follow it and the clip lasts as long, without it the clip is silent. The recipe, the LoRAs and the other
    settings of the generation are LTX Studio's: `purpose` (studio, reportage, interview, broll) says what the clip is for and the server chooses them from it; anything else is sent only
    when the caller puts it in `extra`."""
    params: Dict[str, Any] = {"prompt": prompt, "image_path": image}
    if purpose:
        params["purpose"] = purpose
    if negative:
        params["negative"] = negative
    if audio:
        params["audio_path"] = audio
    if seed is not None:
        params["seed"] = int(seed)
    params.update(extra)
    return job(job_id, "video.generate", params)


def lot(jobs: Sequence[Dict[str, Any]], order: str = "auto", stop_on_error: bool = False, dry_run: bool = False, resume: str = "") -> Dict[str, Any]:
    if order not in ("auto", "as_given"):
        raise MediaError(f"order: auto or as_given, not {order}", "bad_lot")
    ids = [j["id"] for j in jobs]
    if len(set(ids)) != len(ids):
        raise MediaError("two jobs of the lot have the same id", "bad_lot")
    body: Dict[str, Any] = {"jobs": list(jobs), "order": order, "stop_on_error": bool(stop_on_error), "dry_run": bool(dry_run)}
    if resume:
        body["resume"] = resume
    return body


class Api:
    def __init__(self, base: str = "", timeout: float = 30.0) -> None:
        self.base = (base or os.environ.get("LTX_API_BASE_URL") or BASE).rstrip("/")
        self.timeout = timeout

    def _call(self, method: str, path: str, body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:800]
            raise MediaError(f"{method} {path}: {exc.code} {detail}", "rejected" if exc.code in (400, 409, 422) else f"http_{exc.code}") from exc
        except (urllib.error.URLError, OSError) as exc:
            raise MediaError(f"the LTX Studio API at {self.base} does not answer ({exc})", "api_down") from exc

    def health(self) -> bool:
        try:
            self._call("GET", "/health")
            return True
        except MediaError:
            return False

    def plan(self, jobs: Sequence[Dict[str, Any]], order: str = "auto") -> List[Dict[str, Any]]:
        """What the server would do with the lot, in its order and with its groups, without running anything; a field it does not know is refused here."""
        return list(self._call("POST", "/batch", lot(jobs, order, dry_run=True)).get("piano", []))

    def submit(self, jobs: Sequence[Dict[str, Any]], order: str = "auto", stop_on_error: bool = False, resume: str = "") -> str:
        answer = self._call("POST", "/batch", lot(jobs, order, stop_on_error, False, resume))
        if "batch_id" not in answer:
            raise MediaError(f"the API started no lot: {json.dumps(answer, ensure_ascii=False)[:300]}", "rejected")
        return str(answer["batch_id"])

    def status(self, batch_id: str) -> Dict[str, Any]:
        return self._call("GET", f"/batch/{batch_id}")

    def cancel(self, batch_id: str) -> None:
        self._call("DELETE", f"/batch/{batch_id}")

    def follow(self, batch_id: str, into: Path, poll_s: float = 20.0, cancel: Optional[Callable[[], bool]] = None, progress: Optional[Progress] = None) -> Dict[str, Any]:
        """Wait for the lot to end. Each file is copied under its job's id (the extension of the file made) as soon as its job is `ok`. Returns {state, files: {id: Path}, failed: {id: {error, class}}, jobs: {id: seconds...}}."""
        into = Path(into)
        into.mkdir(parents=True, exist_ok=True)
        files: Dict[str, Path] = {}
        failed: Dict[str, Dict[str, str]] = {}
        times: Dict[str, Dict[str, Any]] = {}
        while True:
            if cancel and cancel():
                self.cancel(batch_id)
                raise Cancelled()
            st = self.status(batch_id)
            for j in st.get("jobs", []):
                jid = str(j["id"])
                if j.get("stato") == "ok" and jid not in files and j.get("file"):
                    src = Path(j["file"][0])
                    dst = into / (jid + src.suffix)
                    shutil.copy2(src, dst)
                    files[jid] = dst
                    times[jid] = {k: j.get(k) for k in ("secondi", "secondi_generazione", "secondi_caricamento")}
                elif j.get("stato") in JOB_FAILED:
                    failed[jid] = {"error": str(j.get("errore") or "")[:300], "class": str(j.get("classe_errore") or j.get("stato"))}
            if progress:
                progress({"batch": batch_id, "state": st.get("stato"), "done": len(files) + len(failed), "jobs": len(st.get("jobs", []))})
            if st.get("stato") in DONE_STATES:
                return {"state": st.get("stato"), "files": files, "failed": failed, "times": times}
            time.sleep(poll_s)
