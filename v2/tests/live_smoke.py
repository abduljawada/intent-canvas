"""Short live smoke test for --provider openai_live (uses real OpenAI credit).

Start the server first:
  .venv/bin/python server.py --provider openai_live --host 127.0.0.1 --port 8780

Then run:
  .venv/bin/python tests/live_smoke.py [wav_path]

Streams the WAV (24 kHz mono PCM16) into the board websocket, keeps silence flowing,
and waits for an outgoing annotate that covers region [100, 100, 300, 200].
"""
import asyncio
import base64
import json
import sys
import time
import wave
from pathlib import Path

from websockets.asyncio.client import connect

WS_URL = "ws://127.0.0.1:8780/ws"
DEFAULT_WAV = "/mnt/ssd/hermes-home/cache/scratch/say.wav"
TARGET_REGION = [100, 100, 300, 200]
CHUNK_SAMPLES = 4096


async def main():
    wav_path = Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_WAV)
    with wave.open(str(wav_path), "rb") as w:
        assert w.getnchannels() == 1, "mono wav required"
        assert w.getsampwidth() == 2, "PCM16 wav required"
        assert w.getframerate() == 24000, "24 kHz wav required"
        pcm = w.readframes(w.getnframes())
    chunk_bytes = CHUNK_SAMPLES * 2
    chunk_delay = CHUNK_SAMPLES / 24000.0

    started = time.monotonic()
    async with connect(WS_URL, max_size=None) as ws:
        received = []
        found = None
        done = asyncio.Event()

        async def reader():
            nonlocal found
            try:
                async for raw in ws:
                    msg = json.loads(raw)
                    received.append(msg)
                    print("recv:", json.dumps(msg)[:240], flush=True)
                    if msg.get("type") == "say" and "unavailable" in str(msg.get("text", "")):
                        done.set()
                        return
                    if msg.get("type") == "annotate":
                        region = msg.get("region") or []
                        if len(region) == 4 and all(abs(float(a) - float(b)) < 1e-6 for a, b in zip(region, TARGET_REGION)):
                            found = msg
                            done.set()
                            return
            except Exception as exc:
                print("reader ended:", exc, flush=True)
                done.set()

        read_task = asyncio.create_task(reader())
        await asyncio.sleep(0.5)
        for i in range(0, len(pcm), chunk_bytes):
            await ws.send(json.dumps({
                "type": "audio",
                "data": base64.b64encode(pcm[i:i + chunk_bytes]).decode("ascii"),
                "t": time.time(),
            }))
            await asyncio.sleep(chunk_delay)

        silence = base64.b64encode(b"\x00" * chunk_bytes).decode("ascii")
        deadline = time.monotonic() + 18.0
        while time.monotonic() < deadline and not done.is_set():
            await ws.send(json.dumps({"type": "audio", "data": silence, "t": time.time()}))
            try:
                await asyncio.wait_for(done.wait(), timeout=chunk_delay)
            except asyncio.TimeoutError:
                pass
        read_task.cancel()
        elapsed = time.monotonic() - started

    if found is None:
        print("LIVE SMOKE FAILED: no annotate for region %s in %.1fs" % (TARGET_REGION, elapsed))
        print("received types:", [m.get("type") for m in received])
        sys.exit(1)
    print("LIVE SMOKE PASSED: annotate id=%s kind=%s region=%s text=%r in %.1fs"
          % (found.get("id"), found.get("kind"), found.get("region"), found.get("text"), elapsed))


if __name__ == "__main__":
    asyncio.run(main())
