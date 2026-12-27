"""server.py - show the page on this computer, with an Update data button that fetches the latest releases.

Usage:
    python server.py [port]        then open the address it prints (port 8080 unless you name another)

It answers this computer only. It hands out the page's own files and nothing else in the folder, and it does
one thing on request: run scripts/refresh.py, one run at a time.
"""
import json
import os
import subprocess
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
RESULT = ROOT / "data" / "refresh_result.json"
HEADER = "X-Houston-Glance"  # another website cannot send this header here without permission, and none is given
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json"}


def servable():
    """Address -> file, for everything the page loads. Read each time, so a rebuilt file is picked up."""
    files = [ROOT / "index.html", *(ROOT / "page").glob("*.html"), *(ROOT / "page").glob("*.js"), *(ROOT / "page" / "assets").glob("*.json")]
    table = {"/" + f.relative_to(ROOT).as_posix(): f for f in files}
    table["/"] = ROOT / "index.html"
    return table


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Refresh:
    """The one refresh that may be running, and how the last one went."""

    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.record = {}
        try:
            self.record = self.result()
        except (OSError, ValueError, KeyError, TypeError):
            pass  # no earlier run, or its note is damaged

    @staticmethod
    def result():
        kept = json.loads(RESULT.read_text(encoding="utf-8"))
        return dict({k: kept[k] for k in ("started_at", "finished_at", "outcome", "new", "failed", "waiting")}, state="finished")

    def start(self):
        with self.lock:
            if self.process is None:
                self.record = {"state": "running", "started_at": now()}
                self.process = subprocess.Popen([sys.executable, "-B", str(ROOT / "scripts" / "refresh.py")], cwd=ROOT, stdin=subprocess.DEVNULL)
                threading.Thread(target=self.watch, args=(self.process, self.record["started_at"]), daemon=True).start()
            return self.record

    def watch(self, process, started_at):
        code = process.wait()
        try:
            record = self.result() if code == 0 else {"state": "failed", "finished_at": now()}
        except (OSError, ValueError, KeyError, TypeError):
            record = {"state": "failed", "finished_at": now()}
        with self.lock:
            self.record = dict(record, started_at=started_at)
            self.process = None

    def stop(self):
        with self.lock:
            process = self.process
        if process:
            try:
                process.wait(30)  # Ctrl+C reaches the refresh too: let it delete the raw files and put things back
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait()


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "HoustonGlance", ""
    timeout = 30

    def reply(self, code, body=b"", kind="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def tell(self, record):
        self.reply(200, json.dumps(record).encode("utf-8"), TYPES[".json"])

    def allowed(self, api):
        """Only pages this server handed out may talk to it: the name asked for must be this computer's own,
        and a request that starts something must come from here."""
        port = self.server.server_port
        hosts = {"127.0.0.1:%d" % port, "localhost:%d" % port}
        if port == 80:
            hosts |= {"127.0.0.1", "localhost"}
        origin = self.headers.get("Origin")
        return (self.headers.get("Host") in hosts
                and (origin is None or origin in {"http://" + h for h in hosts})
                and (not api or self.headers.get(HEADER) == "1"))

    def do_GET(self):
        path = urlsplit(self.path).path
        if not self.allowed(path.startswith("/api/")):
            self.reply(403, b"Not allowed")
        elif path == "/api/status":
            self.tell(self.server.refresh.record)
        else:
            file = servable().get(path)
            if file:
                self.reply(200, file.read_bytes(), TYPES[file.suffix])
            else:
                self.reply(404, b"Not found")

    do_HEAD = do_GET

    def do_POST(self):
        if not self.allowed(True):
            self.reply(403, b"Not allowed")
        elif urlsplit(self.path).path == "/api/update":
            self.tell(self.server.refresh.start())
        else:
            self.reply(404, b"Not found")

    def log_message(self, *args):
        pass  # the terminal shows the refresh's own lines, not every file the browser asks for


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128  # the page asks for all its files at once
    allow_reuse_address = os.name != "nt"  # on Windows, reuse would let two programs share the port

    def handle_error(self, request, client_address):
        # A browser that reloads drops its earlier requests. That is not worth a report here.
        if not isinstance(sys.exc_info()[1], ConnectionError):
            super().handle_error(request, client_address)


def main():
    if len(sys.argv) > 2 or (len(sys.argv) == 2 and not sys.argv[1].isdigit()):
        raise SystemExit(__doc__)
    port = int(sys.argv[1]) if len(sys.argv) == 2 else 8080
    try:
        server = Server(("127.0.0.1", port), Handler)
    except OSError as exc:
        raise SystemExit("Port %d cannot be used (%s). Name another one, such as: python server.py 8090" % (port, exc.strerror))
    server.refresh = Refresh()
    print("Houston property and income at a glance: http://127.0.0.1:%d/\nPress Ctrl+C to stop." % server.server_port, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.refresh.stop()
        server.server_close()


if __name__ == "__main__":
    main()
