"""Tests for the server: python -m unittest discover -s serve/tests -t ."""
import atexit
import os
import shutil
import tempfile

# a test never reads or writes the user's own settings or caches: both default to a scratch folder for this run, removed at its end
_scratch = tempfile.mkdtemp(prefix="basalt-tests-")
atexit.register(shutil.rmtree, _scratch, True)
os.environ.setdefault("TADAMOO_DATA", os.path.join(_scratch, "data"))
os.environ.setdefault("TADAMOO_CACHE", os.path.join(_scratch, "cache"))
# messages in one language whatever the system's (the language tests set their own)
os.environ.setdefault("TADAMOO_LANG", "it")
# the start script looks for running servers only on this repository's test ports, never on a real one (7232)
os.environ.setdefault("TADAMOO_SCAN_PORTS", "7280-7289")
# ... where the tests' own mock servers count as running (a real start never takes a mock server for TaDaMoo)
os.environ.setdefault("TADAMOO_SCAN_MOCK", "1")
