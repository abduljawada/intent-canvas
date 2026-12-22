"""GPT-Live (OpenAI Live API) adapter: the board's single voice provider.

Spec: https://developers.openai.com/api/docs/guides/voice-websockets
- Connect:  wss://api.openai.com/v1/live/sessions  (Authorization: Bearer $OPENAI_API_KEY)
- First:    {"type": "session.start", "session": {"model": "gpt-live-1.2", "instructions": ...,
              "audio": {"format": {"type": "audio/pcm", "rate": 24000}, "output": {"voice": "marin"}},
              "delegation": {"type": "responses", "responses": {"model": "gpt-6-luna", ...,
              "tools": [annotate], "tool_choice": "auto"}}}}
- Wait for  {"type": "session.started", "session": {"id": "live_..."}}
- Audio in: {"type": "session.input_audio.append", "audio": "<base64 pcm16>"}
- Audio out:{"type": "session.output_audio.delta", "delta": "<base64 pcm16>"}
- Text:     {"type": "session.input_transcript.delta" / "session.output_transcript.delta", "delta": "..."}
- Context:  {"type": "session.instructions.append", "delegation_id": null, "content": "..."}
              (developer instructions survive compaction and are included in future
              backend delegations; 500-token content limit)
- Errors:   {"type": "error", "error": {...}}
- Close:    session.closed (the server also expires a session if audio stops; we stream
              silence while the user is quiet).

Responses-delegation function calls arrive nested inside {"type": "response.event", "event": ...}.
Completed calls are read from the nested response.output_item.done (item.type == "function_call");
each result goes back through response.item.create, followed by one response.create per batch.
"""
import asyncio
import base64
import json
import os
import time

from websockets.asyncio.client import connect

LIVE_URL = "wss://api.openai.com/v1/live/sessions"
DEFAULT_MODEL = "gpt-live-1.2"
DEFAULT_DELEGATION_MODEL = "gpt-6-luna"
SILENCE_SAMPLES = 4096
DEFAULT_SILENCE_INTERVAL = SILENCE_SAMPLES / 24000.0  # ~170 ms
MAX_TOOL_TEXT = 160
# session.instructions.append is limited to 500 tokens; stay comfortably below that.
MAX_CONTEXT_CHARS = 1200
CONTEXT_MARKER = "Board context:\n"
DEFAULT_CONTEXT_DEBOUNCE = 0.8
DEFAULT_CONTEXT_MIN_INTERVAL = 2.0

DEFAULT_INSTRUCTIONS = (
    "You are the voice of a collaborative whiteboard agent. The human draws and talks. "
    "When the human describes a region of the board, delegate the marking to the annotate "
    "tool with a short label, arrow or question; never change their ink. "
    "Speak only when you have something useful to say."
)

DELEGATION_INSTRUCTIONS = (
    "You are the reasoning backend of a collaborative whiteboard agent. When the human "
    "describes or points at a region, call the annotate tool with a kind (label, arrow or "
    "question), the region [x0, y0, x1, y1] and short text. Never edit human ink."
)

ANNOTATE_TOOL = {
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
}


