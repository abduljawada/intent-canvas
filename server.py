#!/usr/bin/env python3
"""Hermes Board server: serves the board UI, hosts /ws, relays events, logs sessions."""
import argparse
import asyncio
import json
import mimetypes
import time
import uuid
from pathlib import Path

from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

from bridge import Bridge
from providers.mock import MockProvider
from providers.text import TextProvider

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
SESSIONS = ROOT / "sessions"


def make_provider(args):
    if args.provider == "mock":
        return MockProvider()
    if args.provider == "text":
        return TextProvider(
            base_url=args.base_url or "https://api.openai.com/v1",
            model=args.model or "gpt-4o-mini",
            api_key_env=args.api_key_env or "OPENAI_API_KEY",
        )
    if args.provider == "openai_live":
        from providers.openai_live import OpenAILiveProvider
        return OpenAILiveProvider(model=args.model or "gpt-live-1.2", api_key_env=args.api_key_env or "OPENAI_API_KEY")
    if args.provider == "openai_realtime":
        from providers.openai_realtime import OpenAIRealtimeProvider
        return OpenAIRealtimeProvider(model=args.model or "gpt-realtime", api_key_env=args.api_key_env or "OPENAI_API_KEY")
    raise SystemExit("unknown provider: " + args.provider)


def http_response(status, reason, body=b"", content_type="text/plain; charset=utf-8"):
    headers = Headers()
    headers["Content-Type"] = content_type
    headers["Content-Length"] = str(len(body))
    headers["Cache-Control"] = "no-store"
    return Response(status, reason, headers, body)


async def process_request(connection, request):
    path = request.path.split("?")[0]
    if path == "/ws":
        return None
    target = (STATIC / "index.html") if path in ("/", "/index.html") else (STATIC / path.lstrip("/"))
    try:
        resolved = target.resolve()
        if not str(resolved).startswith(str(STATIC.resolve())):
            return http_response(403, "Forbidden", b"Forbidden\n")
    except Exception:
        return http_response(400, "Bad Request", b"Bad request\n")
    if not resolved.is_file():
        return http_response(404, "Not Found", b"Not found\n")
    ctype, _ = mimetypes.guess_type(str(resolved))
    return http_response(200, "OK", resolved.read_bytes(), ctype or "application/octet-stream")


def make_handler(provider):
    async def handle_client(websocket):
        session_id = uuid.uuid4().hex[:12]
        SESSIONS.mkdir(parents=True, exist_ok=True)
        log_path = SESSIONS / (session_id + ".jsonl")
        bridge = Bridge(provider)
        live = None

        def log(direction, msg):
            with open(log_path, "a") as f:
                f.write(json.dumps({"t": round(time.time(), 3), "dir": direction, "msg": msg}) + "\n")

        async def send(msg):
            log("out", msg)
            await websocket.send(json.dumps(msg))

        if provider.name in ("openai_live", "openai_realtime"):
            try:
                live = provider
                await live.connect(send)
            except Exception as exc:
                await send({"type": "say", "text": "live provider unavailable: %s" % str(exc)[:160]})
                live = None

        hello = {"type": "session", "id": session_id, "provider": provider.name}
        log("out", hello)
        await websocket.send(json.dumps(hello))
        print("session %s started (provider %s)" % (session_id, provider.name), flush=True)
        try:
            async for raw in websocket:
                try:
                    event = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(event, dict):
                    continue
                log("in", event)
                if live is not None and event.get("type") == "audio":
                    await live.send_audio(str(event.get("data", "")))
                    continue
                replies = await bridge.handle(event)
                for msg in replies:
                    await send(msg)
                if live is not None and event.get("type") in ("speech", "card_request"):
                    await live.send_context(bridge.board_summary(event))
        except Exception as exc:
            print("session %s ended: %s" % (session_id, exc), flush=True)
        finally:
            if live is not None:
                await live.close()
            print("session %s closed, log %s" % (session_id, log_path), flush=True)

    return handle_client


def main():
    parser = argparse.ArgumentParser(description="Hermes Board server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8780)
    parser.add_argument("--provider", default="mock", choices=["mock", "text", "openai_realtime", "openai_live"])
    parser.add_argument("--model", default="")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--api-key-env", default="")
    args = parser.parse_args()
    provider = make_provider(args)

    async def run():
        async with serve(make_handler(provider), args.host, args.port, process_request=process_request):
            print("Hermes Board on http://%s:%d (provider: %s)" % (args.host, args.port, provider.name), flush=True)
            await asyncio.Future()

    asyncio.run(run())


if __name__ == "__main__":
    main()
