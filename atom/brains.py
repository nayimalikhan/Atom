"""The AI switchboard's brains. Each one turns a conversation into text and requests for tools.

A brain never acts. It returns what it would like done, and the coordinator takes that to the
permission gate. To add another brain, write a class with the same `start`, and
a session with `step`, `add_results`, `retry` and `close`. A cloud session also has `say`.
"""

import asyncio
import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .keys import CLAUDE, GPT
from .settings import Settings
from .spending import Spending
from .tools import Tool


class BrainError(Exception):
    """This brain can't answer now. The message is for the owner."""


@dataclass
class Call:
    id: str
    name: str
    args: object  # None when the AI's request could not be read


@dataclass
class Turn:
    calls: list[Call] = field(default_factory=list)


START_AGAIN = "\0start again"  # what was said so far in this step was thinking, not an answer


class ThinkingFilter:
    """Removes <think>…</think> from a stream, even when a tag is split across pieces."""

    def __init__(self):
        self.buffer, self.inside, self.leaked = "", False, False

    def feed(self, piece: str, last: bool = False) -> str:
        """`leaked` turns true when a closing tag had no opening: everything before it was thinking too."""
        self.buffer += piece
        out = ""
        if not self.inside and "</think>" in self.buffer.partition("<think>")[0]:
            self.buffer, self.leaked = self.buffer.partition("</think>")[2].lstrip(), True
        while True:
            tag = "</think>" if self.inside else "<think>"
            before, found, after = self.buffer.partition(tag)
            if found:
                out += "" if self.inside else before
                self.buffer, self.inside = after, not self.inside
                continue
            keep = 0 if last else max((n for t in ("<think>", "</think>") for n in range(1, len(t)) if self.buffer.endswith(t[:n])),
                                      default=0)
            cut = len(self.buffer) - keep
            out += "" if self.inside else self.buffer[:cut]
            self.buffer = self.buffer[cut:]
            return out


# A small AI sometimes writes out its private working, or says the same thing over and over.
_WORKING = re.compile(r"^[\s#*]*(?:thinking process|thought process|analy[sz]e the (?:request|user)|(?:okay|ok|alright|hmm),? (?:so )?the (?:user|owner)|"
                      r"the user (?:wants|is asking|asked))", re.IGNORECASE)
_OVER_AND_OVER = re.compile(r"(.{4,300}?)\1{7}\Z", re.DOTALL)


def lost(text: str) -> bool:
    """Has this reply stopped being an answer? A timetable or a blank table may repeat itself, and still be one."""
    if _WORKING.search(text[:80]):
        return True
    if (same := _OVER_AND_OVER.search(text[-2_500:])) and re.search(r"[^\W\d_]", same[1]):
        return True
    said = [part.strip() for part in re.split(r"\n|(?<=[.!?])\s", text[-4_000:]) if re.search(r"[^\W\d_]", part)][-17:-1]
    return len(said) == 16 and len(set(said)) <= 3


class LocalBrain:
    """A model running on this Mac, through Ollama, LM Studio or any app with the same address style."""

    name, cloud, history_chars = "local", False, 12_000
    reads, tries = 8_000, 3  # characters of one file or email, and extra tries after a slip
    ADDRESSES = ("http://127.0.0.1:11434/v1", "http://127.0.0.1:1234/v1")
    STARTER = Path.home() / ".lmstudio" / "bin" / "lms"  # LM Studio's own command, if it is installed

    def __init__(self, settings: Settings):
        self.settings, self.used = settings, 0.0

    async def find(self) -> tuple[str, str] | None:
        """The address and model to use. The model is empty when the app is running without one that can chat."""
        chosen, empty = self.settings["local"], None
        async with httpx.AsyncClient(trust_env=False, timeout=2) as http:
            for url in [chosen["url"]] if chosen["url"] else self.ADDRESSES:
                try:
                    listed = [m["id"] for m in (await http.get(f"{url.rstrip('/')}/models")).json()["data"]]
                except (httpx.HTTPError, ValueError, KeyError, TypeError):
                    continue
                models = [m for m in listed if "embed" not in m.lower()]
                if chosen["model"] in models or models and not chosen["model"]:
                    return url.rstrip("/"), chosen["model"] or models[0]
                empty = empty or (url.rstrip("/"), "")
        return empty

    async def _wake(self) -> bool:
        """LM Studio's server is off until asked for, so the Mac stays light. Ask for it."""
        if not self.STARTER.exists():
            return False
        with suppress(OSError, TimeoutError):
            quiet = asyncio.subprocess.DEVNULL
            starting = await asyncio.create_subprocess_exec(
                self.STARTER, "server", "start", stdin=quiet, stdout=quiet, stderr=quiet)
            async with asyncio.timeout(20):
                return await starting.wait() == 0
        return False

    async def start(self, system: str, history: list[dict], tools: list[Tool]) -> "LocalSession":
        found = await self.find() or (await self._wake() and await self.find())
        if not found:
            raise BrainError(
                "I can't reach a local AI on this Mac. Open Ollama, or start the server in LM Studio. "
                "It also needs a chat model downloaded."
            )
        if not found[1]:
            raise BrainError(
                "Your local AI app is running, but it doesn't have the chat model I need. Download one there first."
            )
        self.used = time.time()
        return LocalSession(*found, [{"role": "system", "content": system}, *history], tools)


