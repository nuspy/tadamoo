"""The context a provider gives with its list of models: read from the names each kind of server uses, taken in the form when a model is picked, and saved
with the provider. The page part runs in a real headless browser on a mock server and is skipped where there is none."""
import http.client
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

from tadamoo.browser import Browser, find_browser
from tadamoo.llmswitch.providers import _context

ROOT = Path(__file__).resolve().parents[2]
FORM = "document.querySelector('.pv-add form')"


class Models(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        data = json.dumps({"data": [{"id": "with-context", "context_length": 262144}, {"id": "without", "owned_by": "x"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ContextInAList(unittest.TestCase):
    def test_each_kind_of_server_names_it_its_own_way(self):
        for m in ({"context_length": 9}, {"max_model_len": 9}, {"context_window": 9}, {"max_context_length": 9}, {"inputTokenLimit": 9}, {"max_input_tokens": 9},
                  {"meta": {"n_ctx_train": 9}}, {"capabilities": {"max_context_length": 9}}):
            self.assertEqual(_context(m), {"context": 9}, m)

    def test_a_list_that_does_not_say_it_gives_nothing(self):
        for m in ({"id": "glm", "owned_by": "z-ai"}, {"context_length": 0}, {"context_length": None}, {"context_length": "big"}, {"context_length": True}):
            self.assertEqual(_context(m), {}, m)


class PickedInThePage(unittest.TestCase):
    def test_the_number_is_taken_when_the_model_is_picked_and_saved_with_the_provider(self):
        if find_browser() is None:
            self.skipTest("no headless browser")
        fake = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Models)
        threading.Thread(target=fake.serve_forever, daemon=True).start()
        self.addCleanup(fake.shutdown)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        tmp = tempfile.mkdtemp(prefix="pvctx-")
        self.addCleanup(shutil.rmtree, tmp, True)
        env = {**os.environ, "TADAMOO_DATA": tmp + "/data", "TADAMOO_CACHE": tmp + "/cache"}
        server = subprocess.Popen([sys.executable, "-m", "serve.server", "--mock-engine", "--port", str(port)], cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (server.terminate(), server.wait(timeout=20)))
        url = f"http://127.0.0.1:{port}/"
        for _ in range(120):
            try:
                urllib.request.urlopen(url, timeout=1).read(1)
                break
            except (OSError, http.client.HTTPException):
                time.sleep(0.25)
        else:
            self.skipTest("the mock server did not start")
        browser = Browser(tmp + "/profile", True, "", True)
        self.addCleanup(browser.close)
        browser.open(url + "#loader")

        def until(script):
            end, last = time.monotonic() + 20, None
            while time.monotonic() < end:
                try:
                    last = browser._js(script)
                    if last:
                        return last
                except Exception as e:
                    last = e
                browser.cdp.pump(0.25)
            self.fail(f"not reached: {script}: {last}")

        until("(() => { const p = document.getElementById('ld-providers'); if (p && !p.hidden && document.querySelector('.pv-add form')) return 1; "
              "const t = [...document.querySelectorAll('#view-loader button')].find(b => /Cloud/.test(b.textContent)); if (t) t.click(); return 0; })()")
        by_label = ("(k => [...document.querySelectorAll('.pv-add form .pv-field')].find(l => l.querySelector('span').textContent === "
                    "window.T(k)).querySelector('input,select'))")
        self.assertTrue(until("typeof window.T === 'function' ? 1 : 0"))
        put = "(k, v) => { const e = %s(k); e.value = v; e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); }" % by_label
        browser._js(f"(() => {{ const put = {put}; put('pv.f.type', 'openai_compat'); put('pv.f.name', 'Fake'); put('pv.f.url', 'http://127.0.0.1:{fake.server_address[1]}/v1'); put('pv.f.key', 'k-test-123456'); return 1; }})()")
        browser._js("(() => { window.__old = document.querySelector('.pv-add'); document.getElementById('sub-providers').click(); return 1; })()")
        until("document.querySelector('.pv-add') && document.querySelector('.pv-add') !== window.__old ? 1 : 0")
        self.assertEqual(browser._js(f"{by_label}('pv.f.name').value"), "Fake")            # the page drew itself again: what was being written is still there
        browser._js(f"{FORM}.querySelector('.pv-load').click()")
        until(f"{FORM}.querySelector('.pv-pick').options.length > 2 ? 1 : 0")
        pick = f"(v => {{ const p = {FORM}.querySelector('.pv-pick'); p.value = v; p.dispatchEvent(new Event('change', {{bubbles: true}})); return {by_label}('pv.f.most').value + '|' + {FORM}.querySelector('.pv-loadnote').textContent; }})"
        self.assertTrue(browser._js(pick + "('with-context')").startswith("262144|"))
        browser._js(f"{FORM}.querySelector('.pv-actions .primary').click()")
        saved = None
        for _ in range(40):
            browser.cdp.pump(0.25)
            file = Path(tmp) / "data" / "llm_providers.json"
            if file.is_file():
                saved = json.loads(file.read_text(encoding="utf-8")).get("providers")
                if saved and saved[0].get("context_declared"):
                    break
        self.assertEqual([(p["model"], p.get("context_window"), p.get("context_declared")) for p in saved or []], [("with-context", None, 262144)])
        until(f"{by_label}('pv.f.name').value === '' ? 1 : 0")                             # the saved form has gone and an empty one is there
        red = f"(v => {{ const put = {put}; put('pv.f.ctx', v); const e = {by_label}('pv.f.ctx'); return e.classList.contains('over') ? getComputedStyle(e).color : 'plain'; }})"
        browser._js(f"(() => {{ const put = {put}; put('pv.f.type', 'openai_compat'); put('pv.f.url', 'http://127.0.0.1:{fake.server_address[1]}/v1'); put('pv.f.key', 'k-test-123456'); {FORM}.querySelector('.pv-load').click(); return 1; }})()")
        until(f"{FORM}.querySelector('.pv-pick').options.length > 2 ? 1 : 0")
        browser._js(pick + "('with-context')")
        self.assertEqual((browser._js(red + "(300000)"), browser._js(red + "(200000)")), ("rgb(255, 143, 163)", "plain"))
        self.assertTrue(browser._js(pick + "('without')").startswith("|"))               # this one's list says nothing: the other model's number does not stay
        browser._js(f"(() => {{ const put = {put}; put('pv.f.most', '131072'); put('pv.f.name', 'By hand'); return 1; }})()")
        self.assertEqual((browser._js(red + "(200000)"), browser._js(red + "(131072)")), ("rgb(255, 143, 163)", "plain"))
        browser._js(f"{FORM}.querySelector('.pv-actions .primary').click()")
        for _ in range(40):
            browser.cdp.pump(0.25)
            saved = json.loads(file.read_text(encoding="utf-8")).get("providers")
            if len(saved) == 2 and saved[1].get("context_declared"):
                break
        self.assertEqual((saved[1]["model"], saved[1]["context_declared"], saved[1]["context_window"]), ("without", 131072, 131072))
        shot = os.environ.get("TADAMOO_TEST_SHOT")
        if shot:
            browser._js(f"(() => {{ document.querySelector('.pv-add').open = true; const put = {put}; put('pv.f.most', '131072'); put('pv.f.ctx', '200000'); {by_label}('pv.f.most').scrollIntoView({{block: 'center'}}); return 1; }})()")
            browser.cdp.pump(0.5)
            Path(shot).write_bytes(browser.screenshot())


if __name__ == "__main__":
    unittest.main()
