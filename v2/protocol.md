# Board protocol v0

One duplex session between the human's board and the agent. JSON objects, one per message.
The protocol is the real work: it decides what the agent can know and do, independent of any model.

## Client to agent

```json
{"type": "ink", "stroke": {"id": 12, "points": [[x, y, pressure], ...], "box": [x0, y0, x1, y1], "t": 1797783316}}
{"type": "ink_erase", "id": 12}
{"type": "speech", "text": "this box is the header", "t": 1797783317}
{"type": "view", "image": "data:image/png;base64,....", "t": 1797783318}
{"type": "card_request"}
```

- `ink` is the cheap always-on channel: exact strokes with ids, bounding boxes and timestamps.
- `view` is a rasterised snapshot, sent on a slow rhythm or on demand, for layout the agent cannot infer.
- `speech` is the transcript side-channel. With speech-to-speech it is a by-product, not the medium.

## Agent to client

```json
{"type": "annotate", "id": 3, "kind": "label", "region": [x0, y0, x1, y1], "anchor": [x, y], "text": "header"}
{"type": "annotate", "id": 4, "kind": "arrow", "region": [x0, y0, x1, y1], "anchor": [x, y], "text": "to the list"}
{"type": "annotate", "id": 5, "kind": "question", "region": [x0, y0, x1, y1], "anchor": [x, y], "text": "what filters here?"}
{"type": "annotate_remove", "id": 3}
{"type": "say", "text": "Is the middle section a chart?"}
{"type": "card", "card": {"purpose": "...", "regions": [], "constraints": [], "deliverable": "...", "acceptance": []}}
```

- Annotations are `label`, `arrow` or `question`. Every one carries a `region` so it can be anchored, redrawn or withdrawn.
- The agent may remove or revise its own annotations at any time (`annotate_remove`).
- `say` is speech the agent wants spoken. The agent speaks only when it has something to say.

## Rules

- **Strict layers.** The agent never edits human ink. `annotate*` only touch the ghost layer. The human may erase or hide the ghost layer at will.
- **Region first.** Every agent mark names the region it is about, so "this box" is an object, not a guess.
- **Provisional marks.** Annotations are guesses that expire: the client drops any annotation whose region's ink has changed since it arrived.
- **Replayable.** Every message is logged to `sessions/<session id>.jsonl`, in order, for replay.
- **Card on demand.** `card_request` is the only path to an intent card. The board keeps the thinking otherwise.