class LocalSession:
    longest, slowest = 2_500, 120  # tokens and seconds for one reply, so nothing can run on

    def __init__(self, url: str, model: str, messages: list[dict], tools: list[Tool]):
        self.url, self.model, self.messages = url, model, messages
        self.extras = {
            "reasoning_effort": "none",
            "tools": [
                {"type": "function",
                 "function": {"name": t.name, "description": t.description, "parameters": t.schema}}
                for t in tools
            ],
        }
        if not tools:
            del self.extras["tools"]

    async def step(self) -> AsyncIterator[str | Turn]:
        """A reply that loses its way is taken back and tried once more."""
        for _ in range(2):
            async for item in self._reply():
                yield item
                if isinstance(item, Turn):
                    return
            yield START_AGAIN
        raise BrainError("The AI on this Mac lost its thread. Please ask me again.")

    async def _reply(self) -> AsyncIterator[str | Turn]:
        """Ends without a Turn if the AI loses its way."""
        filter, text, partial, checked, began = ThinkingFilter(), "", {}, 0, time.monotonic()
        self.cut = False
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(300, connect=3)) as http:
                async for delta in self._deltas(http):
                    piece = filter.feed(delta.get("content") or "")
                    if filter.leaked:
                        filter.leaked, text = False, ""
                        yield START_AGAIN
                    if piece:
                        text += piece
                        if len(text) < 80 or len(text) > checked + 80:
                            checked = len(text)
                            if lost(text):
                                return
                        yield piece
                    if time.monotonic() - began > self.slowest:
                        return
                    for part in delta.get("tool_calls") or []:
                        call = partial.setdefault(part.get("index", 0), {"id": "", "name": "", "args": ""})
                        function = part.get("function") or {}
                        call["id"] = call["id"] or part.get("id") or uuid.uuid4().hex[:9]
                        call["name"] += function.get("name") or ""
                        call["args"] += function.get("arguments") or ""
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as e:
            raise BrainError("The local AI stopped answering.") from e
        if piece := filter.feed("", last=True):
            text += piece
            yield piece
        if self.cut and not partial:
            if self.longest < LocalSession.longest or lost(text):
                return
            raise BrainError("The answer was too long for the AI on this Mac, so it stopped there.")
        calls = []
        for raw in partial.values():
            try:
                calls.append(Call(raw["id"], raw["name"], json.loads(raw["args"] or "{}")))
            except ValueError:
                calls.append(Call(raw["id"], raw["name"], None))
        message = {"role": "assistant", "content": text}
        if calls:
            message["tool_calls"] = [
                {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.args or {})}}
                for c in calls
            ]
        self.messages.append(message)
        yield Turn(calls)

    async def _deltas(self, http: httpx.AsyncClient) -> AsyncIterator[dict]:
        """Some local models can't switch thinking off or use tools. Drop what this one won't accept."""
        while True:
            body = {"model": self.model, "messages": self.messages, "stream": True, "max_tokens": self.longest, **self.extras}
            async with http.stream("POST", f"{self.url}/chat/completions", json=body) as response:
                if response.status_code == 400 and self.extras:
                    self.extras.pop(next(iter(self.extras)))
                    continue
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line.startswith("data:") and line[5:].strip() != "[DONE]":
                        event = json.loads(line[5:])
                        if event.get("error"):
                            raise ValueError("error in stream")
                        if event.get("choices"):
                            self.cut = self.cut or event["choices"][0].get("finish_reason") == "length"
                            yield event["choices"][0].get("delta") or {}
                return

    async def close(self) -> None:
        pass

    def retry(self, note: str) -> None:
        """Forget the last reply and ask again, with a note beside the owner's message."""
        self.messages.pop()
        if self.messages[-1]["role"] != "user":
            self.messages.append({"role": "user", "content": note})
        elif note not in self.messages[-1]["content"]:
            self.messages[-1] = {"role": "user", "content": f"{self.messages[-1]['content']}\n\n{note}"}

    def add_results(self, results: list[tuple[Call, str, bool]]) -> None:
        self.messages += [{"role": "tool", "tool_call_id": c.id, "content": text} for c, text, _ in results]


