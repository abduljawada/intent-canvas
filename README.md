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
- `providers/`: swappable intelligence. `mock.py` needs no model; `openai_realtime.py` is the GPT Realtime (OpenAI Realtime API) adapter, the default realtime target; `openai_live.py` is the GPT-Live adapter; `text.py` is an OpenAI-compatible text fallback.
- `static/`: the board - ink layer, ghost layer, transcript strip, card overlay.
- `scripts/` or `tests/`: end-to-end protocol test.

## Run

```bash
cd /mnt/ssd/projects/hermes-board
.venv/bin/python server.py --host 0.0.0.0 --port 8780 --provider mock
```

`--provider openai_realtime` uses the OpenAI Realtime API (`wss://api.openai.com/v1/realtime`),
reading the key from `OPENAI_API_KEY` (or the env file). It is not a hard dependency: the server runs
with `mock` or `text` without any OpenAI credit.
