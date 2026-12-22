"""The agent side of the board protocol: board model, annotation lifecycle, provider dispatch."""
import inspect

# Keep board summaries inside the 500-token (about 1200 char) context append limit.
MAX_SUMMARY_STROKES = 25


def _boxes_overlap(a, b) -> bool:
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


class Bridge:
    def __init__(self, provider):
        self.provider = provider
        self.strokes = {}
        self.annotations = {}
        self.next_annotation_id = 1
        self.transcript = []

    async def handle(self, event: dict) -> list:
        out = []
        out.extend(self._apply(event))
        replies = self.provider.handle(event, self)
        if inspect.isawaitable(replies):
            replies = await replies
        for msg in replies or []:
            out.append(self._finalize(msg))
        return out

    def _apply(self, event: dict) -> list:
        kind = event.get("type")
        out = []
        if kind == "ink":
            stroke = event.get("stroke", {})
            box = stroke.get("box")
            sid = stroke.get("id")
            if box:
                for aid in list(self.annotations):
                    ann = self.annotations[aid]
                    if ann.get("_stroke_id") == sid:
                        continue
                    if _boxes_overlap(box, ann.get("region", [0, 0, 0, 0])):
                        out.append({"type": "annotate_remove", "id": aid})
                        del self.annotations[aid]
            self.strokes[sid] = stroke
        elif kind == "ink_erase":
            sid = event.get("id")
            self.strokes.pop(sid, None)
            for aid in list(self.annotations):
                if self.annotations[aid].get("_stroke_id") == sid:
                    out.append({"type": "annotate_remove", "id": aid})
                    del self.annotations[aid]
        elif kind == "speech":
            self.transcript.append(str(event.get("text", "")))
        return out

    def _allocate_annotation_id(self) -> int:
        aid = self.next_annotation_id
        self.next_annotation_id += 1
        return aid

    def register_annotation(self, msg: dict) -> dict:
        """Give an annotate message a unique id and register it in the ghost layer model.

        Used by live providers that emit annotations directly from their event pump,
        so provider-generated and bridge-generated ids share one sequence.
        """
        msg = dict(msg)
        aid = self._allocate_annotation_id()
        msg["id"] = aid
        self.annotations[aid] = msg
        return msg

    def _finalize(self, msg: dict) -> dict:
        if msg.get("type") == "annotate":
            msg = self.register_annotation(msg)
        return msg

    def guess_shape(self, box) -> str:
        w = float(box[2]) - float(box[0])
        h = float(box[3]) - float(box[1])
        if w <= 1.0 and h <= 1.0:
            return "a dot"
        if w <= 1.0:
            return "a tall line"
        if h <= 1.0:
            return "a wide bar"
        if w > 3.0 * h:
            return "a wide bar"
        if h > 2.0 * w:
            return "a tall panel"
        return "a panel"

    def build_card(self) -> dict:
        regions = []
        for aid in sorted(self.annotations):
            ann = self.annotations[aid]
            regions.append({"name": ann.get("text", "region"), "box": ann.get("region", [0, 0, 0, 0])})
        return {
            "purpose": "A sketch of %d marked region%s." % (len(regions), "" if len(regions) == 1 else "s"),
            "regions": regions,
            "constraints": ["Mobile web layout on a single portrait phone screen"],
            "deliverable": "A working screen matching the sketch.",
            "acceptance": [
                "Every region in the sketch is present and labelled as drawn.",
                "The layout fits the viewport.",
            ],
        }

    def board_summary(self, event: dict = None) -> str:
        # Strokes are kept in insertion order, so the tail is the most recent ink.
        items = list(self.strokes.items())
        total = len(items)
        shown = items[-MAX_SUMMARY_STROKES:]
        header = "Strokes (%d" % total
        if total > len(shown):
            header += ", showing last %d" % len(shown)
        header += "):"
        parts = [header]
        for sid, st in shown:
            parts.append("- id %s box %s points %d" % (sid, st.get("box"), len(st.get("points", []))))
        if self.transcript:
            parts.append("Transcript: " + " ".join(self.transcript[-6:]))
        if event:
            if event.get("type") == "card_request":
                parts.append("The human asked for the intent card now.")
            elif event.get("type") == "speech":
                parts.append("Latest speech: " + str(event.get("text", "")))
        return "\n".join(parts)
