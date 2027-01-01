"""The permission gate. Every action passes through here, and AI cannot change its rules.

The AI can only ask for an action by name. This module decides, in ordinary code, whether the
action goes ahead, waits for the owner, or is refused.
"""

from dataclasses import dataclass

from .privacy import hide_secrets
from .settings import LEVELS, Settings
from .store import Store
from .tools import Tool, ToolError, Unsure
from .truth import MEANS

ODD = (ToolError, OSError, ValueError, LookupError, TypeError, AttributeError)
PHRASE = "yes, i confirm"
FORBIDDEN = ("payments.", "banking.", "passwords.", "security.")
MINIMUM = {
    "files.replace": "ask", "files.delete": "confirm", "memory.habits": "ask", "memory.forget": "ask",
    "mail.send": "ask", "mail.send_new": "confirm", "calendar.invite": "ask", "calendar.move": "ask",
    "calendar.answer": "ask", "calendar.cancel": "confirm", "flows.instruct": "ask",
}  # settings may tighten these, never loosen them


@dataclass(frozen=True)
class Result:
    status: str  # done, waiting, refused, failed or unknown
    text: str
    checked: bool = False
    tell: bool = False
    approval_id: str | None = None


class Gate:
    def __init__(self, settings: Settings, store: Store, tools: dict[str, Tool]):
        self.settings, self.store, self.tools = settings, store, tools

    def level(self, rule: str) -> str:
        if rule.startswith(FORBIDDEN):
            return "never"
        chosen = self.settings["rules"].get(rule, "never")
        return max(chosen, MINIMUM.get(rule, "go"), key=LEVELS.index)

    def request(self, name: str, args, task: str | None = None, wary: bool = False) -> Result:
        """An AI, or anything else, asks for an action.

        `wary` means it has just read words from outside, such as an email. Those words might be trying to steer it,
        so a change that would normally go ahead waits for the owner instead.
        """
        tool = self.tools.get(name)
        if self.store.stopped:
            return self._refuse(name, "The stop switch is on.")
        if not tool:
            return self._refuse(name, "Atom has no such ability.")
        if not tool.accepts(args):
            return self._refuse(name, "The request was incomplete or malformed.")
        try:
            rule = tool.rule(args)
            level = self.level(rule)
            if wary and name in MEANS and not tool.safe and level in ("go", "tell"):
                level = "ask"
            if level == "never":
                return self._refuse(name, "Atom's rules never allow this.")
            if level in ("ask", "confirm"):
                approval_id = self.store.add_approval(
                    name, args, rule, level, tool.preview(args), tool.fingerprint(args), task
                )
                self.store.log(name, "waiting", self._detail(args))
                return Result("waiting", "Not done. It is waiting for the owner's approval.", approval_id=approval_id)
        except ODD as e:
            return self._refuse(name, self._reason(e))
        return self._run(tool, args, tell=level == "tell")

    def approve(self, approval_id: str, phrase: str = "") -> Result:
        """Only the owner's own click reaches this. No AI has a way to call it."""
        approval = self.store.approval(approval_id)
        if self.store.stopped:
            return Result("refused", "The stop switch is on.")
        if not approval or approval["status"] != "pending":
            return Result("refused", "That request is no longer open.")
        if approval["level"] == "confirm" and phrase.strip().rstrip(".!").lower() != PHRASE:
            return Result("waiting", "To go ahead, type “Yes, I confirm”.", approval_id=approval_id)
        tool, args = self.tools[approval["tool"]], approval["args"]
        try:
            unchanged = tool.fingerprint(args) == approval["fingerprint"] and tool.rule(args) == approval["rule"]
        except ODD:
            unchanged = False
        if not unchanged:
            self.store.close_approval(approval_id, "expired")
            return self._refuse(tool.name, "This changed after Atom asked, or couldn't be checked again, so nothing was done. Ask again.")
        if self.level(approval["rule"]) == "never" or not self.store.close_approval(approval_id, "approved"):
            return Result("refused", "That request is no longer open.")
        self.store.log(tool.name, "approved", self._detail(args))
        return self._run(tool, args, tell=True)

    def reject(self, approval_id: str) -> bool:
        approval = self.store.approval(approval_id)
        if not approval or not self.store.close_approval(approval_id, "rejected"):
            return False
        self.store.log(approval["tool"], "rejected", self._detail(approval["args"]))
        return True

    def _run(self, tool: Tool, args: dict, tell: bool) -> Result:
        log_id = self.store.log(tool.name, "started", self._detail(args))
        try:
            text = tool.run(args)
        except Unsure as e:
            self.store.finish_log(log_id, "unknown", {**self._detail(args), "why": self._reason(e)})
            return Result("unknown", self._reason(e))
        except ODD as e:
            self.store.finish_log(log_id, "failed", {**self._detail(args), "why": self._reason(e)})
            return Result("failed", self._reason(e))
        try:
            checked = tool.check(args, text)
        except ODD as e:
            self.store.finish_log(log_id, "unknown", {**self._detail(args), "why": self._reason(e)})
            return Result("unknown", "It went through, but I couldn't check it afterwards. Please look before trying again.")
        if not checked:
            self.store.finish_log(log_id, "failed", {**self._detail(args), "why": "check failed"})
            return Result("failed", "Atom tried, but the check afterwards did not match. Treat it as not done.")
        self.store.finish_log(log_id, "done", self._detail(args))
        return Result("done", text, checked=True, tell=tell)

    def _refuse(self, name: str, why: str) -> Result:
        self.store.log(str(name)[:60], "refused", {"why": why})
        return Result("refused", why)

    @staticmethod
    def _reason(error: Exception) -> str:
        if isinstance(error, ToolError):
            return str(error)
        return "The Mac wouldn't allow that." if isinstance(error, OSError) else "I got an answer I didn't understand."

    @staticmethod
    def _detail(args: dict) -> dict:
        """The log names what was touched. It does not copy whole files."""
        return {k: hide_secrets(v)[:120] for k, v in args.items() if k != "text"}