class OpenAILiveProvider:
    name = "openai_live"

    def __init__(
        self,
        model=DEFAULT_MODEL,
        api_key_env="OPENAI_API_KEY",
        voice="marin",
        instructions=DEFAULT_INSTRUCTIONS,
        delegation_model=DEFAULT_DELEGATION_MODEL,
        bridge=None,
        silence_interval=DEFAULT_SILENCE_INTERVAL,
        tool_batch_delay=0.05,
        context_debounce=DEFAULT_CONTEXT_DEBOUNCE,
        context_min_interval=DEFAULT_CONTEXT_MIN_INTERVAL,
    ):
        self.model = model
        self.api_key_env = api_key_env
        self.voice = voice
        self.instructions = instructions
        self.delegation_model = delegation_model
        self.bridge = bridge
        self.silence_interval = silence_interval
        self.tool_batch_delay = tool_batch_delay
        self.context_debounce = context_debounce
        self.context_min_interval = context_min_interval
        self.ws = None
        self.session_id = None
        self.on_message = None
        self._pump = None
        self._keepalive = None
        self._started = False
        self._closed = False
        self._closing = False
        self._last_audio_sent = 0.0
        self._pending_context = []
        self._pending_tool_calls = {}
        self._tool_flush = None
        self._context_task = None
        self._context_event = None
        self._last_context_at = None
        self._context_counter = 0
        self._fallback_id = 1
        self._silence_b64 = base64.b64encode(b"\x00" * (SILENCE_SAMPLES * 2)).decode("ascii")

    def attach_bridge(self, bridge):
        self.bridge = bridge

    def session_start_payload(self):
        return {
            "type": "session.start",
            "event_id": "board_session_start",
            "session": {
                "model": self.model,
                "instructions": self.instructions,
                "audio": {
                    "format": {"type": "audio/pcm", "rate": 24000},
                    "output": {"voice": self.voice},
                },
                "delegation": {
                    "type": "responses",
                    "responses": {
                        "model": self.delegation_model,
                        "instructions": DELEGATION_INSTRUCTIONS,
                        "tools": [ANNOTATE_TOOL],
                        "tool_choice": "auto",
                    },
                },
            },
        }

    async def connect(self, on_message, bridge=None):
        if bridge is not None:
            self.bridge = bridge
        key = os.environ.get(self.api_key_env, "")
        if not key:
            raise RuntimeError("no API key in %s" % self.api_key_env)
        self.on_message = on_message
        self._closed = False
        self._closing = False
        self.ws = await connect(LIVE_URL, additional_headers={"Authorization": "Bearer " + key})
        await self.ws.send(json.dumps(self.session_start_payload()))
        self._pump = asyncio.create_task(self._pump_events())

    async def _pump_events(self):
        try:
            async for raw in self.ws:
                try:
                    event = json.loads(raw)
                except Exception:
                    continue
                await self._handle(event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if not self._closing:
                await self._emit({"type": "say", "text": "live session ended: %s" % str(exc)[:120]})

    async def _handle(self, event):
        if not isinstance(event, dict):
            return
        etype = event.get("type", "")
        if etype == "session.started":
            self._started = True
            self._closed = False
            self.session_id = (event.get("session") or {}).get("id")
            await self._emit({"type": "session", "provider": self.name, "id": self.session_id})
            self._start_keepalive()
            await self._flush_context()
        elif etype == "session.output_audio.delta":
            await self._emit({"type": "audio", "data": event.get("delta", "")})
        elif etype == "session.input_transcript.delta":
            await self._emit({"type": "transcript", "role": "user", "delta": event.get("delta", "")})
        elif etype == "session.output_transcript.delta":
            await self._emit({"type": "transcript", "role": "agent", "delta": event.get("delta", "")})
        elif etype == "response.event":
            await self._handle_response_event(event.get("event") or {})
        elif etype == "error":
            err = event.get("error", event)
            await self._emit({"type": "say", "text": "live error: %s" % str(err)[:160]})
        elif etype == "session.closed":
            self._closed = True
            self._started = False
            self._stop_keepalive()
            if not self._closing:
                reason = event.get("reason") or "closed"
                await self._emit({"type": "say", "text": "live session %s" % str(reason)[:120]})

    async def _handle_response_event(self, inner):
        if not isinstance(inner, dict):
            return
        itype = inner.get("type", "")
        if itype == "response.output_item.done":
            item = inner.get("item") or {}
            if item.get("type") == "function_call":
                await self._handle_function_call(item)
        elif itype == "response.completed":
            await self._flush_tool_results()

    async def _handle_function_call(self, item):
        name = item.get("name", "")
        call_id = item.get("call_id", "")
        if name != "annotate":
            self._queue_tool_output(call_id, {"ok": False, "error": "unknown tool: %s" % name})
            return
        try:
            args = json.loads(item.get("arguments") or "{}")
        except Exception:
            args = None
        if not isinstance(args, dict):
            self._queue_tool_output(call_id, {"ok": False, "error": "arguments must be a JSON object"})
            return
        ann, error = self._build_annotation(args)
        if error:
            self._queue_tool_output(call_id, {"ok": False, "error": error})
            return
        ann = self._register_annotation(ann)
        await self._emit(ann)
        self._queue_tool_output(call_id, {"ok": True, "id": ann["id"]})

    @staticmethod
    def _build_annotation(args):
        kind = args.get("kind")
        if kind not in ("label", "arrow", "question"):
            return None, "kind must be label, arrow or question"
        region = args.get("region")
        if not isinstance(region, list) or len(region) != 4:
            return None, "region must be 4 numbers"
        try:
            region = [float(v) for v in region]
        except (TypeError, ValueError):
            return None, "region must be 4 numbers"
        if any(v != v or v in (float("inf"), float("-inf")) for v in region):
            return None, "region must be 4 finite numbers"
        text = args.get("text")
        if not isinstance(text, str):
            return None, "text must be a string"
        text = text.strip()[:MAX_TOOL_TEXT]
        if not text:
            return None, "text must not be empty"
        return {
            "type": "annotate",
            "kind": kind,
            "region": region,
            "anchor": [region[0], region[1]],
            "text": text,
        }, None

    def _register_annotation(self, ann):
        if self.bridge is not None:
            return self.bridge.register_annotation(ann)
        ann = dict(ann)
        ann["id"] = self._fallback_id
        self._fallback_id += 1
        return ann

    def _queue_tool_output(self, call_id, payload):
        self._pending_tool_calls[call_id] = json.dumps(payload)
        if self._tool_flush is None or self._tool_flush.done():
            self._tool_flush = asyncio.create_task(self._delayed_tool_flush())

    async def _delayed_tool_flush(self):
        try:
            await asyncio.sleep(self.tool_batch_delay)
        except asyncio.CancelledError:
            return
        await self._flush_tool_results()

    async def _flush_tool_results(self):
        if self._tool_flush is not None and self._tool_flush is not asyncio.current_task():
            if not self._tool_flush.done():
                self._tool_flush.cancel()
        self._tool_flush = None
        pending = self._pending_tool_calls
        self._pending_tool_calls = {}
        if not pending or self.ws is None:
            return
        try:
            for call_id, output in pending.items():
                await self.ws.send(json.dumps({
                    "type": "response.item.create",
                    "item": {"type": "function_call_output", "call_id": call_id, "output": output},
                }))
            await self.ws.send(json.dumps({"type": "response.create"}))
        except Exception:
            return

    def _start_keepalive(self):
        if self._keepalive is not None or self.silence_interval <= 0:
            return
        self._keepalive = asyncio.create_task(self._keepalive_loop())

    def _stop_keepalive(self):
        if self._keepalive is not None:
            self._keepalive.cancel()
            self._keepalive = None

    async def _keepalive_loop(self):
        try:
            while not self._closed and self.ws is not None:
                await asyncio.sleep(self.silence_interval)
                if self._closed or self.ws is None:
                    break
                if time.monotonic() - self._last_audio_sent >= self.silence_interval * 0.9:
                    try:
                        await self.ws.send(json.dumps({
                            "type": "session.input_audio.append",
                            "audio": self._silence_b64,
                        }))
                    except Exception:
                        break
                    self._last_audio_sent = time.monotonic()
        except asyncio.CancelledError:
            raise

    async def handle(self, event, bridge):
        if bridge is not None:
            self.bridge = bridge
        if isinstance(event, dict) and event.get("type") in ("ink", "ink_erase"):
            try:
                self._schedule_context(bridge if bridge is not None else self.bridge, event)
            except Exception:
                pass
        return []

    def _schedule_context(self, bridge, event):
        """Debounce ink/ink_erase into one silent board-context push."""
        if bridge is None or self._closed or self._closing:
            return
        self._context_event = event
        if self._context_task is not None and not self._context_task.done():
            self._context_task.cancel()
        self._context_task = asyncio.create_task(self._debounced_context(bridge))

    async def _debounced_context(self, bridge):
        try:
            await asyncio.sleep(self.context_debounce)
            if self._last_context_at is not None:
                wait = self.context_min_interval - (time.monotonic() - self._last_context_at)
                if wait > 0:
                    await asyncio.sleep(wait)
            if self._closed or self._closing:
                return
            await self.send_context(bridge.board_summary(self._context_event))
        except asyncio.CancelledError:
            raise
        except Exception:
            return

    async def send_context(self, text: str):
        """Send board context to GPT-Live silently.

        Uses session.instructions.append with delegation_id null: developer instructions stay in
        conversation history through compaction and are included in future backend delegations
        (which is what actually calls the annotate tool). 500-token content limit.
        """
        if not text or self._closed:
            return
        if not self._started:
            self._pending_context.append(text)
            return
        await self._send_context_now(text)

    @staticmethod
    def _format_context(text):
        """Fit board context under MAX_CONTEXT_CHARS without dropping the newest lines.

        When over budget, older lines are dropped from the front of the body (after the
        stroke-count header), keeping the newest strokes, transcript and latest speech.
        """
        budget = MAX_CONTEXT_CHARS - len(CONTEXT_MARKER)
        if len(text) <= budget:
            return CONTEXT_MARKER + text
        lines = text.split("\n")
        header = None
        rest = lines
        if lines and lines[0].startswith("Strokes ("):
            header = lines[0]
            rest = lines[1:]
        kept = []
        used = (len(header) + 1) if header else 0
        for line in reversed(rest):
            cost = len(line) + 1
            if used + cost > budget:
                break
            kept.append(line)
            used += cost
        kept.reverse()
        if not kept and rest:
            room = budget - used
            if room > 0:
                kept = [rest[-1][:room]]
        parts = ([header] if header else []) + kept
        return (CONTEXT_MARKER + "\n".join(parts))[:MAX_CONTEXT_CHARS]

    async def _send_context_now(self, text):
        if self.ws is None:
            return
        self._context_counter += 1
        content = self._format_context(text)
        try:
            await self.ws.send(json.dumps({
                "type": "session.instructions.append",
                "event_id": "board_context_%d" % self._context_counter,
                "delegation_id": None,
                "content": content,
            }))
        except Exception:
            return
        self._last_context_at = time.monotonic()

    async def _flush_context(self):
        pending = self._pending_context
        self._pending_context = []
        for text in pending:
            await self._send_context_now(text)

    async def _emit(self, msg):
        if self.on_message is not None:
            await self.on_message(msg)

    async def send_audio(self, pcm_b64: str):
        if self.ws is None or not pcm_b64 or self._closed:
            return
        try:
            await self.ws.send(json.dumps({"type": "session.input_audio.append", "audio": pcm_b64}))
        except Exception:
            return
        self._last_audio_sent = time.monotonic()

    async def close(self):
        self._closing = True
        self._stop_keepalive()
        if self._context_task is not None:
            if not self._context_task.done():
                self._context_task.cancel()
                try:
                    await self._context_task
                except (asyncio.CancelledError, Exception):
                    pass
            self._context_task = None
        if self._tool_flush is not None and not self._tool_flush.done():
            self._tool_flush.cancel()
        self._tool_flush = None
        if self._pump is not None:
            self._pump.cancel()
            self._pump = None
        if self.ws is not None:
            try:
                await self.ws.send(json.dumps({"type": "session.close"}))
            except Exception:
                pass
            try:
                await self.ws.close()
            except Exception:
                pass
            self.ws = None
        self._started = False
