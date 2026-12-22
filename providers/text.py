"""Text-only fallback over any OpenAI-compatible chat-completions endpoint.

The board state and the transcript go in; JSON annotations come out.
Set the key in the named env var (default OPENAI_API_KEY).
"""
import asyncio
import json
import os
import urllib.request

SYSTEM = (
    "You are annotating a shared whiteboard. The human sketches a UI and explains it by voice. "
    "Reply ONLY with JSON: {\"annotations\": [{\"kind\": \"label|arrow|question\", "
    "\"region\": [x0, y0, x1, y1], \"text\": \"...\"}], \"say\": \"...\"}. "
    "Annotate only; never invent strokes. Use region coordinates from the strokes given. "
    "Keep text short. If you need to ask something, use kind question and put it in say too."
)


class TextProvider:
    name = "text"

    def __init__(self, base_url="https://api.openai.com/v1", model="gpt-4o-mini", api_key_env="OPENAI_API_KEY"):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key_env = api_key_env

    def handle(self, event, bridge):
        kind = event.get("type")
        if kind not in ("ink", "ink_erase", "speech", "view", "card_request"):
            return []
        return asyncio.get_event_loop().run_in_executor(None, self._call, event, bridge)

    def _call(self, event, bridge):
        key = os.environ.get(self.api_key_env, "")
        if not key:
            return [{"type": "say", "text": "(text provider has no API key in %s)" % self.api_key_env}]
        summary = bridge.board_summary(event)
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": summary},
            ],
            "temperature": 1,
        }
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode())
            content = data["choices"][0]["message"]["content"]
        except Exception as exc:
            return [{"type": "say", "text": "(text provider error: %s)" % str(exc)[:160]}]
        try:
            start = content.find("{")
            parsed = json.loads(content[start:])
        except Exception:
            return [{"type": "say", "text": content[:200]}]
        out = []
        for ann in parsed.get("annotations", []):
            region = ann.get("region", [0, 0, 0, 0])
            out.append({
                "type": "annotate",
                "kind": ann.get("kind", "label"),
                "region": region,
                "anchor": [region[0], region[1]],
                "text": str(ann.get("text", ""))[:120],
            })
        if parsed.get("say"):
            out.append({"type": "say", "text": str(parsed["say"])[:200]})
        if event.get("type") == "card_request":
            out.append({"type": "card", "card": bridge.build_card()})
        return out
