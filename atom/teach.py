"""How Atom learns from the owner what deserves attention in the inbox.

What matters is learned quickly, and what can be ignored slowly. "This needed me" counts at once for closely similar
email. A group is set aside only after the owner's own yes, and even then an email with a real reason still comes up.
"""

import json
import random
import time
from collections import Counter

from .privacy import hide_secrets
from .senders import address, called, sender
from .tools import ToolError

DAY = 86400
NOT = {"unimportant": "Not important", "irrelevant": "Irrelevant", "mistake": "Wrong hit",
       "not_me": "Not for me", "kind": "Wrong kind of email"}  # the last two are older answers, still counted
MISREAD = ("mistake", "kind")  # Atom saw a reason that wasn't there
WRONG = {**NOT, "handled": "Done", "later": "Need some time"}
TEACHES = ("needs", "right", *NOT)  # "done" and "need some time" say nothing about the sender
REASONS = {
    "choose": "Asks you to choose something", "failed": "Something failed", "date": "A date is close", "changes": "Something of yours is changing",
    "person": "Someone is waiting for you", "fix": "Some details need fixing",
}
UNLESS = "unless something failed, is changing or needs you"
CARDS, LEAST, REST = 3, 3, 30 * DAY  # group cards a day, emails before a group is worth asking about, days before asking again
TRIAL = 14 * DAY  # a new rule stays in full view this long, and until the owner has looked at it


def plural(n: int, word: str = "email") -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


class Lessons:
    """What was said so far, ready to compare an email with."""

    def __init__(self, rows: list[dict]):
        self.rows = [r for r in rows if r["said"] in TEACHES and r["about"].get("key")]

    def similar(self, m: dict) -> bool | None:
        """Did the owner's last word on an email just like this one say it needed them?"""
        for row in reversed(self.rows):
            a = row["about"]
            if a["key"] == m["key"] and a["reason"] == m["reason"] and (m["reason"] or a["shape"] == m["shape"]):
                return row["said"] in ("needs", "right")
        return None

    def travels(self, m: dict) -> str:
        """The reason carries over to senders the owner never judged. The sender doesn't."""
        if not m["reason"]:
            return ""
        alike = [r for r in self.rows if (r["about"]["kind"], r["about"]["reason"]) == (m["kind"], m["reason"])]
        if any(r["said"] in ("needs", "right") for r in alike):
            return "up"
        return "down" if len({r["about"]["key"] for r in alike if r["said"] in MISREAD}) > 1 else ""

    def doubted(self, key: str) -> int:
        """How strongly the owner's own words speak against this group. Two or more, and it is worth asking about.
        Each day counts once, "irrelevant" counts double, and a wrong hit was Atom's mistake, not the sender's."""
        days: dict[str, int] = {}
        for r in self.rows:
            if r["about"]["key"] == key and r["said"] in NOT and r["said"] != "mistake":
                days[r["about"]["day"]] = max(days.get(r["about"]["day"], 0), 2 if r["said"] == "irrelevant" else 1)
        return sum(days.values())


def place(m: dict, rule: dict | None, lessons: Lessons) -> tuple[str, str]:
    """The pile one email belongs on, and the reason shown with it."""
    rule = rule if rule and not rule["stopped"] and m["ok"] == "pass" else None
    quiet, known = bool(rule) and rule["choice"] == "aside", m["key"] and m["ok"] == "pass"
    alike = lessons.similar(m) if known else None
    if m["kind"] == "person":
        pile = "needs" if m["why"] in ("asks", "decide", "waiting") else "unsure"
        if pile == "needs":
            return ("unsure", "") if alike is False or m["hint"] == "no" else (pile, "")
        if m["why"] == "job":
            return pile, ""
        if alike or rule and rule["choice"] == "show":
            return "needs", "taught"
        return ("aside", "") if quiet and m["by"] == "ai" and not m["flag"] else (pile, "")
    if rule and rule["choice"] == "show":
        return "needs", "show"
    if alike:
        return "needs", "taught"
    loud = m["kind"] in ("offers", "news")  # "choose now" and "ends tonight" are how those always sound
    if m["reason"] and not (loud and m["reason"] in ("choose", "date")):
        carries = lessons.travels(m) if known else ""
        sure = (m["who"] == "you" or carries == "up") and carries != "down" and not loud and alike is None and m["hint"] != "no"
        return ("needs" if sure else "unsure"), m["reason"]
    if m["flag"] == "guard" or m["flag"] == "urgent" and not (quiet and m["by"] == "ai"):
        return "unsure", m["flag"]
    return ("unsure", "like") if m["hint"] == "yes" else ("aside", "")


