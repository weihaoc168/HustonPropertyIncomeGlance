"""Tests for server.py: what it hands out, who may start an update, and one run at a time. Downloads nothing.

    python -B tests/test_server.py
"""
import http.client
import json
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
FAKE = '''import json, pathlib, sys, time
data = pathlib.Path(__file__).resolve().parent.parent / "data"
(data / "runs.txt").open("a").write("x")
time.sleep(0.6)
if (data / "stop").exists():
    sys.exit(1)
(data / "refresh_result.json").write_text(json.dumps({"outcome": "new", "started_at": "", "finished_at": "2027-01-01T00:00:00Z", "new": "Zillow", "failed": "", "waiting": "", "sources": {}}))
'''


class Server(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="houston-test-"))
        self.addCleanup(shutil.rmtree, self.root, True)
        for name in ("server.py", "index.html"):
            shutil.copy(PROJECT / name, self.root / name)
        shutil.copytree(PROJECT / "page", self.root / "page")
        (self.root / "data").mkdir()
        (self.root / "data" / "secret.csv").write_text("x")
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "refresh.py").write_text(FAKE)
        sys.path.insert(0, str(self.root))
        sys.modules.pop("server", None)
        import server
        sys.path.pop(0)
        self.server = server.Server(("127.0.0.1", 0), server.Handler)
        self.server.refresh = server.Refresh()
        self.port = self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.refresh.stop)

    def ask(self, method, path, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.putrequest(method, path, skip_host="Host" in headers)
        for k, v in headers.items():
            c.putheader(k.replace("_", "-"), v)
        c.endheaders()
        r = c.getresponse()
        body = r.read()
        c.close()
        return r.status, body

    OK = {"X_Houston_Glance": "1"}

    def status(self):
        return json.loads(self.ask("GET", "/api/status", **self.OK)[1])

    def settle(self):
        for _ in range(100):
            if self.status().get("state") != "running":
                return self.status()
            time.sleep(0.05)
        self.fail("the run never ended")

    def test_page_files(self):
        for path in ("/", "/index.html", "/page/index.html", "/page/core.js", "/page/assets/census.json", "/?zip=77005"):
            self.assertEqual(self.ask("GET", path)[0], 200, path)

    def test_nothing_else(self):
        for path in ("/data/secret.csv", "/server.py", "/scripts/refresh.py", "/.git/config", "/page/../data/secret.csv",
                     "/page/%2e%2e/data/secret.csv", "/page\\..\\data\\secret.csv", "//etc/passwd", "/page", "/page/"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)

    def test_who_may_ask(self):
        mine = "http://127.0.0.1:%d" % self.port
        self.assertEqual(self.ask("POST", "/api/update")[0], 403)
        self.assertEqual(self.ask("GET", "/api/status")[0], 403)
        self.assertEqual(self.ask("POST", "/api/update", Origin="https://example.com", **self.OK)[0], 403)
        self.assertEqual(self.ask("POST", "/api/update", Origin="null", **self.OK)[0], 403)
        self.assertEqual(self.ask("POST", "/api/update", Host="example.com:%d" % self.port, **self.OK)[0], 403)
        self.assertEqual(self.ask("GET", "/", Host="example.com")[0], 403)
        self.assertEqual(self.ask("OPTIONS", "/api/update", Origin="https://example.com")[0], 501)
        self.assertFalse((self.root / "data" / "runs.txt").exists())
        self.assertEqual(self.ask("POST", "/api/update", Origin=mine, **self.OK)[0], 200)
        self.settle()

    def test_one_run_at_a_time(self):
        self.assertEqual(self.status(), {})
        first = json.loads(self.ask("POST", "/api/update", **self.OK)[1])
        second = json.loads(self.ask("POST", "/api/update", **self.OK)[1])
        self.assertEqual((first["state"], first), ("running", second))
        done = self.settle()
        self.assertEqual((done["state"], done["outcome"], done["new"], done["started_at"]), ("finished", "new", "Zillow", first["started_at"]))
        self.assertEqual((self.root / "data" / "runs.txt").read_text(), "x")

    def test_damaged_note_of_the_last_run(self):
        for text in ("", '{"outcome": "ne', "{}", "[]", "\0\0"):
            sys.modules["server"].RESULT.write_text(text, encoding="utf-8")
            self.assertEqual(sys.modules["server"].Refresh().record, {}, text)

    def test_closing_lets_a_run_finish_its_cleanup(self):
        self.ask("POST", "/api/update", **self.OK)
        self.server.refresh.stop()
        self.assertTrue((self.root / "data" / "refresh_result.json").exists(), "the refresh was cut off")

    def test_a_run_that_stops(self):
        (self.root / "data" / "stop").write_text("")
        self.ask("POST", "/api/update", **self.OK)
        self.assertEqual(self.settle()["state"], "failed")


if __name__ == "__main__":
    unittest.main()
