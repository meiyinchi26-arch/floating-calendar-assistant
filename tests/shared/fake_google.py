"""A stand-in for Google Calendar on this machine: a real HTTP server with the few calls the Android client makes.

The Android tests start the same server inside the app (see android/app/src/androidTest).
"""
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CALENDARS = [{"id": "work@group.calendar.google.com", "summary": "Work"},
             {"id": "me@example.com", "summary": "me@example.com", "primary": True}]


class FakeGoogle:
    def __init__(self, token="good-token"):
        self.token = token
        self.events = {}          # id -> body, as created
        self.requests = []        # (method, path, query)
        self.fail_titles = set()  # answered with 400
        self.drop_answers = 0     # store the event, then close the connection without answering
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _answer(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _error(self, status, reason):
                self._answer(status, {"error": {"errors": [{"reason": reason}]}})

            def _start(self):
                url = urllib.parse.urlsplit(self.path)
                outer.requests.append((self.command, urllib.parse.unquote(url.path), dict(urllib.parse.parse_qsl(url.query))))
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size)) if size else None
                if self.headers.get("Authorization") != f"Bearer {outer.token}":
                    self._error(401, "authError")
                    return None
                return url.path, body

            def do_GET(self):
                started = self._start()
                if started is None:
                    return
                if started[0].endswith("/calendarList"):
                    return self._answer(200, {"items": CALENDARS})
                event_id = started[0].rsplit("/", 1)[1]
                if event_id in outer.events:
                    return self._answer(200, {"id": event_id, "htmlLink": f"https://calendar.example/{event_id}"})
                self._error(404, "notFound")

            def do_POST(self):
                started = self._start()
                if started is None:
                    return
                body = started[1]
                if body["summary"] in outer.fail_titles:
                    return self._error(400, "invalid")
                if body["id"] in outer.events:
                    return self._error(409, "duplicate")
                outer.events[body["id"]] = body
                if outer.drop_answers:
                    outer.drop_answers -= 1
                    self.close_connection = True
                    return None
                self._answer(200, {"id": body["id"], "htmlLink": f"https://calendar.example/{body['id']}"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}/calendar/v3"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def titles(self):
        return [e["summary"] for e in self.events.values()]

    def stop(self):
        self._server.shutdown()
        self._server.server_close()
