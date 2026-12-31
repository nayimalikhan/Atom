"""A stand-in for the AI services: a real local web server that speaks both wire formats.

Each request takes the next scripted reply. A reply is text, a list of (tool, args) calls,
an HTTP status number to fail with, or "slow" to start answering and then hang.
"""

import asyncio
import json
import threading
import time

import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse, StreamingResponse
from starlette.routing import Route


class FakeAI:
    def __init__(self):
        self.replies, self.requests, self.models = [], [], ["tiny-local"]
        app = Starlette(routes=[
            Route("/v1/models", self._models),
            Route("/v1/chat/completions", self._local, methods=["POST"]),
            Route("/v1/messages", self._claude, methods=["POST"]),
        ])
        self._server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="error"))
        threading.Thread(target=self._server.run, daemon=True).start()
        while not self._server.started:
            time.sleep(0.01)
        self.base = f"http://127.0.0.1:{self._server.servers[0].sockets[0].getsockname()[1]}"

    def close(self):
        self._server.force_exit = self._server.should_exit = True

    async def _models(self, request):
        return JSONResponse({"data": [{"id": m} for m in self.models]})

    async def _next(self, request, kind):
        self.requests.append((kind, await request.json()))
        return self.replies.pop(0) if self.replies else "ok"

    async def _local(self, request):
        reply = await self._next(request, "local")
        sent = self.requests[-1][1]
        if isinstance(reply, int):
            return JSONResponse({"error": {"message": "no"}}, reply)

        async def body():
            def chunk(delta, finish=None):
                return f"data: {json.dumps({'choices': [{'index': 0, 'delta': delta, 'finish_reason': finish}]})}\n\n"
            if reply == "slow":
                yield chunk({"content": "Starting now "})
                await asyncio.sleep(30)
            elif isinstance(reply, str):
                for i in range(0, len(reply), 3):
                    yield chunk({"content": reply[i:i + 3]})
                yield chunk({}, "length" if len(reply) > 4 * sent["max_tokens"] else "stop")
            else:
                for n, (name, args) in enumerate(reply):
                    text = args if isinstance(args, str) else json.dumps(args)
                    yield chunk({"tool_calls": [{"index": n, "id": f"c{n}", "type": "function",
                                                 "function": {"name": name, "arguments": ""}}]})
                    for i in range(0, len(text), 7):
                        yield chunk({"tool_calls": [{"index": n, "function": {"arguments": text[i:i + 7]}}]})
                yield chunk({}, "tool_calls")
            yield "data: [DONE]\n\n"
        return StreamingResponse(body(), media_type="text/event-stream")

    async def _claude(self, request):
        reply = await self._next(request, "claude")
        if isinstance(reply, int):
            return JSONResponse({"type": "error", "error": {"type": "api_error", "message": "no"}}, reply)
        model = self.requests[-1][1]["model"]

        async def body():
            def event(kind, **data):
                return f"event: {kind}\ndata: {json.dumps({'type': kind, **data})}\n\n"
            yield event("message_start", message={
                "id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": [],
                "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 1}})
            blocks = [reply] if isinstance(reply, str) else reply
            for n, block in enumerate(blocks):
                if isinstance(block, str):
                    yield event("content_block_start", index=n, content_block={"type": "text", "text": ""})
                    yield event("content_block_delta", index=n, delta={"type": "text_delta", "text": block})
                    if reply == "slow":
                        await asyncio.sleep(30)
                else:
                    yield event("content_block_start", index=n, content_block={
                        "type": "tool_use", "id": f"toolu_{len(self.requests)}_{n}", "name": block[0], "input": {}})
                    yield event("content_block_delta", index=n, delta={
                        "type": "input_json_delta", "partial_json": json.dumps(block[1])})
                yield event("content_block_stop", index=n)
            stop = "end_turn" if isinstance(reply, str) else "tool_use"
            yield event("message_delta", delta={"stop_reason": stop, "stop_sequence": None},
                        usage={"output_tokens": 100})
            yield event("message_stop")
        return StreamingResponse(body(), media_type="text/event-stream")
