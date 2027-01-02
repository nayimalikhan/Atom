"""Google Calendar: see every calendar, add the owner's own events, and ask before touching anyone else's time."""

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import quote

from ..lookup import near
from ..tools import BETWEEN, Tool, ToolError
from .google import WHICH, Google

ANSWERS = {"yes": "accepted", "no": "declined", "maybe": "tentative"}


def _moment(text: str) -> datetime:
    try:
        return datetime.fromisoformat(text.strip()).astimezone()
    except ValueError as e:
        raise ToolError("Give the time as YYYY-MM-DD HH:MM.") from e


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError as e:
        raise ToolError("Give the day as YYYY-MM-DD.") from e


def _whole_day(text: str) -> bool:
    return len(text.strip()) == 10


def _guests(text: str) -> list[str]:
    people = [p for p in re.split(r"[,;\s]+", text) if p]
    if any(not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", p) for p in people):
        raise ToolError("I need each guest's full email address.")
    return people


class Diary:
    name = "Google Calendar"

    def __init__(self, google: Google):
        self.google = google

    @property
    def ready(self) -> bool:
        return bool(self.google.accounts("mail", "calendar"))

    def _path(self, event_id: str) -> tuple[str, str]:
        parts = event_id.strip().split("|")
        if len(parts) != 3 or not re.fullmatch(r"[\w-]+", parts[2]):
            raise ToolError("I need the event's id, as shown in the calendar.")
        account = self.google.account(parts[0])["id"]
        return account, f"/calendars/{quote(parts[1], safe='')}/events/{parts[2]}"

    def _get(self, event_id: str) -> dict:
        account, path = self._path(event_id)
        event = self.google.call(account, "GET", "calendar", path)
        if event.get("status") == "cancelled":
            raise ToolError("That event has been cancelled.")
        return self._neat(event, event_id)

    @staticmethod
    def _neat(event: dict, event_id: str) -> dict:
        begin, end = event["start"], event["end"]
        whole = "date" in begin
        mine = next((a for a in event.get("attendees", []) if a.get("self")), {})
        return {
            "id": event_id, "title": event.get("summary", "(no title)"), "whole": whole, "etag": event.get("etag", ""),
            "start": datetime.fromisoformat(begin["date"]).astimezone() if whole
            else datetime.fromisoformat(begin["dateTime"]).astimezone(),
            "end": datetime.fromisoformat(end["date"]).astimezone() if whole
            else datetime.fromisoformat(end["dateTime"]).astimezone(),
            "guests": [a.get("email", "") for a in event.get("attendees", []) if not a.get("self") and not a.get("resource")],
            "answer": mine.get("responseStatus", ""), "place": event.get("location", ""), "uid": event.get("iCalUID", event_id),
            "busy": event.get("transparency") != "transparent",
        }

    def _left_out(self, event: dict) -> bool:
        people = [event.get("organizer") or {}, event.get("creator") or {}, *event.get("attendees", [])]
        return self.google.left_out([p.get("email", "") for p in people])

    def between(self, begin: datetime, end: datetime, which: str = "") -> list[dict]:
        """Every event in that time, from every calendar the owner has switched on, each listed once."""
        def calendars(account):
            listed = self.google.call(account["id"], "GET", "calendar", "/users/me/calendarList")
            return [(account["id"], c["id"]) for c in listed.get("items", []) if c.get("selected") or c.get("primary")]

        def events(where):
            account, calendar = where
            params, out = {"timeMin": begin.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true",
                           "orderBy": "startTime", "maxResults": 250}, []
            while True:
                page = self.google.call(account, "GET", "calendar", f"/calendars/{quote(calendar, safe='')}/events", params=params)
                out += [self._neat(e, f"{account}|{calendar}|{e['id']}") for e in page.get("items", [])
                        if e.get("status") != "cancelled" and not self._left_out(e)]
                if not page.get("nextPageToken"):
                    return out
                params["pageToken"] = page["nextPageToken"]

        with ThreadPoolExecutor(6) as pool:
            wanted = [w for group in pool.map(calendars, self.google.accounts("mail", "calendar", which)) for w in group]
            found = [e for group in pool.map(events, wanted) for e in group]
        once = {}
        for event in found:
            if event["answer"] != "declined":
                first = once.setdefault((event["uid"], event["start"]), event)
                side = self.google.side(event["id"].partition("|")[0])
                first["sides"] = [*first.get("sides", []), *([side] if side and side not in first.get("sides", []) else [])]
        return sorted(once.values(), key=lambda e: (e["start"], not e["whole"]))

    def today(self) -> list[dict]:
        begin = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        return self.between(begin, begin + timedelta(days=1))

    @staticmethod
    def clashes(events: list[dict]) -> list[tuple[dict, dict]]:
        real = [e for e in events if not e["whole"] and e["busy"]]
        return [(a, b) for n, a in enumerate(real) for b in real[n + 1:] if a["start"] < b["end"] and b["start"] < a["end"]]

    @staticmethod
    def line(event: dict) -> str:
        time = "All day" if event["whole"] else f"{event['start']:%H:%M} to {event['end']:%H:%M}"
        place = f", at {event['place']}" if event["place"] else ""
        guests = f", with {', '.join(event['guests'][:5])}" if event["guests"] else ""
        open_ = ", not answered yet" if event["answer"] == "needsAction" else ""
        return f"{time}: {event['title']}{place}{guests}{open_}{f" [{" and ".join(event["sides"])}]" if event.get("sides") else ""}"

    # Tools
    def _see(self, args: dict) -> str:
        first = _day(args["first_day"])
        last = _day(args["last_day"]) if args["last_day"].strip() else first
        if last < first or (last - first).days > 62:
            raise ToolError("I can look at up to two months at a time.")
        begin = datetime.combine(first, datetime.min.time()).astimezone()
        events = self.between(begin, datetime.combine(last + timedelta(days=1), datetime.min.time()).astimezone(), args["account"])
        if not events:
            return "Nothing is in the calendar then."
        rows = [f"id: {e['id']}\n{e['start']:%A %d %b}{near(e['start'].date())}, {self.line(e)}" for e in events]
        overlap = [f"Clash: {a['title']} and {b['title']} overlap on {a['start']:%a %d %b}." for a, b in self.clashes(events)]
        return BETWEEN.join(rows + overlap)

    def _times(self, args: dict) -> tuple[dict, dict, datetime, datetime]:
        if _whole_day(args["start"]):
            first = _day(args["start"])
            last = _day(args["end"]) if args["end"].strip() else first
            if last < first:
                raise ToolError("The end is before the start.")
            after = last + timedelta(days=1)
            midnight = datetime.min.time()
            return ({"date": first.isoformat()}, {"date": after.isoformat()},
                    datetime.combine(first, midnight).astimezone(), datetime.combine(after, midnight).astimezone())
        begin = _moment(args["start"])
        end = _moment(args["end"]) if args["end"].strip() else begin + timedelta(hours=1)
        if end <= begin:
            raise ToolError("The end is before the start.")
        return {"dateTime": begin.isoformat()}, {"dateTime": end.isoformat()}, begin, end

    def _add(self, args: dict) -> str:
        begin, end, starts, ends = self._times(args)
        account = self.google.accounts("mail")[0]["id"]
        guests = _guests(args["guests"])
        body = {"summary": args["title"], "start": begin, "end": end, "location": args["place"],
                "attendees": [{"email": g} for g in guests]}
        made = self.google.call(account, "POST", "calendar", "/calendars/primary/events", body=body,
                                params={"sendUpdates": "all" if guests else "none"})
        event = self._neat(made, f"{account}|primary|{made['id']}")
        others = [e for e in self.between(starts, ends) if e["uid"] != event["uid"] and e["busy"] and not e["whole"]]
        clash = f"\nThis overlaps {', '.join(e['title'] for e in others)}." if others and not event["whole"] else ""
        return f"Added {event['start']:%A %d %B}, {self.line(event)}{clash}\nid: {event['id']}"

    def _added(self, args: dict, out: str) -> bool:
        event = self._get(out.rsplit("id: ", 1)[1])
        return event["title"] == args["title"] and event["start"] == self._times(args)[2]

    def _move(self, args: dict) -> str:
        account, path = self._path(args["id"])
        begin, end, *_ = self._times(args)
        self.google.call(account, "PATCH", "calendar", path, body={"start": begin, "end": end}, params={"sendUpdates": "all"})
        return f"Moved to {self.line(self._get(args['id']))}"

    def _cancel(self, args: dict) -> str:
        title = self._get(args["id"])["title"]
        account, path = self._path(args["id"])
        self.google.call(account, "DELETE", "calendar", path, params={"sendUpdates": "all"})
        return f"Cancelled {title}"

    def _cancelled(self, args: dict, out: str) -> bool:
        try:
            self._get(args["id"])
        except ToolError as e:
            return "cancelled" in str(e) or "can't find" in str(e)
        return False

    def _reply(self, args: dict) -> str:
        account, path = self._path(args["id"])
        answer = ANSWERS.get(args["answer"].strip().lower())
        event = self.google.call(account, "GET", "calendar", path)
        mine = [a for a in event.get("attendees", []) if a.get("self")]
        if not answer or not mine:
            raise ToolError("Answer yes, no or maybe, to an event you were invited to.")
        mine[0]["responseStatus"] = answer
        self.google.call(account, "PATCH", "calendar", path, body={"attendees": event["attendees"]}, params={"sendUpdates": "all"})
        return f"Answered {args['answer']} to {event.get('summary', 'the invitation')}"

    def _about(self, args: dict) -> str:
        event = self._get(args["id"])
        return f"{event['start']:%A %d %B}, {self.line(event)}"

    def _add_preview(self, args: dict) -> str:
        *_, starts, ends = self._times(args)
        guests = _guests(args["guests"])
        time = "all day" if _whole_day(args["start"]) else f"{starts:%H:%M} to {ends:%H:%M}"
        return (f"Add “{args['title']}”{' and invite people' if guests else ''}.\n\n{starts:%A %d %B %Y}, {time}\n{args['place']}\n"
                + (f"Invitations go to: {', '.join(guests)}" if guests else "")).strip()

    def tools(self) -> list[Tool]:
        print_ = lambda a: self._get(a["id"])["etag"]
        an_id = {"id": "Its id from see_calendar"}
        times = {"start": "YYYY-MM-DD HH:MM local time, or YYYY-MM-DD for all day", "end": "The same form, or empty for one hour"}
        tools = [
            Tool("see_calendar", "See the owner's events, with clashes.",
                 {"first_day": "YYYY-MM-DD", "last_day": "YYYY-MM-DD, or empty for one day", "account": WHICH}, rule=lambda a: "calendar.read",
                 run=self._see, check=lambda a, out: True, outside=True, noun="the calendar"),
            Tool("add_event", "Put an event in the owner's calendar. Inviting guests needs approval.",
                 {"title": "Short title", **times, "guests": "Email addresses to invite, or empty", "place": "Where, or empty"},
                 rule=lambda a: "calendar.invite" if _guests(a["guests"]) else "calendar.add", run=self._add,
                 check=self._added, preview=self._add_preview),
            Tool("change_event", "Move an event to another time. The owner must approve it.", {**an_id, **times},
                 rule=lambda a: "calendar.move", run=self._move, noun="the event", fingerprint=print_,
                 check=lambda a, out: self._get(a["id"])["start"] == self._times(a)[2],
                 preview=lambda a: f"Move this event.\n\nNow: {self._about(a)}\nNew time: {self._times(a)[2]:%A %d %B, %H:%M} to "
                                   f"{self._times(a)[3]:%H:%M}\nAny guests will be told."),
            Tool("cancel_event", "Cancel an event. The owner must approve it.", an_id, rule=lambda a: "calendar.cancel",
                 run=self._cancel, check=self._cancelled, noun="the event", fingerprint=print_,
                 preview=lambda a: f"Cancel this event.\n\n{self._about(a)}\nAny guests will be told."),
            Tool("answer_invite", "Answer an invitation. The owner must approve it.", {**an_id, "answer": "yes, no or maybe"},
                 rule=lambda a: "calendar.answer", run=self._reply, noun="the invitation", fingerprint=print_,
                 check=lambda a, out: self._get(a["id"])["answer"] == ANSWERS[a["answer"].strip().lower()],
                 preview=lambda a: f"Answer “{a['answer']}” to this invitation.\n\n{self._about(a)}"),
        ]
        return tools if self.google.accounts("mail", "write") or not self.ready else tools[:1]
