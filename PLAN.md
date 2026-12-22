# Hermes Board: implementation plan

## 1. Shape

A standalone web app first, portable into a Hermes plugin later. Three processes in one repo:

```
Surface / phone browser  <--ws-->  server.py (Pi)  <--ws/http-->  agent bridge  <--> model provider
        ink + ghost + audio          relay + session log        Hermes-side adapter
```

Principles that drive the design: the board protocol is the real work, the model is swappable, the agent marks only the ghost layer, and every session is replayable.

## 2. Components

**Client (`static/`, vanilla JS, no build step)**
- `ink.js`: pen/mouse strokes, pointer capture, touch ignored while the pen is down, stroke ids, bounding boxes, undo/erase, and an eraser tool that hit-tests strokes.
- `ghost.js`: the agent's layer. Renders labels, arrows and question bubbles anchored to regions. Any mark whose region's ink has changed since arrival is dropped (provisional marks).
- `audio.js`: mic capture, PCM streaming up, PCM playback queue down through one shared 24 kHz AudioContext, barge-in that flushes the queue and stops the current chunk.
- `app.js`: websocket client, event dispatch, toolbar tools, assistant panel transcript, intent card fields, mic wiring.
- `index.html` / `style.css`: full-bleed dot-grid canvas with the Intent Canvas light theme, floating bottom toolbar and collapsible assistant/card sidebar, mobile-first.

**Server (`server.py`, Python stdlib + websockets)**
- Static file serving.
- `/ws` WebSocket endpoint: relays client events to the bridge, bridge messages to the client.
- Session log `sessions/<id>.jsonl`: every message both ways, timestamped, for replay.
- `--provider` flag choosing the bridge backend (see 3).

**Agent bridge (`bridge.py`)**
- The agent side of the protocol: receives ink, speech, views; decides when to annotate.
- Maintains the board model: strokes with ids and boxes, a region map, pending questions.
- Emits `annotate`, `annotate_remove`, `say`, `card`.
- Talks to a provider adapter for the actual intelligence.

**Provider adapter (`providers/`)**
- `mock.py`: no model. Rule-based: labels strokes by their shape, asks a question when a region looks ambiguous, produces a card from the region map. Lets the whole loop be tested with no API credit.
- `openai_live.py`: GPT-Live (`gpt-live-1.2`) duplex speech-to-speech over the OpenAI Live API websocket (`wss://api.openai.com/v1/live/sessions`), with Responses delegation and an `annotate` function tool. The single live voice provider. Needs OpenAI credit; the board runs without it on `mock` or `text`.
- `text.py`: text-only model fallback (any OpenAI-compatible endpoint), transcript and board state in, annotation JSON out.

## 3. Protocol v0

`protocol.md` is the normative document. Client sends `ink`, `ink_erase`, `speech`, `view`, `card_request`; the agent sends `annotate` (label/arrow/question with region and anchor), `annotate_remove`, `say`, `card`. Rules: strict layers, region-first marks, provisional marks, replayable log, card on demand.

## 4. Milestones

**M0: scaffold**
Repo, README, protocol.md, server serving a static page, websocket wiring, session log.
Done when: page loads over LAN, events round-trip, log has them.

**M1: ink and ghost (the board alone)**
Drawing, erasing, undo; ghost layer rendering with region anchoring; annotation expiry when ink changes. Driven by the mock bridge.
Done when: the mock labels your dashboard sketch and you can hide its layer.

**M2: the agent loop (text)**
Bridge with the board model plus `providers/text.py`; typed input as speech; annotations from a real model; question bubbles; card on demand.
Done when: a generic dashboard sketch yields a correct card within a few minutes and one correction.

**M3: duplex audio**
Audio capture/playback, barge-in, and `providers/openai_live.py` (GPT-Live).
Done when: you can talk and draw at once and interrupt it mid-sentence.

**M4: hop on, hop off**
The Hermes plugin shape: a board mode opened from chat, and the chat resuming with a card or transcript when you leave.

**M5: polish**
Replay UI, per-project memory (later), multi-user (parked), performance on the Surface.

## 5. Testing

- Protocol round trip: a websocket client sends ink, checks annotations come back, requests a card, and the session log records everything.
- Layout/behaviour checks in a real browser where possible.
- Latency budget tracked from M3: ink-to-annotation and speech round trip, printed per session.
- Every milestone verified on the Pi.

## 6. Risks

- **Live provider**: OpenAI credit is out and no other speech-to-speech key exists here. The board is fully buildable with `mock` and `text` providers; the speech layer waits for a provider or a local GPU.
- **Mic over LAN**: needs HTTPS on the tablet, or a tunnel.
- **Latency**: the Pi is a relay, not an inference box.
- **Pen feel**: pressure and palm rejection on the Surface need testing early.
