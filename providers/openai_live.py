"""GPT-Live (OpenAI Live API) adapter.

Spec: https://developers.openai.com/api/docs/guides/voice-websockets
- Connect:  wss://api.openai.com/v1/live/sessions  (Authorization: Bearer $OPENAI_API_KEY)
- First:    {"type": "session.start", "session": {"model": "gpt-live-1.2", "instructions": ...,
              "audio": {"format": {"type": "audio/pcm", "rate": 24000}, "output": {"voice": "marin"}},
              "delegation": {"type": "client"}}}
- Wait for  {"type": "session.started", ...}
- Audio in: {"type": "session.input_audio.append", "audio": "<base64 pcm16>"}
- Audio out:{"type": "session.output_audio.delta", "delta": "<base64 pcm16>"}
- Text:     {"type": "session.input_transcript.delta" / "session.output_transcript.delta", "delta": "..."}
- Errors:   {"type": "error", ...}

Optional adapter: only loaded when the server runs with --provider openai_live.
It needs OpenAI credit and a OPENAI_API_KEY in the environment.
"""
import asyncio
import json
import os

from websockets.asyncio.client import connect

LIVE_URL = "wss://api.openai.com/v1/live/sessions"
DEFAULT_INSTRUCTIONS = (
    "You are the voice of a collaborative whiteboard agent. The human draws and talks. "
    "You annotate the board with short labels, arrows and questions through the annotate tool; "
    "you never change their ink. Speak only when you have something useful to say."
)


class OpenAILiveProvider:
    name = "openai_live"

    def __init__(self, model="gpt-live-1.2", api_key_env="OPENAI_API_KEY", voice="marin", instructions=DEFAULT_INSTRUCTIONS):
        self.model = model
        self.api_key_env = api_key_env
        self.voice = voice
        self.instructions = instructions
        self.ws = None
        self.session_id = None
        self.on_message = None
        self._pump = None

    async def connect(self, on_message):
        key = os.environ.get(self.api_key_env, "")
        if not key:
            raise RuntimeError("no API key in %s" % self.api_key_env)
        self.on_message = on_message
        self.ws = await connect(LIVE_URL, additional_headers={"Authorization": "Bearer " + key})
        await self.ws.send(json.dumps({
            "type": "session.start",
            "event_id": "board_session_start",
            "session": {
                "model": self.model,
                "instructions": self.instructions,
                "audio": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                    "output": {"voice": self.voice},
                },
                "delegation": {"type": "client"},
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
            await self._emit({"type": "say", "text": "live session ended: %s" % str(exc)[:120]})

    async def _handle(self, event):
        etype = event.get("type", "")
        if etype == "session.started":
            self.session_id = event.get("session", {}).get("id")
            await self._emit({"type": "session", "provider": "openai_live", "id": self.session_id})
        elif etype == "session.output_audio.delta":
            await self._emit({"type": "audio", "data": event.get("delta", "")})
        elif etype == "session.input_transcript.delta":
            await self._emit({"type": "transcript", "role": "user", "delta": event.get("delta", "")})
        elif etype == "session.output_transcript.delta":
            await self._emit({"type": "transcript", "role": "agent", "delta": event.get("delta", "")})
        elif etype == "error":
            await self._emit({"type": "say", "text": "live error: %s" % str(event)[:160]})

    async def _emit(self, msg):
        if self.on_message is not None:
            await self.on_message(msg)

    async def send_audio(self, pcm_b64: str):
        if self.ws is None:
            return
        await self.ws.send(json.dumps({"type": "session.input_audio.append", "audio": pcm_b64}))

    async def close(self):
        if self._pump is not None:
            self._pump.cancel()
        if self.ws is not None:
            await self.ws.close()