class CloudBrain:
    """A paid AI outside this Mac. Every request first sets its cost aside against the one monthly limit."""

    cloud, history_chars = True, 16_000
    reads, tries = 40_000, 1  # every extra try costs money
    brief = 4_000  # the most one AI may use, thinking included, to check the other's work

    def __init__(self, settings: Settings, spending: Spending, keys, url: str | None = None):
        self.settings, self.spending, self.keys, self.url = settings, spending, keys, url

    @property
    def ready(self) -> bool:
        return bool(self.keys.get(self.key))


class ClaudeBrain(CloudBrain):
    """Claude works outwards: agentic work, coding and building, and anything that isn't clearly for GPT."""

    name, label, maker, key = "claude", "Claude", "Anthropic", CLAUDE

    async def start(self, system: str, history: list[dict], tools: list[Tool], brief: bool = False) -> "ClaudeSession":
        key = self.keys.get(self.key)
        if not key:
            raise BrainError("Claude isn't set up yet. Add its key in Settings.")
        import anthropic  # slow to load, so only when Claude is needed

        client = anthropic.AsyncAnthropic(
            api_key=key, base_url=self.url or "https://api.anthropic.com",
            timeout=anthropic.Timeout(300, connect=5),
        )
        session = ClaudeSession(client, self.settings["claude"], self.spending, system, history, tools)
        if brief:
            session.request["max_tokens"] = self.brief
            del session.request["cache_control"]  # used once, so keeping it would only cost more
        return session


class ClaudeSession:
    def __init__(self, client, options: dict, spending: Spending, system: str, history: list, tools: list[Tool]):
        self.client, self.spending, self.messages = client, spending, list(history)
        self.model = options["model"]
        self.request = {
            "model": options["model"],
            "max_tokens": options["max_tokens"],
            "output_config": {"effort": options["effort"]},
            "system": system,
            "tools": [{"name": t.name, "description": t.description, "input_schema": t.schema} for t in tools],
            "cache_control": {"type": "ephemeral"},
            # If Claude's safety checks decline a request, Anthropic retries it on a suitable model.
            "fallbacks": "default",
            "betas": ["server-side-fallback-2026-07-01"],
        }

    async def step(self) -> AsyncIterator[str | Turn]:
        import anthropic

        size = len(json.dumps([self.request, self.messages], default=lambda b: b.to_dict()).encode())
        reservation = self.spending.reserve(self.request["model"], size // 2, self.request["max_tokens"])
        began = False
        try:
            async with self.client.beta.messages.stream(**self.request, messages=self.messages) as stream:
                began = True
                async for text in stream.text_stream:
                    yield text
                reply = await stream.get_final_message()
        except anthropic.AuthenticationError as e:
            raise BrainError("Claude didn't accept the key. Check it in Settings.") from e
        except anthropic.RateLimitError as e:
            raise BrainError("Claude is busy or your account's rate limit is reached.") from e
        except anthropic.APIStatusError as e:
            low = "credit" in str(e).lower() or e.status_code == 402
            raise BrainError(
                "Your Claude API credit has run out." if low else f"Claude returned an error ({e.status_code})."
            ) from e
        except anthropic.APIConnectionError as e:
            raise BrainError("I can't reach Claude. The internet may be down.") from e
        except (anthropic.AnthropicError, ValueError) as e:
            raise BrainError("Claude's answer arrived damaged.") from e
        finally:
            if not began:
                self.spending.settle(reservation, [])
        self.spending.settle(reservation, self._used(reply))
        self.messages.append({"role": "assistant", "content": reply.content})
        if reply.stop_reason == "refusal":
            raise BrainError("Claude declined this request.")
        if reply.stop_reason not in ("end_turn", "tool_use"):
            raise BrainError("Claude's answer was cut short.")
        calls = [Call(b.id, b.name, b.input) for b in reply.content if b.type == "tool_use"]
        yield Turn(calls if reply.stop_reason == "tool_use" else [])

    @staticmethod
    def _used(reply) -> list[tuple[str, dict]]:
        parts = [u for u in reply.usage.iterations or [] if u.type in ("message", "fallback_message")]
        return [
            (getattr(u, "model", None) or reply.model, {
                "input": u.input_tokens, "output": u.output_tokens,
                "cache_read": u.cache_read_input_tokens or 0, "cache_write": u.cache_creation_input_tokens or 0,
            })
            for u in parts or [reply.usage]
        ]

    async def close(self) -> None:
        await self.client.close()

    def retry(self, note: str) -> None:
        self.messages.pop()
        said = self.messages[-1]["content"]
        parts = [{"type": "text", "text": said}] if isinstance(said, str) else said
        fresh = {"type": "text", "text": note}
        self.messages[-1] = {"role": "user", "content": parts if fresh in parts else [*parts, fresh]}

    def add_results(self, results: list[tuple[Call, str, bool]]) -> None:
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": c.id, "content": text, "is_error": failed}
            for c, text, failed in results
        ]})

    def say(self, note: str) -> None:
        self.messages.append({"role": "user", "content": note})


