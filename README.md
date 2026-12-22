# Hermes Board

A collaborative board between a human and an agent, as a Hermes feature.

You are chatting with your agent, you say "let's hop on the board", you explain by drawing and talking,
you hop off, and the conversation continues with what the board produced.

## v1 scope

- The agent may **annotate only**: labels, arrows, questions on a ghost layer. It never edits your ink.
- **Continuous**: it annotates while you draw, revising or withdrawing its own marks, with no fixed prompt moment.
- **Full duplex voice**: continuous speech in and out, barge-in, no STT/TTS chain.
- **Perception**: structured ink always, rasterised views on a slow rhythm or on demand.
- **Card on demand**: the board keeps the thinking; a card is produced only when you ask.

Decisions: `/home/ahmed/files/collaborative-board-decisions.md`. Wire format: `protocol.md`.

## Layout

- `server.py`: serves the UI, hosts the `/ws` endpoint, relays events, logs the session to `sessions/<id>.jsonl`.
- `bridge.py`: the agent side of the protocol - board model, region map, annotation lifecycle.
- `providers/`: swappable intelligence. `mock.py` needs no model; `openai_live.py` is the GPT-Live (`gpt-live-1.2`) adapter and the board's single live voice provider; `text.py` is an OpenAI-compatible text fallback.
- `static/`: the board UI - full-bleed dot-grid white canvas, ink + ghost layers, floating bottom toolbar (Pen, Eraser, Undo, Clear, Mic), collapsible Assistant panel with one editable transcript/typing field and Make card, and the editable Intent Card.
- `scripts/` or `tests/`: end-to-end protocol test.

## Run

```bash
cd /mnt/ssd/projects/hermes-board
.venv/bin/python server.py --host 0.0.0.0 --port 8780 --provider mock
```

`--provider openai_live` uses GPT-Live (`gpt-live-1.2`) over the OpenAI Live API
(`wss://api.openai.com/v1/live/sessions`), reading the key from `OPENAI_API_KEY` (or the env file).
It is not a hard dependency: the server runs with `mock` or `text` without any OpenAI credit.
In the browser, the floating bottom toolbar's "Mic off/on" button starts and stops duplex
microphone capture; it needs HTTPS or localhost and a permission grant. Typed speech or turning
the mic off flushes the agent's queued voice (barge-in). The Assistant panel (top-right ☰ toggle)
holds one editable transcript/typing field (incoming speech and transcription stream into it; type
your reply after the transcript and press Enter to send, or Shift+Enter for a newline) plus the Send
and Make card buttons; the Intent Card stacks underneath it, and the
header "Layer on/off" toggle hides or shows the agent's ghost layer. Pen and Eraser act on your
ink only; Eraser hit-tests strokes and sends `ink_erase` for each one it removes.

Tests:

```bash
.venv/bin/python -m unittest tests/test_openai_live.py -v
# with server.py --provider mock --host 127.0.0.1 --port 8780 running:
.venv/bin/python tests/protocol_test.py
```
