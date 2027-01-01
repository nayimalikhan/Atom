"""Signing in to Google, and talking to it. Used for Gmail, Calendar and YouTube.

Google's own page asks the owner for permission in their browser. Atom only ever holds the resulting pass, which
stays in the Mac's Keychain and can be cancelled at any time at myaccount.google.com/permissions.
"""

import base64
import hashlib
import json
import secrets
import threading
import time
from urllib.parse import urlencode

import httpx

from ..settings import Settings
from ..tools import ToolError, Unsure

LISTS = "https://www.googleapis.com/auth/calendar.calendarlist.readonly"
SCOPES = {
    # For now Settings offers only the reading ones, so Google itself refuses anything that sends or changes.
    "mail": ["https://www.googleapis.com/auth/gmail.readonly"],
    "mail-calendar": ["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/calendar.events.readonly", LISTS],
    "mail-full": ["https://www.googleapis.com/auth/gmail.modify", "https://www.googleapis.com/auth/calendar.events", LISTS],
    "youtube": ["https://www.googleapis.com/auth/youtube.readonly", "https://www.googleapis.com/auth/yt-analytics.readonly"],
}
OPENS = {"mail": ["mail"], "mail-calendar": ["mail", "calendar"], "mail-full": ["mail", "calendar", "write"], "youtube": []}
HOSTS = {
    "signin": "https://accounts.google.com/o/oauth2/v2/auth", "token": "https://oauth2.googleapis.com/token",
    "gmail": "https://gmail.googleapis.com/gmail/v1/users/me", "calendar": "https://www.googleapis.com/calendar/v3",
    "youtube": "https://www.googleapis.com/youtube/v3", "analytics": "https://youtubeanalytics.googleapis.com/v2",
}


