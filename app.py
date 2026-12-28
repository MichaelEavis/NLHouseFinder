"""NLHouseFinder: run this, then open http://127.0.0.1:8377"""
import json
import os
import shutil
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import notify
from core import Core

HERE = Path(__file__).parent  # also right inside the packaged app
# Personal data lives in the user's profile, so the app folder can be shared as it is.
DATA = Path(os.environ["LOCALAPPDATA"]) / "NLHouseFinder" if os.environ.get("LOCALAPPDATA") else Path.home() / ".nlhousefinder"
PORT = int(os.environ.get("NLHF_PORT", 8377))  # set NLHF_PORT to run a second copy, for testing
notify.APP_URL = f"http://127.0.0.1:{PORT}/"
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}


def prepare_data(folder):
    """Create the data folder. The app was renamed once: bring along what an earlier version saved next to it."""
    if not (folder / "homes.db").exists():
        earlier = next((p.parent for p in folder.parent.glob("*HouseFinder/homes.db")), None)
        if earlier and not folder.exists():
            try:
                earlier.rename(folder)
            except OSError:  # something still has the old folder open
                folder.mkdir()
                shutil.copy2(earlier / "homes.db", folder)
    folder.mkdir(parents=True, exist_ok=True)


class Handler(BaseHTTPRequestHandler):
    core = None

    def reply(self, code, body, ctype="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        for k, v in {"Content-Type": f"{ctype}; charset=utf-8", "Content-Length": len(body), "Cache-Control": "no-store",
                     "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": "default-src 'self'; img-src https: data:; style-src 'self' 'unsafe-inline'; "
                                                "frame-ancestors 'none'"}.items():
            self.send_header(k, str(v))
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        """Only this computer's own page may talk to the app (blocks other websites and DNS tricks)."""
        origin = self.headers.get("Origin")
        if self.headers.get("Host") in HOSTS and (origin is None or origin in {f"http://{h}" for h in HOSTS}):
            return True
        self.reply(403, {"error": "Not allowed."})
        return False

    def do_GET(self):
        if not self.local():
            return
        files = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"), "/style.css": ("style.css", "text/css"),
                 "/nl.json": ("nl.json", "application/json")}
        path = self.path.split("?")[0]
        if path in files:
            self.reply(200, (HERE / "static" / files[path][0]).read_bytes(), files[path][1])
        elif path == "/api/state":
            self.reply(200, self.core.state())
        else:
            self.reply(404, {"error": "Not found."})

    def do_POST(self):
        if not self.local():
            return
        if self.headers.get("Content-Type") != "application/json":
            return self.reply(415, {"error": "JSON only."})
        try:
            d = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 200_000)) or b"{}")
            c = self.core
            if self.path == "/api/searches":
                c.save_searches(d["searches"])
            elif self.path == "/api/settings":
                c.save_settings(d)
            elif self.path == "/api/mark":
                c.mark(d["id"], d.get("stage") or "", d.get("note") or "")
            elif self.path == "/api/scan":
                c.wake.set()
            elif self.path == "/api/test":
                demo = dict(title=notify.say(c.settings["lang"], "Example Street") + " 1", city="Test", price=1200, area=60, source="test", url=notify.APP_URL)
                err = notify.send(c.settings, [demo], {"test": notify.say(c.settings["lang"], "test alert")})
                if err:
                    return self.reply(502, {"error": err})
            else:
                return self.reply(404, {"error": "Not found."})
            self.reply(200, {"ok": True})
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            self.reply(400, {"error": str(e) if isinstance(e, ValueError) else "That request is not valid."})

    def log_message(self, *a):
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = False  # on Windows, reuse would let two copies run side by side
    daemon_threads = True


def main():
    show = "--no-browser" not in sys.argv
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError:
        print(f"Port {PORT} is in use; NLHouseFinder is probably already running.")
        if show:
            webbrowser.open(notify.APP_URL)
        return
    prepare_data(DATA)
    Handler.core = Core(DATA / "homes.db")
    threading.Thread(target=Handler.core.run, daemon=True).start()
    print(notify.say(Handler.core.settings["lang"], "NLHouseFinder runs at {0}  Close this window to stop it.", notify.APP_URL))
    if show:
        webbrowser.open(notify.APP_URL)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
