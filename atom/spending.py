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
        prices = self.settings["prices"]
        price = prices["models"].get(model)
        if not price:
            raise LimitReached(f"Atom has no price for {model}, so it won't use it.")
        read, write = tokens.get("cache_read", 0), tokens.get("cache_write", 0)
        usd = (tokens["input"] + 0.1 * read + 1.25 * write) * price["input"] + tokens["output"] * price["output"]
        return usd / 1_000_000 * prices["usd_to_inr"] * (1 + prices["tax"])

    def month_total(self) -> float:
        month = time.strftime("%Y-%m")
        return self.db.execute("SELECT COALESCE(SUM(cost), 0) FROM spending WHERE month=?", (month,)).fetchone()[0]

    def warning(self) -> bool:
        warn = self.settings["limits"]["warn"]
        return warn > 0 and self.month_total() >= warn

    def reserve(self, model: str, input_tokens: int, max_output: int) -> int:
        stop = self.settings["limits"]["stop"]
        if stop <= 0:
            raise LimitReached("Claude is off until you choose a monthly spending limit in Settings.")
        most = self._cost(model, {"input": 1.25 * input_tokens, "output": max_output})
        if self.month_total() + most > stop:
            raise LimitReached(f"This could take the month past your ₹{stop:,.0f} limit, so I haven't used Claude.")
        return self.db.execute(
            "INSERT INTO spending (at, month, model, cost) VALUES (?,?,?,?)",
            (time.time(), time.strftime("%Y-%m"), model, most),
        ).lastrowid

    def settle(self, reservation: int, used: list[tuple[str, dict]]) -> None:
        """Replace the reservation with the real cost. If this is never called, the reservation stands."""
        cost = 0.0
        for model, tokens in used:
            try:
                cost += self._cost(model, tokens)
            except LimitReached:  # a stand-in model with no listed price: keep the cautious figure
                return
        self.db.execute("UPDATE spending SET cost=?, settled=1 WHERE id=?", (cost, reservation))
