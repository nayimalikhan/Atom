"""n8n: which workflows ran, which failed and at which step. Instructions to the Admin agent need the owner's yes."""

from datetime import datetime
from urllib.parse import urlsplit

import httpx

from ..privacy import hide_secrets
from ..settings import Settings
from ..tools import BETWEEN, Tool, ToolError, Unsure


def _at(text: str | None) -> datetime | None:
    return datetime.fromisoformat(text).astimezone() if text else None


class Flows:
    name = "n8n"

    def __init__(self, settings: Settings, keys):
        self.settings, self.keys = settings, keys
        self.http = httpx.Client(timeout=httpx.Timeout(30, connect=8))

    @property
    def ready(self) -> bool:
        return bool(self.settings["n8n"]["url"] and self.keys.get("n8n-key"))

    def connect(self, url: str, key: str) -> None:
        """Try the key before keeping it."""
        parts = urlsplit(url.strip())
        if parts.scheme != "https" and parts.hostname not in ("127.0.0.1", "localhost"):
            raise ToolError("The n8n address must start with https://.")
        base = f"{parts.scheme}://{parts.netloc}"
        for path in ("/workflows", "/executions"):
            self._call(path, {"limit": 1}, base, key.strip())
        if self._can_more(base, key.strip()):
            raise ToolError("That key can do more than read your workflows and their runs, so I haven't kept it. In n8n, make one with only "
                            "these permissions: workflow:list, execution:list and execution:read.")
        self.keys.set(key.strip(), "n8n-key")
        self.settings.update({"n8n": {"url": base}})

    def _can_more(self, base: str, key: str) -> bool:
        """A key made for everything also opens the list of tags, which Atom never needs. Looking is harmless."""
        try:
            self._call("/tags", {"limit": 1}, base, key)
        except ToolError:
            return False
        return True

    def disconnect(self) -> None:
        self.keys.drop("n8n-key")
        self.settings.update({"n8n": {"url": ""}})

    def _call(self, path: str, params=None, base: str = "", key: str = "") -> dict:
        try:
            response = self.http.get(f"{base or self.settings['n8n']['url']}/api/v1{path}", params=params,
                                     headers={"X-N8N-API-KEY": key or self.keys.get("n8n-key") or ""})
            if response.status_code in (401, 403):
                raise ToolError("n8n didn't accept the key, or it may not read workflows and executions.")
            if response.status_code == 404:
                raise ToolError("n8n can't find that.")
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ToolError("I can't reach n8n right now.") from e

    def workflows(self) -> dict[str, str]:
        """The active ones, by id."""
        found, cursor = {}, None
        while True:
            page = self._call("/workflows", {"active": "true", "limit": 100, **({"cursor": cursor} if cursor else {})})
            found |= {str(w["id"]): w["name"] for w in page["data"]}
            cursor = page.get("nextCursor")
            if not cursor:
                return found

    def runs(self, status: str = "", limit: int = 100) -> list[dict]:
        page = self._call("/executions", {"limit": limit, "includeData": "false", **({"status": status} if status else {})})
        return [{"id": str(r["id"]), "workflow": str(r["workflowId"]), "status": r.get("status") or ("success" if r.get("finished") else "error"),
                 "at": _at(r.get("startedAt")), "ended": _at(r.get("stoppedAt"))} for r in page["data"]]

    def failure(self, run_id: str) -> dict:
        """The step that failed, and what it said."""
        if not run_id.strip().isalnum():
            raise ToolError("I need the run's number.")
        run = self._call(f"/executions/{run_id.strip()}", {"includeData": "true"})
        result = (run.get("data") or {}).get("resultData") or {}
        error, step = result.get("error") or {}, result.get("lastNodeExecuted")
        # A step that is told to carry on after an error leaves it in its own results.
        for name, tries in (result.get("runData") or {}).items():
            if tries and tries[-1].get("error"):
                step, error = name, error or tries[-1]["error"]
        node = error.get("node")
        return {"step": (node.get("name") if isinstance(node, dict) else node) or step or "an unknown step",
                "why": hide_secrets(error.get("message") or "n8n gave no reason"), "more": hide_secrets(error.get("description") or ""),
                "name": (run.get("workflowData") or {}).get("name", ""), "status": run.get("status", "")}

    def _see(self, args: dict) -> str:
        names, latest, failed = self.workflows(), {}, []
        for run in self.runs(limit=250):
            latest.setdefault(run["workflow"], run)
            if run["status"] in ("error", "crashed") and len(failed) < 10 and run["workflow"] in names:
                failed.append(run)
        rows = []
        for one, name in names.items():
            run = latest.get(one)
            rows.append(f"{name}: " + (f"last run {run['at']:%a %d %b %H:%M}, {run['status']}" if run and run["at"] else "no recent run"))
        bad = [f"Failed run {r['id']}: {names[r['workflow']]}, {r['at']:%a %d %b %H:%M}" for r in failed if r["at"]]
        return "\n".join(rows or ["No workflow is active."]) + (BETWEEN + "\n".join(bad) if bad else "\n\nNo recent failures.")

    def _look(self, args: dict) -> str:
        bad = self.failure(args["run"])
        return f"Workflow: {bad['name']}\nStatus: {bad['status']}\nFailed at step: {bad['step']}\nReason: {bad['why']}\n{bad['more'][:1500]}"

    # The Admin agent listens on a webhook that the owner adds in n8n.
    def _tell(self, args: dict) -> str:
        url = self.keys.get("n8n-admin-url")
        try:
            response = self.http.post(url, json={"message": args["message"], "from": "Atom"}, timeout=120)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise ToolError("I can't reach n8n, so nothing was sent.") from e
        except httpx.HTTPError as e:
            raise Unsure("n8n didn't confirm this, so I can't tell whether the Admin agent got it. Check before sending again.") from e
        if response.status_code >= 300:
            raise ToolError(f"The Admin agent didn't take the message ({response.status_code}).")
        return f"Sent to the Admin agent. It answered:\n{response.text[:4000] or '(nothing)'}"

    def set_admin(self, url: str) -> None:
        if url and urlsplit(url).netloc != urlsplit(self.settings["n8n"]["url"]).netloc:
            raise ToolError("That address isn't on your n8n.")
        self.keys.set(url, "n8n-admin-url") if url else self.keys.drop("n8n-admin-url")

    def tools(self) -> list[Tool]:
        tools = [
            Tool("see_workflows", "See the owner's active n8n workflows, their last runs and recent failures.", {},
                 rule=lambda a: "flows.read", run=self._see, check=lambda a, out: True, outside=True, noun="n8n"),
            Tool("see_failure", "Find which step of a failed n8n run broke, and why.", {"run": "The failed run's number"},
                 rule=lambda a: "flows.read", run=self._look, check=lambda a, out: True, outside=True, noun="a failed run"),
        ]
        if self.keys.get("n8n-admin-url"):
            tools.append(Tool(
                "tell_admin_agent", "Send one instruction to the Admin agent that runs the YouTube channels. The owner must approve it.",
                {"message": "The instruction, in plain words"}, rule=lambda a: "flows.instruct", run=self._tell, outside=True,
                check=lambda a, out: out.startswith("Sent"), preview=lambda a: f"Send this to the Admin agent.\n\n{a['message']}"))
        return tools
