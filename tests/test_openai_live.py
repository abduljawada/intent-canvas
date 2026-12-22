"""Unit tests for the GPT-Live provider adapter (no network, fake websocket)."""
import asyncio
import base64
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import providers.openai_live as openai_live  # noqa: E402
from bridge import Bridge  # noqa: E402
from providers.openai_live import ANNOTATE_TOOL, LIVE_URL, OpenAILiveProvider  # noqa: E402

os.environ.setdefault("HERMES_BOARD_TEST_KEY", "test-key")


class FakeWS:
    def __init__(self):
        self.sent = []
        self._queue = asyncio.Queue()
        self.closed = False

    async def send(self, raw):
        self.sent.append(json.loads(raw))

    def push(self, event):
        self._queue.put_nowait(json.dumps(event))

    async def close(self):
        self.closed = True
        self._queue.put_nowait(None)

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        while True:
            item = await self._queue.get()
            if item is None:
                break
            yield item


async def spin(n=20):
    for _ in range(n):
        await asyncio.sleep(0)


class LiveProviderTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake_ws = FakeWS()
        self.connect_calls = []
        self._real_connect = openai_live.connect

        async def fake_connect(url, additional_headers=None):
            self.connect_calls.append((url, additional_headers))
            return self.fake_ws

        openai_live.connect = fake_connect
        self.messages = []

        async def on_message(msg):
            self.messages.append(msg)

        self.on_message = on_message

    async def asyncTearDown(self):
        openai_live.connect = self._real_connect
        if getattr(self, "provider", None) is not None:
            await self.provider.close()

    def make_provider(self, with_bridge=False, **kwargs):
        defaults = {
            "api_key_env": "HERMES_BOARD_TEST_KEY",
            "silence_interval": 0,
            "tool_batch_delay": 0.01,
        }
        defaults.update(kwargs)
        self.provider = OpenAILiveProvider(**defaults)
        self.bridge = Bridge(self.provider) if with_bridge else None
        if self.bridge is not None:
            self.provider.attach_bridge(self.bridge)
        return self.provider

    async def test_session_start_payload(self):
        provider = self.make_provider()
        await provider.connect(self.on_message)
        self.assertEqual(self.connect_calls[0][0], LIVE_URL)
        self.assertEqual(self.connect_calls[0][1], {"Authorization": "Bearer test-key"})
        self.assertEqual(len(self.fake_ws.sent), 1)
        start = self.fake_ws.sent[0]
        self.assertEqual(start["type"], "session.start")
        session = start["session"]
        self.assertEqual(session["model"], "gpt-live-1.2")
        self.assertEqual(session["audio"]["format"], {"type": "audio/pcm", "rate": 24000})
        self.assertEqual(session["audio"]["output"]["voice"], "marin")
        delegation = session["delegation"]
        self.assertEqual(delegation["type"], "responses")
        responses = delegation["responses"]
        self.assertEqual(responses["model"], "gpt-6-luna")
        self.assertEqual(responses["tool_choice"], "auto")
        self.assertEqual(responses["tools"], [ANNOTATE_TOOL])
        tool = responses["tools"][0]
        self.assertEqual(tool["type"], "function")
        self.assertEqual(tool["name"], "annotate")
        self.assertEqual(tool["parameters"]["required"], ["kind", "region", "text"])
        self.assertEqual(tool["parameters"]["properties"]["kind"]["enum"], ["label", "arrow", "question"])

    async def test_session_started_maps_to_session_message(self):
        provider = self.make_provider()
        await provider.connect(self.on_message)
        self.fake_ws.push({"type": "session.started", "session": {"id": "live_abc"}})
        await spin()
        self.assertIn({"type": "session", "provider": "openai_live", "id": "live_abc"}, self.messages)
        self.assertEqual(provider.session_id, "live_abc")

    async def test_audio_transcript_error_closed_mapping(self):
        provider = self.make_provider()
        await provider.connect(self.on_message)
        self.fake_ws.push({"type": "session.output_audio.delta", "delta": "QUJD"})
        self.fake_ws.push({"type": "session.input_transcript.delta", "delta": "hello"})
        self.fake_ws.push({"type": "session.output_transcript.delta", "delta": "hi there"})
        self.fake_ws.push({"type": "error", "error": {"message": "boom"}})
        self.fake_ws.push({"type": "session.closed", "reason": "expired"})
        await spin()
        self.assertIn({"type": "audio", "data": "QUJD"}, self.messages)
        self.assertIn({"type": "transcript", "role": "user", "delta": "hello"}, self.messages)
        self.assertIn({"type": "transcript", "role": "agent", "delta": "hi there"}, self.messages)
        self.assertTrue(any(m["type"] == "say" and "boom" in m["text"] for m in self.messages))
        self.assertTrue(any(m["type"] == "say" and "expired" in m["text"] for m in self.messages))

    async def test_nested_function_call_emits_annotation_and_result(self):
        provider = self.make_provider(with_bridge=True)
        await provider.connect(self.on_message)
        self.fake_ws.push({"type": "session.started", "session": {"id": "live_1"}})
        self.fake_ws.push({
            "type": "response.event",
            "event": {
                "type": "response.output_item.done",
                "item": {
                    "type": "function_call",
                    "call_id": "call_1",
                    "name": "annotate",
                    "arguments": json.dumps({"kind": "label", "region": [100, 100, 300, 200], "text": "header"}),
                },
            },
        })
        await spin()
        await asyncio.sleep(0.05)
        annotations = [m for m in self.messages if m.get("type") == "annotate"]
        self.assertEqual(len(annotations), 1)
        ann = annotations[0]
        self.assertEqual(ann["id"], 1)
        self.assertEqual(ann["kind"], "label")
        self.assertEqual(ann["region"], [100.0, 100.0, 300.0, 200.0])
        self.assertEqual(ann["anchor"], [100.0, 100.0])
        self.assertEqual(ann["text"], "header")
        self.assertIn(1, self.bridge.annotations)
        self.assertEqual(self.bridge.annotations[1]["text"], "header")

        outputs = [m for m in self.fake_ws.sent if m.get("type") == "response.item.create"]
        self.assertEqual(len(outputs), 1)
        item = outputs[0]["item"]
        self.assertEqual(item["type"], "function_call_output")
        self.assertEqual(item["call_id"], "call_1")
        self.assertEqual(json.loads(item["output"]), {"ok": True, "id": 1})
        creates = [m for m in self.fake_ws.sent if m.get("type") == "response.create"]
        self.assertEqual(len(creates), 1)
        idx_item = self.fake_ws.sent.index(outputs[0])
        idx_create = self.fake_ws.sent.index(creates[0])
        self.assertLess(idx_item, idx_create)

    async def test_multiple_pending_calls_share_one_response_create_and_ids(self):
        provider = self.make_provider(with_bridge=True)
        # A bridge-generated annotation first, to prove provider ids never collide.
        first = self.bridge.register_annotation({
            "type": "annotate", "kind": "label", "region": [0, 0, 10, 10],
            "anchor": [0, 0], "text": "first",
        })
        self.assertEqual(first["id"], 1)
        await provider.connect(self.on_message)
        self.fake_ws.push({"type": "session.started", "session": {"id": "live_2"}})
        self.fake_ws.push({
            "type": "response.event",
            "event": {
                "type": "response.output_item.done",
                "item": {
                    "type": "function_call", "call_id": "call_a", "name": "annotate",
                    "arguments": json.dumps({"kind": "label", "region": [1, 2, 3, 4], "text": "a"}),
                },
            },
        })
        self.fake_ws.push({
            "type": "response.event",
            "event": {
                "type": "response.output_item.done",
                "item": {
                    "type": "function_call", "call_id": "call_b", "name": "annotate",
                    "arguments": json.dumps({"kind": "question", "region": [5, 6, 7, 8], "text": "b?"}),
                },
            },
        })
        await spin()
        await asyncio.sleep(0.05)
        annotations = [m for m in self.messages if m.get("type") == "annotate"]
        self.assertEqual([a["id"] for a in annotations], [2, 3])
        self.assertEqual(sorted(self.bridge.annotations), [1, 2, 3])
        outputs = [m for m in self.fake_ws.sent if m.get("type") == "response.item.create"]
        self.assertEqual([o["item"]["call_id"] for o in outputs], ["call_a", "call_b"])
        creates = [m for m in self.fake_ws.sent if m.get("type") == "response.create"]
        self.assertEqual(len(creates), 1)
        last_output_index = self.fake_ws.sent.index(outputs[-1])
        create_index = self.fake_ws.sent.index(creates[0])
        self.assertLess(last_output_index, create_index)

    async def test_invalid_tool_arguments_do_not_annotate(self):
        provider = self.make_provider(with_bridge=True)
        await provider.connect(self.on_message)
        self.fake_ws.push({
            "type": "response.event",
            "event": {
                "type": "response.output_item.done",
                "item": {
                    "type": "function_call", "call_id": "call_bad", "name": "annotate",
                    "arguments": json.dumps({"kind": "circle", "region": [1, 2], "text": "x"}),
                },
            },
        })
        await spin()
        await asyncio.sleep(0.05)
        self.assertEqual([m for m in self.messages if m.get("type") == "annotate"], [])
        outputs = [m for m in self.fake_ws.sent if m.get("type") == "response.item.create"]
        self.assertEqual(len(outputs), 1)
        payload = json.loads(outputs[0]["item"]["output"])
        self.assertFalse(payload["ok"])
        self.assertIn("kind", payload["error"])
        creates = [m for m in self.fake_ws.sent if m.get("type") == "response.create"]
        self.assertEqual(len(creates), 1)

    async def test_text_truncated_to_160_chars(self):
        provider = self.make_provider(with_bridge=True)
        await provider.connect(self.on_message)
        self.fake_ws.push({
            "type": "response.event",
            "event": {
                "type": "response.output_item.done",
                "item": {
                    "type": "function_call", "call_id": "call_long", "name": "annotate",
                    "arguments": json.dumps({"kind": "arrow", "region": [0, 0, 5, 5], "text": "x" * 300}),
                },
            },
        })
        await spin()
        await asyncio.sleep(0.05)
        ann = [m for m in self.messages if m.get("type") == "annotate"][0]
        self.assertEqual(len(ann["text"]), 160)

    async def test_bridge_handle_ink_speech_and_card_does_not_crash(self):
        provider = self.make_provider(with_bridge=True)
        self.assertEqual(
            await self.bridge.handle({
                "type": "ink",
                "stroke": {"id": 1, "points": [[1, 1, 0.5], [5, 5, 0.5]], "box": [1, 1, 5, 5]},
            }),
            [],
        )
        self.assertEqual(await self.bridge.handle({"type": "speech", "text": "this is the header"}), [])
        self.assertEqual(await self.bridge.handle({"type": "card_request"}), [])
        self.assertEqual(await self.bridge.handle({"type": "view", "box": [0, 0, 10, 10]}), [])
        self.assertEqual(await self.bridge.handle({"type": "ink_erase", "id": 1}), [])
        self.assertEqual(self.bridge.transcript, ["this is the header"])
        # Provider handle is also directly awaitable and tolerates a bridge.
        for event in (
            {"type": "speech", "text": "x"},
            {"type": "card_request"},
            {"type": "view"},
            {"type": "ink", "stroke": {"id": 2, "points": [], "box": [0, 0, 1, 1]}},
            {"type": "ink_erase", "id": 2},
        ):
            self.assertEqual(await provider.handle(event, self.bridge), [])

    async def test_send_context_uses_instructions_append_after_start(self):
        provider = self.make_provider()
        await provider.connect(self.on_message)
        await provider.send_context("Strokes (1): id 1 box [0, 0, 10, 10]")
        self.assertEqual([m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"], [])
        self.fake_ws.push({"type": "session.started", "session": {"id": "live_3"}})
        await spin()
        appends = [m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"]
        self.assertEqual(len(appends), 1)
        self.assertIsNone(appends[0]["delegation_id"])
        self.assertTrue(appends[0]["content"].startswith("Board context:\n"))
        self.assertIn("Strokes (1)", appends[0]["content"])
        self.assertTrue(appends[0]["event_id"].startswith("board_context_"))
        self.assertEqual([m for m in self.fake_ws.sent if m.get("type") == "session.thinking.append"], [])

        await provider.send_context("z" * 5000)
        appends = [m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"]
        self.assertEqual(len(appends), 2)
        self.assertLessEqual(len(appends[1]["content"]), openai_live.MAX_CONTEXT_CHARS)
        self.assertNotEqual(appends[0]["event_id"], appends[1]["event_id"])

    async def test_ink_burst_debounces_to_one_context_append(self):
        provider = self.make_provider(
            with_bridge=True, context_debounce=0.03, context_min_interval=0.05,
        )
        await provider.connect(self.on_message)
        self.fake_ws.push({"type": "session.started", "session": {"id": "live_burst"}})
        await spin()
        self.fake_ws.sent.clear()

        for i in range(1, 6):
            self.assertEqual(await self.bridge.handle({
                "type": "ink",
                "stroke": {"id": i, "points": [[1, 1, 0.5], [5, 5, 0.5]], "box": [1, 1, 5, 5]},
            }), [])
        # Not sent synchronously, not one per stroke.
        self.assertEqual([m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"], [])
        await asyncio.sleep(0.01)
        self.assertEqual([m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"], [])
        await asyncio.sleep(0.08)
        appends = [m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"]
        self.assertEqual(len(appends), 1)
        self.assertEqual(appends[0]["delegation_id"], None)
        self.assertIn("Strokes (5):", appends[0]["content"])
        self.assertIn("id 5", appends[0]["content"])
        # Ink context never asks the model to speak or creates a response.
        self.assertEqual([m for m in self.fake_ws.sent if m.get("type") == "response.create"], [])

    async def test_ink_context_is_throttled_and_erase_marks_dirty(self):
        provider = self.make_provider(
            with_bridge=True, context_debounce=0.02, context_min_interval=0.2,
        )
        await provider.connect(self.on_message)
        self.fake_ws.push({"type": "session.started", "session": {"id": "live_throttle"}})
        await spin()
        self.fake_ws.sent.clear()

        await self.bridge.handle({
            "type": "ink", "stroke": {"id": 1, "points": [[1, 1, 0.5]], "box": [1, 1, 2, 2]},
        })
        await asyncio.sleep(0.06)
        appends = [m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"]
        self.assertEqual(len(appends), 1)

        # Another ink event cannot push sooner than context_min_interval.
        await self.bridge.handle({
            "type": "ink_erase", "id": 1,
        })
        await asyncio.sleep(0.06)
        appends = [m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"]
        self.assertEqual(len(appends), 1)
        await asyncio.sleep(0.2)
        appends = [m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"]
        self.assertEqual(len(appends), 2)
        self.assertIn("Strokes (0):", appends[1]["content"])

    async def test_speech_and_card_request_send_context_immediately(self):
        provider = self.make_provider(
            with_bridge=True, context_debounce=5.0, context_min_interval=5.0,
        )
        await provider.connect(self.on_message)
        self.fake_ws.push({"type": "session.started", "session": {"id": "live_immediate"}})
        await spin()
        self.fake_ws.sent.clear()

        speech = {"type": "speech", "text": "label the box I just drew as header"}
        await self.bridge.handle(speech)
        await provider.send_context(self.bridge.board_summary(speech))
        appends = [m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"]
        self.assertEqual(len(appends), 1)
        self.assertIn("Latest speech: label the box I just drew as header", appends[0]["content"])

        card = {"type": "card_request"}
        await self.bridge.handle(card)
        await provider.send_context(self.bridge.board_summary(card))
        appends = [m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"]
        self.assertEqual(len(appends), 2)
        self.assertIn("The human asked for the intent card now.", appends[1]["content"])

    async def test_context_content_is_capped_and_keeps_newest_lines(self):
        provider = self.make_provider(with_bridge=True)
        await provider.connect(self.on_message)
        self.fake_ws.push({"type": "session.started", "session": {"id": "live_cap"}})
        await spin()
        self.fake_ws.sent.clear()

        for i in range(1, 61):
            self.bridge.strokes[i] = {
                "id": i,
                "points": [[100, 100, 0.5], [300, 100, 0.5], [300, 200, 0.5], [100, 200, 0.5]],
                "box": [100, 100, 300, 200],
            }
        self.bridge.transcript = [
            "hello there, this is a longer earlier transcript line to force trimming of older strokes"
        ]
        summary = self.bridge.board_summary({
            "type": "speech", "text": "label the box I just drew as header",
        })
        self.assertIn("Strokes (60, showing last 25):", summary)
        self.assertNotIn("id 1 ", summary)
        self.assertIn("id 36", summary)
        self.assertIn("id 60", summary)
        self.assertIn(
            "Transcript: hello there, this is a longer earlier transcript line to force trimming of older strokes",
            summary,
        )
        self.assertIn("Latest speech: label the box I just drew as header", summary)
        self.assertGreater(len(summary), openai_live.MAX_CONTEXT_CHARS)

        await provider.send_context(summary)
        appends = [m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"]
        self.assertEqual(len(appends), 1)
        content = appends[0]["content"]
        self.assertLessEqual(len(content), openai_live.MAX_CONTEXT_CHARS)
        self.assertTrue(content.startswith("Board context:\n"))
        self.assertIn("Strokes (60, showing last 25):", content)
        # Oldest shown strokes were trimmed, newest lines kept intact.
        self.assertNotIn("id 36", content)
        self.assertIn("id 60", content)
        self.assertIn(
            "Transcript: hello there, this is a longer earlier transcript line to force trimming of older strokes",
            content,
        )
        self.assertIn("Latest speech: label the box I just drew as header", content)

        # A single oversized line is still capped and keeps the marker.
        await provider.send_context("z" * 5000)
        appends = [m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"]
        self.assertEqual(len(appends), 2)
        self.assertLessEqual(len(appends[1]["content"]), openai_live.MAX_CONTEXT_CHARS)
        self.assertTrue(appends[1]["content"].startswith("Board context:\n"))

    async def test_close_cancels_pending_ink_context(self):
        provider = self.make_provider(
            with_bridge=True, context_debounce=0.1, context_min_interval=0.1,
        )
        await provider.connect(self.on_message)
        self.fake_ws.push({"type": "session.started", "session": {"id": "live_close"}})
        await spin()
        self.fake_ws.sent.clear()
        await self.bridge.handle({
            "type": "ink", "stroke": {"id": 1, "points": [[1, 1, 0.5]], "box": [1, 1, 2, 2]},
        })
        await provider.close()
        await asyncio.sleep(0.2)
        self.assertEqual([m for m in self.fake_ws.sent if m.get("type") == "session.instructions.append"], [])
        self.assertIsNone(provider._context_task)

    async def test_close_sends_session_close(self):
        provider = self.make_provider()
        await provider.connect(self.on_message)
        await provider.close()
        self.assertTrue(any(m.get("type") == "session.close" for m in self.fake_ws.sent))
        self.assertTrue(self.fake_ws.closed)
        self.assertIsNone(provider.ws)

    async def test_keepalive_streams_silence_when_idle(self):
        self.provider = OpenAILiveProvider(
            api_key_env="HERMES_BOARD_TEST_KEY",
            silence_interval=0.01,
        )
        await self.provider.connect(self.on_message)
        self.fake_ws.push({"type": "session.started", "session": {"id": "live_silence"}})
        await asyncio.sleep(0.05)
        audio_sends = [m for m in self.fake_ws.sent if m.get("type") == "session.input_audio.append"]
        self.assertGreaterEqual(len(audio_sends), 2)
        decoded = base64.b64decode(audio_sends[0]["audio"])
        self.assertEqual(decoded, b"\x00" * (openai_live.SILENCE_SAMPLES * 2))


if __name__ == "__main__":
    unittest.main()
