"""A stand-in for Google Calendar on this machine: a real HTTP server with the few calls the Android client makes.

The Android tests start the same server inside the app (see android/app/src/androidTest).
"""
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CALENDARS = [{"id": "work@group.calendar.google.com", "summary": "Work", "accessRole": "writer"},
             {"id": "me@example.com", "summary": "me@example.com", "primary": True, "accessRole": "owner"},
             {"id": "team@group.calendar.google.com", "summary": "Team", "accessRole": "reader"}]
_ROLES = ["freeBusyReader", "reader", "writer", "owner"]


def _moment(value):
    import datetime as dt
    if "dateTime" in value:
        return dt.datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
    return dt.datetime.combine(dt.date.fromisoformat(value["date"]), dt.time(), dt.timezone(dt.timedelta(hours=8)))


class FakeGoogle:
    def __init__(self, token="good-token"):
        self.token = token
        self.others = {}          # token -> address of another account, which has only its primary calendar
        self.events = {}          # id -> body, as created
        self.creators = {}        # id -> token it was created with
        self.requests = []        # (method, path, query)
        self.fail_titles = set()  # answered with 400
        self.drop_answers = 0     # store the event, then close the connection without answering
        self.existing = {}        # calendar id -> events already in it (events.list answers with them)
        self.unreadable = set()   # calendar ids whose events.list is refused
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

            def _token(self):
                return self.headers.get("Authorization", "").removeprefix("Bearer ")

            def _start(self):
                url = urllib.parse.urlsplit(self.path)
                outer.requests.append((self.command, urllib.parse.unquote(url.path), dict(urllib.parse.parse_qsl(url.query))))
                size = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(size)) if size else None
                if self._token() != outer.token and self._token() not in outer.others:
                    self._error(401, "authError")
                    return None
                return url.path, body

            def do_GET(self):
                started = self._start()
                if started is None:
                    return
                query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
                if started[0].endswith("/calendarList"):
                    if self._token() in outer.others:
                        email = outer.others[self._token()]
                        return self._answer(200, {"items": [
                            {"id": email, "summary": email, "primary": True, "accessRole": "owner"}]})
                    least = _ROLES.index(query.get("minAccessRole", "freeBusyReader"))
                    return self._answer(200, {"items": [c for c in CALENDARS if _ROLES.index(c["accessRole"]) >= least]})
                if started[0].endswith("/events"):
                    calendar = urllib.parse.unquote(started[0].rsplit("/", 2)[1])
                    if calendar in outer.unreadable:
                        return self._error(403, "forbidden")
                    import datetime as dt
                    low = dt.datetime.fromisoformat(query["timeMin"])
                    high = dt.datetime.fromisoformat(query["timeMax"])
                    found = [e for e in outer.existing.get(calendar, [])
                             if _moment(e["end"]) > low and _moment(e["start"]) < high]
                    return self._answer(200, {"items": found})
                event_id = started[0].rsplit("/", 1)[1]
                for event in sum(outer.existing.values(), []):
                    if event.get("id") == event_id:
                        return self._answer(200, event)
                if event_id in outer.events:
                    return self._answer(200, {"id": event_id, "htmlLink": f"https://calendar.example/{event_id}"})
                self._error(404, "notFound")

            def do_PATCH(self):
                started = self._start()
                if started is None:
                    return
                calendar, _, event_id = urllib.parse.unquote(started[0]).split("/calendars/")[1].split("/")
                event = next((e for e in outer.existing.get(calendar, []) if e.get("id") == event_id), None)
                if event is None:
                    return self._error(404, "notFound")
                if self.headers.get("If-Match") != event["etag"]:
                    return self._error(412, "conditionNotMet")
                for key, value in started[1].items():
                    if isinstance(value, dict):
                        value = {k: v for k, v in {**event.get(key, {}), **value}.items() if v is not None}
                        if "dateTime" in value and "+" not in value["dateTime"]:
                            value["dateTime"] += "+08:00"
                    event[key] = value
                event["etag"] = f'"{int(event["etag"].strip(chr(34))) + 1}"'
                if outer.drop_answers:
                    outer.drop_answers -= 1
                    self.close_connection = True
                    return None
                self._answer(200, event)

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
                outer.creators[body["id"]] = self._token()
                if outer.drop_answers:
                    outer.drop_answers -= 1
                    self.close_connection = True
                    return None
                self._answer(200, {"id": body["id"], "htmlLink": f"https://calendar.example/{body['id']}"})

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}/calendar/v3"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def add_existing(self, calendar, title, start, end, **more):
        """Put an event in a calendar (start and end as ISO date-times with an offset). Returns it."""
        event = {"id": f"old{sum(map(len, self.existing.values()))}", "etag": '"1"', "summary": title,
                 "htmlLink": "https://calendar.example/old", "organizer": {"self": True},
                 "start": {"dateTime": start}, "end": {"dateTime": end}, **more}
        self.existing.setdefault(calendar, []).append(event)
        return event

    def titles(self):
        return [e["summary"] for e in self.events.values()]

    def stop(self):
        self._server.shutdown()
        self._server.server_close()
