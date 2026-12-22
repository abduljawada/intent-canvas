"""End-to-end protocol test for Hermes Board (mock provider)."""
import asyncio
import json
import urllib.request
from pathlib import Path

from websockets.asyncio.client import connect

BASE = "http://127.0.0.1:8780"
SESSIONS = Path("/mnt/ssd/projects/hermes-board/sessions")


async def main():
    with urllib.request.urlopen(BASE + "/", timeout=5) as resp:
        html = resp.read().decode()
    assert "Hermes Board" in html, "index page not served"
    with urllib.request.urlopen(BASE + "/app.js", timeout=5) as resp:
        assert resp.status == 200
    print("static ok (%d bytes of index.html)" % len(html))

    async with connect("ws://127.0.0.1:8780/ws") as ws:
        hello = json.loads(await ws.recv())
        assert hello["type"] == "session", hello
        print("session:", hello["id"], hello["provider"])

        await ws.send(json.dumps({
            "type": "ink",
            "stroke": {"id": 1, "points": [[100, 100, 0.5], [300, 100, 0.5], [300, 200, 0.5], [100, 200, 0.5]],
                       "box": [100, 100, 300, 200], "t": 1.0},
        }))
        ann1 = json.loads(await ws.recv())
        assert ann1["type"] == "annotate" and ann1["kind"] == "label", ann1
        print("annotation 1:", ann1["id"], ann1["text"], ann1["region"])

        await ws.send(json.dumps({
            "type": "ink",
            "stroke": {"id": 2, "points": [[150, 150, 0.5], [350, 160, 0.5]], "box": [150, 150, 350, 160], "t": 2.0},
        }))
        rem1 = json.loads(await ws.recv())
        ann2 = json.loads(await ws.recv())
        assert rem1["type"] == "annotate_remove" and rem1["id"] == ann1["id"], rem1
        assert ann2["type"] == "annotate" and ann2["kind"] == "label", ann2
        print("overlapping ink expired annotation", rem1["id"], "and produced", ann2["id"], ann2["text"])

        await ws.send(json.dumps({"type": "speech", "text": "this bar is the header", "t": 3.0}))

        await ws.send(json.dumps({"type": "card_request"}))
        card = json.loads(await ws.recv())
        assert card["type"] == "card" and "purpose" in card["card"], card
        print("card:", card["card"]["purpose"], "| regions:", len(card["card"]["regions"]))

        await ws.send(json.dumps({"type": "ink_erase", "id": 2}))
        rem2 = json.loads(await ws.recv())
        assert rem2["type"] == "annotate_remove" and rem2["id"] == ann2["id"], rem2
        print("erasing stroke removed annotation", rem2["id"])

    logs = sorted(SESSIONS.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    latest = logs[-1]
    entries = [json.loads(line) for line in latest.read_text().splitlines() if line.strip()]
    ins = [e for e in entries if e["dir"] == "in"]
    outs = [e for e in entries if e["dir"] == "out"]
    assert len(ins) >= 5 and len(outs) >= 6, (len(ins), len(outs))
    print("session log:", latest.name, "in", len(ins), "out", len(outs))
    print("PROTOCOL TEST PASSED")


asyncio.run(main())