class Teach:
    def __init__(self, inbox, feedback):
        self.inbox, self.feedback, self.store = inbox, feedback, inbox.store

    def _day(self) -> str:
        return time.strftime("%Y-%m-%d", time.localtime(self.inbox.now()))

    def _live(self) -> list[dict]:
        """Every email now in view, what was worked out about it, and who sent it."""
        known, rows = self.inbox._known(), self.inbox.rows
        return [{**known[i], "from": rows[i]["from"], "subject": rows[i]["subject"]} for i in list(self.inbox.current) if i in known and i in rows]

    def sort_again(self) -> None:
        rules, lessons = self.feedback.rules(), Lessons(self.feedback.all())
        for m in self._live():
            if m["by"] == "you" or m["pile"] == "shut" or not m["kind"]:
                continue
            pile, note = place(m, rules.get(m["key"]), lessons)
            if (pile, note) != (m["pile"], m["note"]):
                self.store.db.execute("UPDATE mail SET pile=?, note=? WHERE id=? AND by<>'you'", (pile, note, m["id"]))

    def _name(self, key: str, live: list[dict]) -> str:
        names = Counter(address(m["from"])[0] or address(m["from"])[1] for m in live if key and m["key"] == key)
        return called(names.most_common(1)[0][0], key.rpartition("|")[2]) if names else ""

    # One email: right, wrong, or "this did need me"
    def say(self, one: str, said: str) -> dict:
        m = next(iter(self.store._rows("SELECT * FROM mail WHERE id=?", one)), None)
        if not m or m["pile"] == "shut":
            raise ToolError("I can't find that email any more.")
        if said not in ("needs", "right", *WRONG):
            raise ToolError("I didn't understand that answer.")
        rules = self.feedback.rules()
        rule, name = rules.get(m["key"]), self._name(m["key"], self._live())
        before = {"mail": {k: m[k] for k in ("pile", "why", "by", "note", "until")}}
        missed = said == "needs" and m["pile"] == "aside" and rule and rule["choice"] == "aside" and not rule["stopped"]
        if missed:
            before |= {"key": m["key"], "rule": rule}
            self.feedback.rule(m["key"], {**rule, "stopped": 1})
        about = {k: m[k] for k in ("key", "kind", "reason", "shape")} | {"day": self._day()}
        done = self.feedback.add(one, m["pile"], said, about, before)
        if said == "later":
            self.store.db.execute("UPDATE mail SET until=? WHERE id=?", (self._tomorrow(), one))
        else:
            self.store.db.execute("UPDATE mail SET pile=?, by='you' WHERE id=?", ("needs" if said in ("needs", "right") else "done", one))
        self.sort_again()
        return {"text": self._told(said, m, name, bool(missed)), "undo": done}

    def _tomorrow(self) -> float:
        t = time.localtime(self.inbox.now())
        return time.mktime((t.tm_year, t.tm_mon, t.tm_mday + 1, 6, 0, 0, 0, 0, -1))

    def _told(self, said: str, m: dict, name: str, missed: bool) -> str:
        """Written by code from what was really stored."""
        if said == "later":
            return "I’ll show it again tomorrow. I learned nothing about the sender from this."
        if said == "handled":
            return "Off your list. I learned nothing about the sender from this."
        if not m["key"]:
            return ("I moved that email. " if said == "needs" else "Noted. ") + "I couldn’t confirm who sent it, so I learned nothing about the sender."
        if said in ("needs", "right"):
            start = "Thank you. " if said == "right" else "Sorry I missed that. " if m["pile"] == "aside" else "It’s on your list. "
            return start + f"I’ll bring you closely similar {name} straight away." + (f" I’ve also stopped setting {name} aside." if missed else "")
        if said == "mistake":
            reason = REASONS.get(m["reason"], "")
            seen = f"“{reason}” was the wrong reason" if reason else "I picked it up by mistake"
            return f"Off your list. {seen}, so I’ll trust that less in {name} like this one. It doesn’t count against the sender."
        if Lessons(self.feedback.all()).doubted(m["key"]) > 1:
            return f"Off your list. I’ll soon ask whether to set {name} aside. I won’t hide any without your yes."
        return f"Off your list. {name[:1].upper()}{name[1:]} like this one now come last, under “Does this need you?”. I won’t hide any without your yes."

    def undo(self, one: int) -> dict:
        row = self.feedback.undo(one)
        before = row["before"]
        if "key" in before:
            self.feedback.rule(before["key"], before["rule"])
        if old := before.get("mail"):
            self.store.db.execute("UPDATE mail SET pile=?, why=?, by=?, note=?, until=? WHERE id=?",
                                  (old["pile"], old["why"], old["by"], old["note"], old["until"], row["thing"]))
        if "card" in before:
            self._answered(before["card"], False)
        self.sort_again()
        return {"text": "Undone. It’s as it was before.", "undo": 0}

    # The cards of the day
    def _cards(self) -> dict:
        kept = json.loads(self.store.note("mail-cards") or "{}")
        return kept if kept.get("day") == self._day() else {}

    def _answered(self, card: str, yes: bool) -> None:
        if kept := self._cards():
            kept["done"] = [c for c in kept["done"] if c != card] + ([card] if yes else [])
            self.store.note("mail-cards", json.dumps(kept))

    def choose(self) -> None:
        """Once a day, and only after everything was read. Yesterday's unanswered cards are simply gone."""
        live = self._live()
        if self._cards() or not live or any(m["by"] == "code" and m["kind"] not in ("", "person") and m["pile"] != "shut" for m in live):
            return
        rules, rows = self.feedback.rules(), self.feedback.all()
        lessons, groups = Lessons(rows), {}
        for m in live:
            if m["key"] and m["ok"] == "pass" and m["by"] != "you":
                groups.setdefault(m["key"], []).append(m)
        left = {r["about"]["key"] for r in rows if r["said"] == "leave" and self.inbox.now() - r["at"] < REST}
        replied = {r["key"] for r in self.store._rows("SELECT key FROM mail WHERE pile='aside' AND did='reply' AND key<>''")}
        open_ = {}
        for key, group in groups.items():
            rule, doubted = rules.get(key), lessons.doubted(key)
            if key in left or rule and not rule["stopped"] or rule and self.inbox.now() - rule["at"] < DAY:
                continue
            person = key.endswith("|person")
            if doubted > 1 or not person and len(group) >= LEAST:
                open_[key] = (len(group), sum(m["pile"] == "unsure" for m in group), doubted + bool(rule) + (key in replied))
        picked: list[str] = []
        for by in (0, 1, 2, 0, 0):  # the most email, the least sure, the most corrected, then the most email again
            best = max((k for k in open_ if k not in picked and (by == 0 or open_[k][by])), key=lambda k: (open_[k][by], open_[k][0], k), default=None)
            if best and len(picked) < CARDS:
                picked.append(best)
        self.store.note("mail-cards", json.dumps({"day": self._day(), "groups": picked, "sample": self._sample(live, rows), "done": []}))

    def _sample(self, live: list[dict], rows: list[dict]) -> list[str]:
        """Three emails Atom set aside: one it nearly kept, one unlike the rest of its group, and one at random."""
        seen = {i for r in rows if r["said"] == "none" for i in r["about"].get("ids", [])}
        aside = [m for m in live if m["pile"] == "aside" and m["id"] not in seen]
        if len(aside) < 6:
            return []
        shapes, dice = Counter((m["key"], m["shape"]) for m in aside), random.Random(self._day())
        near = sorted((m for m in aside if m["reason"] or m["flag"]), key=lambda m: -m["at"])[:1]
        odd = sorted((m for m in aside if m not in near), key=lambda m: (shapes[m["key"], m["shape"]], -m["at"]))[:1]
        rest = [m for m in aside if m not in near + odd]
        return [m["id"] for m in near + odd + dice.sample(rest, 3 - len(near + odd))]

    def _line(self, m: dict) -> dict:
        row = {"id": m["id"], "from": address(m["from"])[0] or address(m["from"])[1], "at": m["at"], "url": self.inbox.mail.link(m["id"], m["thread"])}
        return row if m["pile"] == "shut" else row | {"subject": hide_secrets(m["subject"])}

    def cards(self) -> list[dict]:
        """What to ask now, each with what a yes would have done to the last 7 days."""
        kept = self._cards()
        if not kept:
            return []
        live, rules, lessons, out = self._live(), self.feedback.rules(), Lessons(self.feedback.all()), []
        for key in kept["groups"]:
            group = [m for m in live if m["key"] == key and m["ok"] == "pass" and m["by"] != "you"]
            if key in kept["done"] or not group:
                continue
            name, n = self._name(key, live), len(group)
            card = {"key": key, "name": name, "again": bool(rules.get(key)), "count": n}
            if group[0]["pile"] == "shut":
                out.append(card | {"shut": True, "keep": [], "text": f"{name}: {plural(n)} in 7 days. I never open these. Fold them into one line?"})
                continue
            tried = {"choice": "aside", "stopped": 0}
            keep = [m for m in group if place(m, tried, lessons)[0] != "aside"]
            text = f"{name}: {plural(n)} in 7 days. " + (f"Set {n - len(keep)} aside, and keep showing the {len(keep)} that may need you?" if keep else "Set them aside, unless one needs you?")
            out.append(card | {"shut": False, "keep": [self._line(m) for m in keep[:5]],
                               "text": ("I got one of these wrong, so I stopped. Shall I try again? " if card["again"] else "") + text})
        sample = [m for m in live if m["id"] in kept["sample"] and m["pile"] == "aside"]
        if sample and "sample" not in kept["done"]:
            out.append({"key": "sample", "sample": [self._line(m) for m in sample], "text": f"I set {'these' if len(sample) > 1 else 'this'} aside. Anything here you wanted to see?"})
        return out

    def answer(self, key: str, choice: str) -> dict:
        card = next((c for c in self.cards() if c["key"] == key), None)
        if not card or choice not in (("none",) if key == "sample" else ("aside", "leave") if card["shut"] else ("aside", "show", "leave")):
            raise ToolError("That question is no longer open.")
        before = {"card": key}
        if key == "sample":
            done = self.feedback.add("sample", "aside", "none", {"ids": [m["id"] for m in card["sample"]]}, before)
            self._answered(key, True)
            return {"text": "Good. I’ll check with you again another day.", "undo": done}
        name = card["name"]
        before |= {"key": key, "rule": self.feedback.rules().get(key)}
        done = self.feedback.add(f"group:{key}", "ask", choice, {"key": key}, before)
        if choice != "leave":
            self.feedback.rule(key, {"choice": choice, "name": name, "at": self.inbox.now(), "looked": 0, "stopped": 0})
        self._answered(key, True)
        self.sort_again()
        text = {"leave": f"Nothing changes for {name}. I won’t ask about them for a month.", "show": f"I’ll always show you {name}.",
                "aside": f"{name} now {'share' if name.endswith('s') else 'shares'} one line with a count. I still never open them." if card["shut"]
                else f"{name} will stay out of your way, {UNLESS}. Gmail itself is unchanged."}[choice]
        return {"text": text, "undo": done}

    def looked(self, key: str) -> None:
        """The owner opened what a rule had set aside. That makes no lesson, only an honest count."""
        if rule := self.feedback.rules().get(key):
            self.feedback.rule(key, {**rule, "looked": 1})

    # Nothing set aside is ever out of reach
    def quiet(self) -> list[dict]:
        """What was set aside, by group, new rules first."""
        live, rules, groups = self._live(), self.feedback.rules(), {}
        for m in live:
            rule = rules.get(m["key"]) if m["ok"] == "pass" else None
            rule = rule if rule and not rule["stopped"] and rule["choice"] == "aside" else None
            if m["pile"] == "aside" or m["pile"] == "shut" and rule:
                groups.setdefault(m["key"] if rule else "", (rule, []))[1].append(m)
        out = []
        for key, (rule, rows) in groups.items():
            trial = bool(rule) and rows[0]["pile"] != "shut" and (self.inbox.now() - rule["at"] < TRIAL or not rule["looked"])
            out.append({"key": key, "name": rule["name"] if rule else "", "trial": trial, "shut": rows[0]["pile"] == "shut",
                        "rows": [self._line(m) for m in sorted(rows, key=lambda m: -m["at"])]})
        return sorted(out, key=lambda g: (not g["trial"], not g["key"], g["name"]))

    def impostor(self, m: dict, rules: dict[str, dict]) -> bool:
        """Gmail's own check failed, or a new address uses the name of a sender the owner has judged."""
        if m["ok"] == "fail":
            return True
        name, mail = address(m["from"])
        if not name:
            return False
        for key, rule in rules.items():
            home, _, kind = key.rpartition("|")
            if rule["name"].lower() in (name.lower(), called(name, kind).lower()) and home not in (mail, sender(mail)):
                return True
        return False

    def examples(self, m: dict) -> list[tuple[str, str]]:
        """Up to three emails the owner has judged: one that needed them, one that didn't, and one more. Close ones only."""
        if not m["key"] or m["ok"] != "pass":
            return []
        close = [r for r in reversed(Lessons(self.feedback.all()).rows) if r["thing"] != m["id"] and m["reason"] == r["about"]["reason"]
                 and (r["about"]["key"] == m["key"] or m["reason"] and r["about"]["kind"] == m["kind"])]
        yes = [r for r in close if r["said"] in ("needs", "right")]
        no = [r for r in close if r not in yes]
        picked = yes[:1] + no[:1]
        picked += [r for r in close if r not in picked][:3 - len(picked)]
        lines = {h["id"]: h for h in self.inbox.mail.headers([r["thing"] for r in picked])}
        return [(hide_secrets(lines[r["thing"]]["subject"])[:150], "yes" if r in yes else f"no ({WRONG[r['said']].lower()})")
                for r in picked if r["thing"] in lines and not lines[r["thing"]]["shut"]]

    def counts(self) -> str:
        """Only what is known for certain."""
        aside = self.store._rows("SELECT COUNT(*) AS n FROM mail WHERE pile='aside' OR id IN (SELECT thing FROM feedback WHERE use='mail' AND guess='aside' AND undone=0)")[0]["n"]
        rows = self.feedback.all()
        back = len({r["thing"] for r in rows if r["guess"] == "aside" and r["said"] == "needs"})
        shown = {i for r in rows if r["said"] == "none" for i in r["about"]["ids"]} | {r["thing"] for r in rows if r["guess"] == "aside" and r["said"] == "needs"}
        return f"I set aside {plural(aside)} so far. You checked {len(shown)} and brought back {back}." if shown else ""
