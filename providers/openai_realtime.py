"""OpenAI Realtime API adapter (GPT Realtime).

WebSocket: wss://api.openai.com/v1/realtime?model=gpt-realtime
Auth: Authorization: Bearer $OPENAI_API_KEY (server side only)

Client events used: session.update, input_audio_buffer.append, conversation.item.create,
response.create, response.cancel.
Server events handled: session.created / session.updated,
response.output_audio.delta (older name: response.audio.delta),
response.output_audio_transcript.delta (older: response.audio_transcript.delta),
conversation.item.input_audio_transcription.completed,
response.function_call_arguments.done, error.

Optional: needs OpenAI credit. The board runs without it on --provider mock or text.
"""
import asyncio
import json
import os

from websockets.asyncio.client import connect

REALTIME_URL = "wss://api.openai.com/v1/realtime"

DEFAULT_INSTRUCTIONS = (
    "You are the voice of a collaborative whiteboard agent. The human draws and talks. "
    "You annotate the board with short labels, arrows and questions through the annotate tool; "
    "you never change their ink. Speak only when you have something useful to say."
)

TOOLS = [{
    "type": "function",
    "name": "annotate",
    "description": "Add a label, arrow or question anchored to a region of the board.",
    "parameters": {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": ["label", "arrow", "question"]},
            "region": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
            "text": {"type": "string"},
        },
        "required": ["kind", "region", "text"],
    },
}]


class OpenAIRealtimeProvider:
    name = "openai_realtime"

    def __init__(self, model="gpt-realtime", api_key_env="OPENAI_API_KEY", voice="alloy", instructions=DEFAULT_INSTRUCTIONS):
        self.model = model
        self.api_key_env = api_key_env
        self.voice = voice
        self.instructions = instructions
        self.ws = None
        self.session_id = None
        self.on_message = None
        self._pump = None
        self._next_id = 9000

    async def connect(self, on_message):
        key = os.environ.get(self.api_key_env, "")
        if not key:
            raise RuntimeError("no API key in %s" % self.api_key_env)
        self.on_message = on_message
        url = REALTIME_URL + "?model=" + self.model
        self.ws = await connect(url, additional_headers={"Authorization": "Bearer " + key})
        await self.ws.send(json.dumps({
            "type": "session.update",
            "session": {
                "modalities": ["audio", "text"],
                "instructions": self.instructions,
                "voice": self.voice,
                "input_audio_format": "pcm16",
                "output_audio_format": "pcm16",
                "input_audio_transcription": {"model": "gpt-4o-mini-transcribe"},
                "turn_detection": {"type": "server_vad"},
                "tools": TOOLS,
                "tool_choice": "auto",
            },
        }))
        self._pump = asyncio.create_task(self._pump_events())

    async def _pump_events(self):
        try:
            async for raw in self.ws:
                try:
                    event = json.loads(raw)
                except Exception:
                    continue
                await self._handle(event)
        except Exception as exc:
            await self._emit({"type": "say", "text": "realtime session ended: %s" % str(exc)[:120]})

    async def _handle(self, event):
        etype = event.get("type", "")
        if etype in ("session.created", "session.updated"):
            sid = event.get("session", {}).get("id", "")
            self.session_id = sid
            await self._emit({"type": "session", "provider": "openai_realtime", "id": sid})
        elif etype in ("response.output_audio.delta", "response.audio.delta"):
            await self._emit({"type": "audio", "data": event.get("delta", "")})
        elif etype in ("response.output_audio_transcript.delta", "response.audio_transcript.delta"):
            await self._emit({"type": "transcript", "role": "agent", "delta": event.get("delta", "")})
        elif etype == "conversation.item.input_audio_transcription.completed":
            await self._emit({"type": "transcript", "role": "user", "delta": event.get("transcript", "")})
        elif etype == "response.function_call_arguments.done":
            await self._handle_tool(event)
        elif etype == "error":
            await self._emit({"type": "say", "text": "realtime error: %s" % str(event.get("error", event))[:160]})

    async def _handle_tool(self, event):
        try:
            args = json.loads(event.get("arguments", "{}"))
        except Exception:
            args = {}
        if event.get("name", "") == "annotate":
            region = args.get("region", [0, 0, 0, 0])
            if not (isinstance(region, list) and len(region) == 4):
                region = [0, 0, 0, 0]
            ann = {
                "type": "annotate",
                "id": self._next_id,
                "kind": args.get("kind", "label"),
                "region": [float(v) for v in region],
                "anchor": [float(region[0]), float(region[1])],
                "text": str(args.get("text", ""))[:160],
            }
            self._next_id += 1
            await self._emit(ann)
        await self.ws.send(json.dumps({
            "type": "conversation.item.create",
            "item": {"type": "function_call_output", "call_id": event.get("call_id", ""), "output": json.dumps({"ok": True})},
        }))
        await self.ws.send(json.dumps({"type": "response.create"}))

    async def send_context(self, text: str):
        if self.ws is None:
            return
        await self.ws.send(json.dumps({
            "type": "conversation.item.create",
            "item": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]},
        }))
        await self.ws.send(json.dumps({"type": "response.create"}))

    async def _emit(self, msg):
        if self.on_message is not None:
            await self.on_message(msg)

    async def send_audio(self, pcm_b64: str):
        if self.ws is None:
            return
        await self.ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": pcm_b64}))

    async def close(self):
        if self._pump is not None:
            self._pump.cancel()
        if self.ws is not None:
            await self.ws.close()
