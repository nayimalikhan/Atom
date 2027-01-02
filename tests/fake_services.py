"""Stand-ins for Google and n8n: real local web servers that keep mail, events, videos and runs in memory."""

import base64
import threading
import time
from email import message_from_bytes
from urllib.parse import parse_qsl

import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class Server:
    def __init__(self, routes):
        self._server = uvicorn.Server(uvicorn.Config(Starlette(routes=routes), port=0, log_level="error"))
        threading.Thread(target=self._server.run, daemon=True).start()
        while not self._server.started:
            time.sleep(0.01)
        self.base = f"http://127.0.0.1:{self._server.servers[0].sockets[0].getsockname()[1]}"

    def close(self):
        self._server.force_exit = self._server.should_exit = True


class FakeGoogle(Server):
    def __init__(self):
        self.who, self.scopes, self.revoked = "me@example.com", None, []
        self.mail, self.drafts, self.events, self.videos = {}, {}, {}, []
        self.calls, self.break_send = [], ""
        self.channel = {"id": "UC1", "snippet": {"title": "Space Facts"}, "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}
        self.files, self.opened = {}, []
        super().__init__([
            Route("/token", self._token, methods=["POST"]), Route("/revoke", self._revoke, methods=["POST"]),
            Route("/gmail/profile", lambda r: JSONResponse({"emailAddress": self.who})),
            Route("/gmail/messages", self._list), Route("/gmail/messages/{id}", self._message),
            Route("/gmail/messages/{id}/modify", self._modify, methods=["POST"]),
            Route("/gmail/threads/{id}", self._thread),
            Route("/gmail/drafts", self._draft, methods=["POST"]), Route("/gmail/drafts/send", self._send, methods=["POST"]),
            Route("/gmail/drafts/{id}", self._get_draft),
            Route("/calendar/users/me/calendarList", lambda r: JSONResponse({"items": [{"id": "me@example.com", "primary": True}]})),
            Route("/calendar/calendars/{c}/events", self._events, methods=["GET", "POST"]),
            Route("/calendar/calendars/{c}/events/{id}", self._event, methods=["GET", "PATCH", "DELETE"]),
            Route("/youtube/channels", lambda r: JSONResponse({"items": [self.channel]})),
            Route("/youtube/playlistItems", lambda r: JSONResponse({"items": [{"contentDetails": {"videoId": v["id"]}} for v in self.videos]})),
            Route("/youtube/videos", lambda r: JSONResponse({"items": self.videos})),
            Route("/drive/files", self._files), Route("/drive/files/{id}", self._file), Route("/drive/files/{id}/export", self._export),
            Route("/sheets/{id}/values:batchGet", lambda r: JSONResponse({"valueRanges": [{"values": [["Video", "Views"], ["Mars", 7]]}]})),
            Route("/sheets/{id}", lambda r: JSONResponse({"sheets": [{"properties": {"title": "Plan"}}]})),
            Route("/analytics/reports", lambda r: JSONResponse({"rows": [[1200, 300, 15, 3]]})),
        ])
        self.hosts = {"signin": self.base + "/signin", "token": self.base + "/token",
                      **{k: f"{self.base}/{k}" for k in ("gmail", "calendar", "drive", "sheets", "youtube", "analytics")}}

    async def _token(self, request):
        form = dict(parse_qsl((await request.body()).decode()))
        self.calls.append(form)
        if form.get("refresh_token") in self.revoked:
            return JSONResponse({"error": "invalid_grant"}, 400)
        return JSONResponse({"access_token": "pass", "refresh_token": "keep-me", "expires_in": 3600, "scope": self.scopes or ""})

    async def _revoke(self, request):
        self.revoked.append(dict(parse_qsl((await request.body()).decode()))["token"])
        return Response()

    def add_mail(self, one, sender, subject, text, labels=("INBOX", "UNREAD"), thread=None, extra=(), checked=""):
        """`checked` is what Gmail found about the sender: pass or fail."""
        home = sender.rpartition("@")[2].rstrip(">")
        extra = [*extra, *([{"name": "Authentication-Results", "value": f"mx.google.com; dmarc={checked} (p=REJECT) header.from={home}"}] if checked else [])]
        self.mail[one] = {"id": one, "threadId": thread or one, "labelIds": list(labels), "internalDate": str(int(time.time() * 1000) + len(self.mail)),
                          "snippet": text[:80], "payload": {"mimeType": "text/plain", "body": {"data": b64(text)}, "headers": [
                              {"name": "From", "value": sender}, {"name": "To", "value": "me@example.com"},
                              {"name": "Subject", "value": subject}, {"name": "Message-ID", "value": f"<{one}@x>"},
                              {"name": "Date", "value": "Thu, 31 Dec 2026 08:00:00 +0530"}, *extra]}}

    def add_file(self, one, name, parent, text="", kind="document", owner="me@example.com"):
        self.files[one] = {"id": one, "name": name, "mimeType": f"application/vnd.google-apps.{kind}", "parents": [parent], "text": text,
                           "modifiedTime": "2027-01-01T10:00:00Z", "owners": [{"emailAddress": owner}]}

    async def _files(self, request):
        q = request.query_params["q"]
        folder = "mimeType='application" in q
        return JSONResponse({"files": [f for f in self.files.values() if f"'{f['parents'][0]}' in parents" in q and f["mimeType"].endswith("folder") == folder]})

    async def _file(self, request):
        found = self.files.get(request.path_params["id"])
        return JSONResponse(found) if found else JSONResponse({}, 404)

    async def _export(self, request):
        self.opened.append(request.path_params["id"])
        return PlainTextResponse(self.files[request.path_params["id"]]["text"])

    async def _list(self, request):
        q = request.query_params["q"]
        if q.startswith("in:sent to:"):
            hit = [m for m in self.mail.values() if "SENT" in m["labelIds"] and q[11:] in str(m["payload"]["headers"])]
        else:
            hit = [m for m in self.mail.values() if "INBOX" in m["labelIds"]]
        return JSONResponse({"messages": [{"id": m["id"]} for m in hit]} if hit else {})

    async def _message(self, request):
        found = self.mail.get(request.path_params["id"])
        return JSONResponse(found) if found else JSONResponse({}, 404)

    async def _thread(self, request):
        return JSONResponse({"messages": [m for m in self.mail.values() if m["threadId"] == request.path_params["id"]]})

    async def _modify(self, request):
        mail = self.mail[request.path_params["id"]]
        gone = (await request.json())["removeLabelIds"]
        mail["labelIds"] = [x for x in mail["labelIds"] if x not in gone]
        return JSONResponse(mail)

    async def _draft(self, request):
        given = (await request.json())["message"]
        parsed = message_from_bytes(base64.urlsafe_b64decode(given["raw"]))
        one = f"d{len(self.drafts) + 1}"
        self.drafts[one] = {"id": one, "message": {
            "id": f"m{one}", "threadId": given.get("threadId", one), "labelIds": ["DRAFT"],
            "payload": {"mimeType": "text/plain", "body": {"data": b64(parsed.get_payload(decode=True).decode())},
                        "headers": [{"name": k, "value": v} for k, v in parsed.items()]}}}
        return JSONResponse({"id": one})

    async def _get_draft(self, request):
        found = self.drafts.get(request.path_params["id"])
        return JSONResponse(found) if found else JSONResponse({}, 404)

    async def _send(self, request):
        if self.break_send == "before":
            return JSONResponse({}, 503)
        message = self.drafts.pop((await request.json())["id"])["message"]
        self.mail[message["id"]] = {**message, "labelIds": ["SENT"]}
        return JSONResponse({}, 503) if self.break_send == "after" else JSONResponse({"id": message["id"]})

    async def _events(self, request):
        if request.method == "POST":
            event = await request.json()
            one = f"e{len(self.events) + 1}"
            self.events[one] = {**event, "id": one, "iCalUID": one, "etag": "1", "status": "confirmed"}
            return JSONResponse(self.events[one])
        low, high = request.query_params["timeMin"], request.query_params["timeMax"]
        hit = [e for e in self.events.values() if e["start"].get("dateTime", e["start"].get("date")) < high
               and e["end"].get("dateTime", e["end"].get("date")) > low]
        return JSONResponse({"items": hit})

    async def _event(self, request):
        event = self.events.get(request.path_params["id"])
        if not event:
            return JSONResponse({}, 404)
        if request.method == "PATCH":
            event.update(await request.json(), etag=event["etag"] + "+")
        elif request.method == "DELETE":
            event["status"] = "cancelled"
            return Response(status_code=204)
        return JSONResponse(event)


class FakeN8n(Server):
    def __init__(self):
        self.flows, self.runs, self.told = {"1": "Space Facts daily", "2": "Channel manager"}, [], []
        self.tags = False  # True for a key that may do everything
        super().__init__([
            Route("/api/v1/workflows", self._flows), Route("/api/v1/executions", self._runs),
            Route("/api/v1/executions/{id}", self._run),
            Route("/api/v1/tags", lambda r: JSONResponse({"data": []} if self.tags else {}, 200 if self.tags else 403)), Route("/webhook/admin", self._admin, methods=["POST"]),
        ])

    @staticmethod
    def _locked(request):
        return request.headers.get("x-n8n-api-key") != "good"

    async def _flows(self, request):
        if self._locked(request):
            return JSONResponse({}, 401)
        return JSONResponse({"data": [{"id": k, "name": v} for k, v in self.flows.items()], "nextCursor": None})

    def add_run(self, one, workflow, status, at, step="", why=""):
        self.runs.insert(0, {"id": one, "workflowId": workflow, "status": status, "startedAt": at, "stoppedAt": at,
                             "data": {"resultData": {"lastNodeExecuted": step, "error": {"message": why, "node": {"name": step}}}},
                             "workflowData": {"name": self.flows[workflow]}})

    async def _runs(self, request):
        wanted = request.query_params.get("status")
        return JSONResponse({"data": [r for r in self.runs if not wanted or r["status"] == wanted]})

    async def _run(self, request):
        return JSONResponse(next(r for r in self.runs if r["id"] == request.path_params["id"]))

    async def _admin(self, request):
        self.told.append((await request.json())["message"])
        return PlainTextResponse("On it.")


class FakeTelegram(Server):
    """Holds what the owner sends until Atom asks for it, and keeps what Atom sends back."""

    TOKEN = "123:" + "a" * 35

    def __init__(self):
        self.updates, self.sent, self.voice = [], [], b""
        super().__init__([
            Route("/bot{token}/{method}", self._call, methods=["POST"]),
            Route("/file/bot{token}/{path}", lambda r: Response(self.voice)),
        ])

    def says(self, text="", sender=7, chat="private", **more):
        self.updates.append({"update_id": len(self.updates) + 1, "message": {
            "from": {"id": sender}, "chat": {"id": sender, "type": chat}, "text": text, **more}})

    def presses(self, data, sender=7):
        self.updates.append({"update_id": len(self.updates) + 1, "callback_query": {"id": "q", "from": {"id": sender}, "data": data}})

    async def _call(self, request):
        if request.path_params["token"] != self.TOKEN:
            return JSONResponse({"ok": False, "error_code": 401}, 401)
        given, method, result = await request.json(), request.path_params["method"], True
        if method == "getMe":
            result = {"username": "my_atom_bot"}
        elif method == "getUpdates":
            result = [u for u in self.updates if u["update_id"] >= given["offset"]]
        elif method == "getFile":
            result = {"file_path": "voice.oga"}
        elif method == "sendMessage":
            self.sent.append(given)
        return JSONResponse({"ok": True, "result": result})
