"""Rule-based stand-in for a model: lets the whole board loop run with no API credit."""


class MockProvider:
    name = "mock"

    def handle(self, event, bridge):
        kind = event.get("type")
        if kind == "ink":
            stroke = event.get("stroke", {})
            box = stroke.get("box", [0, 0, 0, 0])
            return [{
                "type": "annotate",
                "kind": "label",
                "region": box,
                "anchor": [box[0], box[1]],
                "text": bridge.guess_shape(box),
                "_stroke_id": stroke.get("id"),
            }]
        if kind == "card_request":
            return [{"type": "card", "card": bridge.build_card()}]
        return []
