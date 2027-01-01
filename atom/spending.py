"""The monthly spending limit. The most a request could cost is set aside before it is sent."""

import time

from .settings import Settings
from .store import Store


class LimitReached(Exception):
    """Paid AI must not be used. The message says why."""


class Spending:
    def __init__(self, settings: Settings, store: Store):
        self.settings, self.db = settings, store.db

    def _cost(self, model: str, tokens: dict) -> float:
        price = self.settings["prices"]["models"].get(model)
        if not price:
            raise LimitReached(f"Atom has no price for {model}, so it won't use it.")
        read, write = tokens.get("cache_read", 0), tokens.get("cache_write", 0)
        usd = (tokens["input"] + 1.25 * write) * price["input"] + read * price.get("cached", 0.1 * price["input"]) + tokens["output"] * price["output"]
        return usd / 1_000_000 + tokens.get("searches", 0) * self.settings["prices"]["search"]

    def month_total(self) -> float:
        month = time.strftime("%Y-%m")
        return self.db.execute("SELECT COALESCE(SUM(usd), 0) FROM spending WHERE month=?", (month,)).fetchone()[0]

    def used(self) -> dict:
        """This month and today: dollars, requests and tokens. `uncounted` are from before tokens were kept."""
        today = time.mktime((*time.localtime()[:3], 0, 0, 0, 0, 0, -1))
        row = self.db.execute(
            "SELECT COALESCE(SUM(usd), 0) AS month, COALESCE(SUM(tokens_in), 0) AS read, COALESCE(SUM(tokens_out), 0) AS written, "
            "SUM(tokens_in IS NULL AND usd > 0) AS uncounted, COALESCE(SUM(CASE WHEN at >= ? THEN usd END), 0) AS today, "
            "SUM(at >= ? AND usd > 0) AS requests FROM spending WHERE month=?", (today, today, time.strftime("%Y-%m"))).fetchone()
        each = {name: self.db.execute("SELECT COALESCE(SUM(usd), 0) FROM spending WHERE month=? AND model LIKE ?",
                                      (time.strftime("%Y-%m"), f"{name}%")).fetchone()[0] for name in ("claude", "gpt")}
        return {name: value or 0 for name, value in dict(row).items()} | {"each": each}

    def warning(self) -> bool:
        warn = self.settings["monthly_usd"]["warn"]
        return warn > 0 and self.month_total() >= warn

    def reserve(self, model: str, input_tokens: int, max_output: int, searches: int = 0) -> int:
        stop = self.settings["monthly_usd"]["stop"]
        if stop <= 0:
            raise LimitReached("Claude and GPT are off until you choose a monthly spending limit in Settings.")
        most = self._cost(model, {"input": 1.25 * input_tokens, "output": max_output, "searches": searches})
        if self.month_total() + most > stop:
            raise LimitReached(f"This could take the month past your ${stop:,.2f} limit, so I haven't used a paid AI.")
        return self.db.execute(
            "INSERT INTO spending (at, month, model, usd) VALUES (?,?,?,?)",
            (time.time(), time.strftime("%Y-%m"), model, most),
        ).lastrowid

    def settle(self, reservation: int, used: list[tuple[str, dict]]) -> None:
        """Replace the reservation with the real cost. If this is never called, the reservation stands."""
        cost = 0.0
        read = sum(t["input"] + t.get("cache_read", 0) + t.get("cache_write", 0) for _, t in used)
        written = sum(t["output"] for _, t in used)
        self.db.execute("UPDATE spending SET tokens_in=?, tokens_out=? WHERE id=?", (read, written, reservation))
        for model, tokens in used:
            try:
                cost += self._cost(model, tokens)
            except LimitReached:  # a stand-in model with no listed price: keep the cautious figure
                return
        self.db.execute("UPDATE spending SET usd=?, settled=1 WHERE id=?", (cost, reservation))
