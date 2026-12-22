# Hermes Board

Intent Canvas **v2**: a collaborative board between a human and an agent, as a Hermes feature.
It lives in `v2/` of this repo; v1 (the original Intent Canvas) stays at the repo root.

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
- `static/`: the board UI - a voice-only whiteboard: full-bleed dot-grid white canvas, ink + ghost layers, and one floating bottom toolbar (Pen, Eraser, Undo, Clear, Mic, Layer). There is no text chat UI, transcript box, typing field or intent card in the browser; incoming `say`/`transcript`/`card` messages are accepted and ignored.
- `scripts/` or `tests/`: end-to-end protocol test.

## Run

```bash
cd v2
python3 -m venv .venv && .venv/bin/pip install websockets   # once
.venv/bin/python server.py --host 0.0.0.0 --port 8780 --provider mock
```

`--provider openai_live` uses GPT-Live (`gpt-live-1.2`) over the OpenAI Live API
(`wss://api.openai.com/v1/live/sessions`), reading the key from `OPENAI_API_KEY` (or the env file).
It is not a hard dependency: the server runs with `mock` or `text` without any OpenAI credit.
The browser UI is voice-only: you talk to the agent with the microphone, hear it, and see its
annotations on the canvas. The floating bottom toolbar is the whole control surface, with
icon-only buttons (each with a `title` and `aria-label`):
- **Pen** and **Eraser** act on your ink only; Eraser hit-tests strokes and sends `ink_erase` for
  each one it removes.
- **Undo** removes your last stroke; **Clear** removes all of them.
- **Mic** starts and stops duplex microphone capture (`DuplexAudio`); it needs HTTPS or localhost
  and a permission grant, highlights while active, flashes an error state if capture fails, and
  flushes the agent's queued voice on stop (barge-in). There is no text label.
- **Layer** shows or hides the agent's ghost annotation layer (`aria-pressed`).

The HUD keeps only the "Hermes Board" wordmark and a small connection state dot (green connected,
accent for live voice, red disconnected). Text messages from the server (`say`, `transcript`,
`card`) are accepted without errors and are not rendered.

Tests:

```bash
.venv/bin/python -m unittest tests/test_openai_live.py -v
# with server.py --provider mock --host 127.0.0.1 --port 8780 running:
.venv/bin/python tests/protocol_test.py
```
