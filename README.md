# Intent Canvas - standalone probe

> **V2 is here:** [`v2/`](v2/README.md) is **Hermes Board**, the voice-first collaborative whiteboard (GPT-Live full-duplex audio, WebSocket protocol, ghost annotations, no text chat UI). Run it with `cd v2 && python3 -m venv .venv && .venv/bin/pip install websockets && .venv/bin/python server.py --provider mock`. V1 (this page) stays at the repo root unchanged.

A pen-first shared canvas: sketch a dashboard, explain it by voice, and the AI annotates the same canvas until it can turn the sketch into an approved intent card. Nothing is built after dispatch; the card is written to a queue.

## Run

```bash
cd intent-canvas
python server.py --mock        # UI only, fake AI replies
python server.py               # real model calls (SubQ by default)
python server.py --provider openai --model <model>          # OpenAI
python server.py --provider custom --base-url http://host:port/v1 --model <model> --api-key-env MY_KEY
python server.py --host 0.0.0.0 --port 8770   # reachable from another device on your network
python server.py --dispatch kanban           # approval creates a real Hermes Kanban task
```

No provider is hardcoded: SubQ and OpenAI are presets, and `custom` accepts any OpenAI-compatible endpoint. The API key is read from the environment or `~/.hermes/.env`, never from the browser or the command line. If your key is stored under another name, pass `--api-key-env NAME`, or set `INTENT_CANVAS_API_KEY`.

## Dispatch

- `--dispatch file` (default) saves approved cards to `dispatches.jsonl`.
- `--dispatch kanban` also creates a Hermes Kanban task for the `default` profile and polls its status back into the card. Use `--hermes-bin` if `hermes` is not on PATH.

## Tablet over LAN

Pen input works over plain HTTP on your local network. **Speech does not**: Chrome and Edge only allow microphone access in a secure context, so use HTTPS for voice. Options are an Nginx Proxy Manager host with your existing certificate, or Tailscale Serve. Without HTTPS, use the typed fallback.

Open http://127.0.0.1:8770 (or the Pi's address from another device).

## How it works

- Draw with a pen or mouse. The ink layer holds your strokes.
- The transcript comes from the browser's speech recognition, or type into the box.
- Each utterance is timestamped against the strokes being drawn, so "this box" is sent to the model as an anchor: the stroke id and its normalized box, not just ambiguous words.
- After a pen-lift pause (2 s) with no speech for 1.5 s, the sketch and transcript go to `/api/analyze`.
- The model returns annotations (labels, arrows, questions) drawn on the ghost layer, plus optional questions spoken aloud.
- **Arrow correction:** enable it, draw an arrow at a region, and speak. The client sends a crop around the arrow tip plus the correction.
- When the model is confident, an intent card appears. Edit it by pen, voice or tap, then approve. Approval appends it to `dispatches.jsonl`.
- With the card open, say "approved" or "discard", or draw a check mark with the pen, to approve.
- Every event is also logged server-side to `sessions/<session id>.jsonl`. **Replay** redraws the session from that log.

## Files

- `server.py` - static server plus model proxy and dispatch endpoint (stdlib only).
- `static/index.html`, `static/style.css`, `static/app.js` - the client.
- `dispatches.jsonl` - approved cards.

## Verified

In a real browser against the mock model: sketch input, pause-triggered analysis, ghost annotations, questions, intent card, editing, dispatch, arrow correction, undo, clear and ghost toggle.

Also verified: the voice-approval command handler, pen check-mark approval with synthetic pen events, and replay restoring the session from the server-side log. A real Kanban dispatch created task `t_9641c5a0` and the gateway worker started it; the card overlay showed its live status. Stroke/speech anchoring was verified in the outgoing payload: an utterance spoken while a box was drawn was attached to that stroke with its normalized bbox.

Race hardening, verified in the browser with a deliberately delayed model response: a double Analyze sends exactly one request; Finish during a request aborts it and sends exactly one forced request; a double Finish does not stack a second forced request. A request sequence guard also ignores any stale response.

Error paths verified in the browser: a network failure shows a clear message and re-enables Analyze; a provider error surfaces the server's message; a failed dispatch shows the reason and re-enables Approve; malformed annotations are dropped or clamped before drawing.

With the real model through the app: two calls on 19 December 2026 returned valid annotations with normalized boxes, sensible questions, and a complete editable intent card (about 25 seconds for the card).

## Not yet verified

- Real speech input, which needs a microphone and a supported browser.
- Palm rejection and pen pressure on real pen hardware.