class GPTBrain(CloudBrain):
    """GPT works inwards: the owner's personal life, creative direction and deep research."""

    name, label, maker, key = "gpt", "GPT", "OpenAI", GPT
    streams = True  # turns false if OpenAI won't send words one by one to an account it hasn't verified

    @property
    def address(self) -> str:
        return (self.url or "https://api.openai.com") + "/v1"

    async def refuses(self, key: str) -> bool:
        """Does OpenAI turn this key down? Asking is free. Without an answer, the key gets the benefit of the doubt."""
        try:
            async with httpx.AsyncClient(timeout=8) as http:
                asked = await http.get(f"{self.address}/models/{self.settings['gpt']['model']}", headers={"Authorization": f"Bearer {key}"})
        except httpx.HTTPError:
            return False
        return asked.status_code == 401

    async def start(self, system: str, history: list[dict], tools: list[Tool], brief: bool = False, research: bool = False) -> "GPTSession":
        if not self.ready:
            raise BrainError("GPT isn't set up yet. Add its key in Settings.")
        session = GPTSession(self, system, history, tools, research)
        if brief:
            session.request["max_output_tokens"] = self.brief
            session.request["prompt_cache_options"] = {"mode": "explicit"}  # used once, so keeping it would only cost more
        return session


class GPTSession:
    SEARCH_ROOM = 128_000  # the most web text OpenAI lets one search session hold, in tokens

    def __init__(self, brain: GPTBrain, system: str, history: list, tools: list[Tool], research: bool = False):
        options = brain.settings["gpt"]
        self.brain, self.spending, self.messages = brain, brain.spending, list(history)
        self.model, self.searches, self.begins = options["model"], options["searches"] if research else 0, len(history)
        self.request = {
            "model": self.model,
            "max_output_tokens": options["research_tokens"] if research else options["max_tokens"],
            "reasoning": {"effort": options["research_effort"] if research else options["effort"]},
            "instructions": system,
            "tools": [{"type": "function", "name": t.name, "description": t.description, "parameters": t.schema, "strict": True} for t in tools],
            "store": False,  # OpenAI keeps no copy to reuse, so the thinking comes back locked and is sent along again
            "include": ["reasoning.encrypted_content"],
        }
        if research:
            self.request["tools"].append({"type": "web_search"})
            self.request["max_tool_calls"] = self.searches

    async def step(self) -> AsyncIterator[str | Turn]:
        size = len(json.dumps([self.request, self.messages]).encode())
        room = {"searches": self.searches} if self.searches else {}
        reservation = self.spending.reserve(self.model, size // 2 + (self.SEARCH_ROOM if self.searches else 0), self.request["max_output_tokens"], **room)
        reply, began = None, False
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=5)) as http:
                async for event in self._events(http):
                    began = True
                    if isinstance(event, str):
                        yield event
                    else:
                        reply = event
        except (asyncio.CancelledError, GeneratorExit):
            began = True  # stopped on the way, so it may have cost something
            raise
        except httpx.ConnectError as e:
            raise BrainError("I can't reach GPT. The internet may be down.") from e
        except httpx.HTTPError as e:
            began = True  # it was sent, so it may have cost something
            raise BrainError("I lost the connection to GPT.") from e
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise BrainError("GPT's answer arrived damaged.") from e
        finally:
            if not began:
                self.spending.settle(reservation, [])
        if not reply:
            raise BrainError("GPT's answer was cut short.")
        output = reply.get("output") or []
        if reply.get("usage"):
            self.spending.settle(reservation, [(self.model, self._used(reply["usage"], output))])
        parts = [part for item in output if item["type"] == "message" for part in item["content"]]
        if any(part["type"] == "refusal" for part in parts):
            raise BrainError("GPT declined this request.")
        if reply["status"] != "completed":
            why = (reply.get("incomplete_details") or {}).get("reason")
            raise BrainError("GPT declined this request." if why == "content_filter" else "GPT's answer was cut short.")
        self.begins = len(self.messages)
        self.messages += output
        if sources := self._sources(parts):
            yield sources
        calls = []
        for item in output:
            if item["type"] == "function_call":
                try:
                    calls.append(Call(item["call_id"], item["name"], json.loads(item["arguments"] or "{}")))
                except ValueError:
                    calls.append(Call(item["call_id"], item["name"], None))
        yield Turn(calls)

    async def _events(self, http: httpx.AsyncClient) -> AsyncIterator[str | dict]:
        """The words as they come, then the whole reply."""
        while True:
            streams, said = self.brain.streams, False
            body = {**self.request, "input": self.messages, "stream": streams}
            async with http.stream("POST", f"{self.brain.address}/responses", json=body,
                                   headers={"Authorization": f"Bearer {self.brain.keys.get(self.brain.key)}"}) as response:
                if response.status_code != 200:
                    error = self._trouble(await response.aread())
                    if streams and response.status_code in (400, 403) and "verif" in error and "stream" in error:
                        self.brain.streams = False
                        continue
                    raise BrainError(self._why(response.status_code, error))
                if not streams:
                    reply = json.loads(await response.aread())
                    if text := "\n\n".join(p["text"] for i in reply["output"] if i["type"] == "message" for p in i["content"] if p["type"] == "output_text"):
                        yield text
                    yield reply
                    return
                async for line in response.aiter_lines():
                    if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                        continue
                    event = json.loads(line[5:])
                    kind = event["type"]
                    if kind == "response.output_text.delta":
                        yield event["delta"]
                        said = True
                    elif kind == "response.output_item.added" and said and event["item"]["type"] == "message":
                        yield "\n\n"
                    elif kind in ("response.completed", "response.incomplete"):
                        yield event["response"]
                        return
                    elif kind in ("error", "response.failed"):
                        raise BrainError("GPT had a problem and stopped.")
                return

    @staticmethod
    def _trouble(body: bytes) -> str:
        try:
            error = json.loads(body)["error"]
            return f"{error.get('code')} {error.get('message')}".lower()
        except (ValueError, KeyError, TypeError, AttributeError):
            return ""

    @staticmethod
    def _why(status: int, error: str) -> str:
        if status == 401:
            return "GPT didn't accept the key. Check it in Settings."
        if "insufficient_quota" in error or "billing" in error or status == 402:
            return "Your OpenAI API credit has run out, or its own spending limit is reached."
        if status == 429:
            return "GPT is busy or your account's rate limit is reached."
        if "verif" in error:
            return "OpenAI wants your account verified before I can use this GPT model."
        if status in (403, 404):
            return "Your OpenAI key isn't allowed to use this GPT model."
        return f"GPT returned an error ({status})."

    @staticmethod
    def _used(usage: dict, output: list) -> dict:
        """OpenAI counts remembered text inside the input. Atom counts the two apart."""
        detail = usage.get("input_tokens_details") or {}
        read, write = detail.get("cached_tokens") or 0, detail.get("cache_write_tokens") or 0
        return {"input": usage["input_tokens"] - read - write, "output": usage["output_tokens"], "cache_read": read, "cache_write": write,
                "searches": sum(item["type"] == "web_search_call" for item in output)}

    @staticmethod
    def _sources(parts: list[dict]) -> str:
        """Every page an answer leans on, as a link, unless the answer already links to it."""
        said, found = " ".join(p.get("text", "") for p in parts), {}
        for note in (n for p in parts for n in p.get("annotations") or []):
            address = str(note.get("url", "")).replace("(", "%28").replace(")", "%29")
            if note.get("type") == "url_citation" and re.fullmatch(r"https://\S+", address) and note["url"] not in said:
                found.setdefault(address, re.sub(r"[\[\]\s]+", " ", note.get("title") or "").strip() or address)
        return "\n\n**Sources:** " + ", ".join(f"[{title}]({address})" for address, title in list(found.items())[:12]) if found else ""

    async def close(self) -> None:
        pass

    def retry(self, note: str) -> None:
        del self.messages[self.begins:]
        last = self.messages[-1]
        if last.get("role") != "user":
            self.say(note)
        elif note not in last["content"]:
            self.messages[-1] = {"role": "user", "content": f"{last['content']}\n\n{note}"}

    def say(self, note: str) -> None:
        self.messages.append({"role": "user", "content": note})

    def add_results(self, results: list[tuple[Call, str, bool]]) -> None:
        self.messages += [{"type": "function_call_output", "call_id": c.id, "output": text} for c, text, _ in results]