class Google:
    def __init__(self, settings: Settings, keys, hosts: dict | None = None):
        self.settings, self.keys, self.hosts = settings, keys, {**HOSTS, **(hosts or {})}
        self._passes: dict[str, tuple[str, float]] = {}
        self._asked: dict[str, dict] = {}
        self._turn = threading.Lock()
        self.http = httpx.Client(timeout=httpx.Timeout(30, connect=8), limits=httpx.Limits(max_connections=8))

    # Which accounts are signed in
    def accounts(self, kind: str, can: str = "") -> list[dict]:
        return [a for a in self.settings["google"]["accounts"] if a["kind"] == kind and (not can or can in a.get("can", []))]

    def account(self, account_id: str) -> dict:
        for account in self.settings["google"]["accounts"]:
            if account["id"] == account_id:
                return account
        raise ToolError("I don't know that account.")

    # Google's "Personal" kind of app works for one Google account only, so each account can bring its own file.
    def _clients(self) -> dict[str, dict]:
        return json.loads(self.keys.get("google-clients") or "{}")

    def _client(self, client_id: str) -> dict:
        try:
            return self._clients()[client_id]
        except KeyError as e:
            raise ToolError("Add the Google sign-in file in Settings first.") from e

    def files(self) -> list[dict]:
        """The sign-in files the owner added, by the name of their Google project. Never the secret."""
        return [{"id": c["id"], "name": c["name"]} for c in self._clients().values()]

    def set_client(self, text: str) -> None:
        """The small file Google Cloud gives for a Desktop app."""
        try:
            inside = json.loads(text)["installed"]
            client = {"id": inside["client_id"], "secret": inside["client_secret"], "name": str(inside.get("project_id", "Google"))[:60]}
        except (ValueError, KeyError, TypeError) as e:
            raise ToolError("That isn't the file I need. Choose the one Google gives for a Desktop app.") from e
        self.keys.set(json.dumps({**self._clients(), client["id"]: client}), "google-clients")

    # Signing in
    def begin(self, kind: str, client_id: str, back: str) -> str:
        """The address of Google's own sign-in page. `back` is where Google returns the owner to."""
        client, state, proof = self._client(client_id), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        self._asked = {k: v for k, v in self._asked.items() if time.time() - v["at"] < 900}
        self._asked[state] = {"kind": kind, "client": client_id, "proof": proof, "back": back, "at": time.time()}
        challenge = base64.urlsafe_b64encode(hashlib.sha256(proof.encode()).digest()).rstrip(b"=").decode()
        return self.hosts["signin"] + "?" + urlencode({
            "client_id": client["id"], "redirect_uri": back, "response_type": "code", "scope": " ".join(SCOPES[kind]),
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
            "access_type": "offline", "prompt": "consent select_account",
        })

    def finish(self, state: str, code: str) -> dict:
        asked = self._asked.pop(state, None)
        if not asked or time.time() - asked["at"] > 900:
            raise ToolError("That sign-in is too old or wasn't started here. Start it again from Settings.")
        client = self._client(asked["client"])
        given = self._token({
            "grant_type": "authorization_code", "code": code, "code_verifier": asked["proof"], "redirect_uri": asked["back"],
            "client_id": client["id"], "client_secret": client["secret"],
        })
        missing = set(SCOPES[asked["kind"]]) - set(given.get("scope", "").split())
        if missing or not given.get("refresh_token"):
            raise ToolError("Google didn't give every permission. Sign in again and tick all the boxes.")
        temporary = "new-" + secrets.token_hex(4)
        self._passes[temporary] = (given["access_token"], time.time() + given.get("expires_in", 3600) - 60)
        try:
            if asked["kind"] != "youtube":
                name = self.call(temporary, "GET", "gmail", "/profile")["emailAddress"]
                account = {"id": name.lower(), "kind": "mail", "name": name}
            else:
                found = self.call(temporary, "GET", "youtube", "/channels", params={"part": "snippet", "mine": "true"})
                if not found.get("items"):
                    raise ToolError("That Google account has no YouTube channel. Choose the channel itself on Google's page.")
                channel = found["items"][0]
                account = {"id": channel["id"], "kind": "youtube", "name": channel["snippet"]["title"]}
        finally:
            self._passes.pop(temporary, None)
        account |= {"client": client["id"], "can": OPENS[asked["kind"]]}
        self.keys.set(given["refresh_token"], f"google:{account['id']}")
        others = [a for a in self.settings["google"]["accounts"] if a["id"] != account["id"]]
        self.settings.update({"google": {"accounts": [*others, account]}})
        return account

    def sign_out(self, account_id: str) -> None:
        self.account(account_id)
        pass_ = self.keys.get(f"google:{account_id}")
        self.keys.drop(f"google:{account_id}")
        self._passes.pop(account_id, None)
        self.settings.update({"google": {"accounts": [a for a in self.settings["google"]["accounts"] if a["id"] != account_id]}})
        if pass_:
            try:
                self.http.post(self.hosts["token"].replace("/token", "/revoke"), data={"token": pass_})
            except httpx.HTTPError:
                pass  # it is already gone from this Mac

    # Talking
    def _token(self, form: dict) -> dict:
        try:
            response = self.http.post(self.hosts["token"], data=form)
            data = response.json()
        except (httpx.HTTPError, ValueError) as e:
            raise ToolError("I can't reach Google. The internet may be down.") from e
        if response.status_code != 200:
            raise ToolError("Google no longer accepts this sign-in." if data.get("error") == "invalid_grant"
                            else "Google refused the sign-in.")
        return data

    def _pass(self, account_id: str, fresh: bool = False) -> str:
        with self._turn:
            token, until = self._passes.get(account_id, ("", 0))
            if token and until > time.time() and not fresh:
                return token
            saved, account = self.keys.get(f"google:{account_id}"), self.account(account_id)
            if not saved:
                raise ToolError(f"Sign in to {account['name']} again in Settings.")
            client = self._client(account["client"])
            try:
                given = self._token({"grant_type": "refresh_token", "refresh_token": saved,
                                     "client_id": client["id"], "client_secret": client["secret"]})
            except ToolError as e:
                if "no longer accepts" in str(e):
                    raise ToolError(f"The sign-in for {account['name']} has expired. "
                                    "Sign in again in Settings.") from e
                raise
            self._passes[account_id] = (given["access_token"], time.time() + given.get("expires_in", 3600) - 60)
            return given["access_token"]

    def call(self, account_id: str, method: str, service: str, path: str, params=None, body=None) -> dict:
        if method != "GET" and "write" not in self.account(account_id).get("can", []):
            raise ToolError("This account is connected for reading only, so I can't change or send anything there.")
        for attempt in range(2):
            token = self._pass(account_id, fresh=attempt > 0)
            try:
                response = self.http.request(method, self.hosts[service] + path, params=params, json=body,
                                             headers={"Authorization": f"Bearer {token}"})
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                raise ToolError("I can't reach Google. The internet may be down.") from e
            except httpx.HTTPError as e:
                if method == "GET":
                    raise ToolError("Google took too long to answer.") from e
                raise Unsure("Google didn't confirm this, so I can't tell whether it happened.") from e
            if response.status_code != 401:
                break
        if response.status_code >= 500 and method != "GET":
            raise Unsure("Google didn't confirm this, so I can't tell whether it happened.")
        if response.status_code in (404, 410):
            raise ToolError("Google can't find that. It may have been deleted.")
        if response.status_code == 429 or "ateLimitExceeded" in response.text[:2000]:
            raise ToolError("Google is asking me to slow down. Try again in a minute.")
        if response.status_code >= 400:
            reason = ""
            try:
                reason = response.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                pass
            off = "has not been used" in reason or "is disabled" in reason
            raise ToolError("This Google service isn't switched on in your Google Cloud project yet." if off
                            else f"Google refused this ({response.status_code}).")
        return response.json() if response.content else {}
