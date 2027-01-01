"""One small question to the AI on this Mac."""

import json
import re

from .brains import START_AGAIN


async def answer(local, system: str, text: str, shape: dict, longest: int, busy=lambda: False) -> dict:
    """One small JSON answer from the AI on this Mac, or nothing if it makes no sense."""
    session, out = await local.start(system, [{"role": "user", "content": text}], []), ""
    session.longest = longest
    session.extras = {"response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": shape}}, **session.extras, "temperature": 0}  # the same question gets the same answer
    async for piece in session.step():
        if busy():
            raise InterruptedError
        out = "" if piece == START_AGAIN else out + piece if isinstance(piece, str) else out
    found = re.search(r"\{.*\}", out, re.DOTALL)
    try:
        said = json.loads(found[0]) if found else {}
    except ValueError:
        said = {}
    return said if isinstance(said, dict) else {}
