"""YouTube: what went out, what is scheduled and how each channel is doing. Atom can only read."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from ..tools import BETWEEN, Tool, ToolError
from .google import Google

LAG = 3  # YouTube's own figures arrive two to three days late


class Channels:
    name = "YouTube"

    def __init__(self, google: Google):
        self.google = google

    @property
    def ready(self) -> bool:
        return bool(self.google.accounts("youtube"))

    def videos(self, account: str, most: int = 15) -> list[dict]:
        """The newest uploads. A private video with a publish time is one that is still scheduled."""
        channel = self.google.call(account, "GET", "youtube", "/channels", params={"part": "contentDetails", "mine": "true"})
        uploads = channel["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
        try:
            listed = self.google.call(account, "GET", "youtube", "/playlistItems",
                                      params={"part": "contentDetails", "playlistId": uploads, "maxResults": most})
        except ToolError as e:
            if "can't find" in str(e):  # a channel without any uploads has no such list
                return []
            raise
        ids = [i["contentDetails"]["videoId"] for i in listed.get("items", [])]
        if not ids:
            return []
        found = self.google.call(account, "GET", "youtube", "/videos",
                                 params={"part": "snippet,status,statistics", "id": ",".join(ids)})
        rows = []
        for v in found.get("items", []):
            planned = v["status"].get("publishAt")
            rows.append({
                "title": v["snippet"]["title"], "url": f"https://youtu.be/{v['id']}", "views": int(v.get("statistics", {}).get("viewCount", 0)),
                "at": datetime.fromisoformat(planned or v["snippet"]["publishedAt"]).astimezone(),
                "state": "scheduled" if planned else {"public": "out"}.get(v["status"]["privacyStatus"], v["status"]["privacyStatus"]),
                "problem": v["status"].get("rejectionReason") or v["status"].get("failureReason") or "",
            })
        return sorted(rows, key=lambda r: r["at"], reverse=True)

    def week(self, account: str) -> dict:
        """The last seven full days of figures, against the seven before."""
        end = date.today() - timedelta(days=LAG)

        def total(last: date) -> list:
            report = self.google.call(account, "GET", "analytics", "/reports", params={
                "ids": "channel==MINE", "startDate": (last - timedelta(days=6)).isoformat(), "endDate": last.isoformat(),
                "metrics": "views,estimatedMinutesWatched,subscribersGained,subscribersLost"})
            return (report.get("rows") or [[0, 0, 0, 0]])[0]

        now, before = total(end), total(end - timedelta(days=7))
        return {"until": end, "views": now[0], "views_before": before[0], "minutes": now[1], "minutes_before": before[1],
                "subscribers": now[2] - now[3]}

    def report(self) -> list[dict]:
        def one(account):
            row = {"name": account["name"], "videos": [], "week": None, "problem": ""}
            try:
                row["videos"] = self.videos(account["id"])
                row["week"] = self.week(account["id"])
            except ToolError as e:
                row["problem"] = str(e)
            return row

        with ThreadPoolExecutor(4) as pool:
            return list(pool.map(one, self.google.accounts("youtube")))

    @staticmethod
    def today_line(row: dict) -> str:
        """Did today's videos go out? Straight from YouTube, with no AI in between."""
        if row["problem"]:
            return f"{row['name']}: I couldn't check. {row['problem']}"
        today = [v for v in row["videos"] if v["at"].date() == date.today()]
        out = [v for v in today if v["state"] == "out"]
        later = [v for v in today if v["state"] == "scheduled"]
        stuck = [v for v in today if v["state"] not in ("out", "scheduled")]
        parts = [f"{len(out)} out today" if out else "nothing out yet today"]
        parts += [f"“{v['title']}” is due at {v['at']:%H:%M}" for v in later]
        parts += [f"“{v['title']}” is still {v['state']}{' (' + v['problem'] + ')' if v['problem'] else ''}" for v in stuck]
        return f"{row['name']}: {', '.join(parts)}"

    @staticmethod
    def week_line(row: dict) -> str:
        week = row["week"]
        if not week:
            return ""
        change = f"{(week['views'] / week['views_before'] - 1) * 100:+.0f}% on the week before" if week["views_before"] else "no earlier week to compare"
        return (f"{week['views']:,} views in the 7 days to {week['until']:%d %b} ({change}), "
                f"{week['subscribers']:+,} subscribers")

    def _see(self, args: dict) -> str:
        return BETWEEN.join("\n".join([
            self.today_line(row), self.week_line(row),
            *(f"{v['at']:%a %d %b %H:%M} | {v['state']} | {v['views']:,} views | {v['title']} | {v['url']}" for v in row["videos"]),
        ]) for row in self.report())

    def tools(self) -> list[Tool]:
        return [Tool("see_channels", "How each of the owner's YouTube channels is doing: today's videos, the newest uploads, "
                     "what is scheduled and the week's figures.", {}, rule=lambda a: "channels.read", run=self._see,
                     check=lambda a, out: True, outside=True, noun="the YouTube channels")]
