// Ink layer: human strokes only. Pen and mouse draw; touch is ignored while a pen is down.
// Supports two tools: "pen" (draw) and "eraser" (hit-test strokes and erase them).
class InkBoard {
  constructor(canvas, onStroke, onErase) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.onStroke = onStroke;
    this.onErase = onErase;
    this.strokes = [];
    this.current = null;
    this.penDown = false;
    this.nextId = 1;
    this.tool = "pen";
    this.erasing = false;
    this.eraseRadius = 14;
    this.color = "#1f1f1f";
    this.width = 3;

    canvas.addEventListener("pointerdown", (e) => this.start(e));
    canvas.addEventListener("pointermove", (e) => this.move(e));
    canvas.addEventListener("pointerup", (e) => this.end(e));
    canvas.addEventListener("pointercancel", (e) => this.end(e));
    window.addEventListener("resize", () => this.resize());
    this.resize();
  }

  resize() {
    const dpr = window.devicePixelRatio || 1;
    this.canvas.width = Math.floor(innerWidth * dpr);
    this.canvas.height = Math.floor(innerHeight * dpr);
    this.canvas.style.width = innerWidth + "px";
    this.canvas.style.height = innerHeight + "px";
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.redraw();
  }

  setTool(tool) {
    this.tool = tool === "eraser" ? "eraser" : "pen";
    this.current = null;
    this.erasing = false;
    this.canvas.style.cursor = this.tool === "eraser" ? "cell" : "crosshair";
    return this.tool;
  }

  start(e) {
    if (e.pointerType === "pen") this.penDown = true;
    if (e.pointerType === "touch" && this.penDown) return;
    if (this.tool === "eraser") {
      this.erasing = true;
      try { this.canvas.setPointerCapture(e.pointerId); } catch (err) { /* synthetic events have no active pointer */ }
      this.eraseAt(e.clientX, e.clientY);
      return;
    }
    this.current = {
      id: this.nextId++,
      points: [[e.clientX, e.clientY, e.pressure || 0.5]],
      box: [e.clientX, e.clientY, e.clientX, e.clientY],
      t: Date.now() / 1000,
    };
    try { this.canvas.setPointerCapture(e.pointerId); } catch (err) { /* synthetic events have no active pointer */ }
  }

  move(e) {
    if (e.pointerType === "touch" && this.penDown) return;
    if (this.erasing) {
      this.eraseAt(e.clientX, e.clientY);
      return;
    }
    if (!this.current) return;
    const x = e.clientX;
    const y = e.clientY;
    this.current.points.push([x, y, e.pressure || 0.5]);
    const b = this.current.box;
    b[0] = Math.min(b[0], x);
    b[1] = Math.min(b[1], y);
    b[2] = Math.max(b[2], x);
    b[3] = Math.max(b[3], y);
    this.redraw();
  }

  end(e) {
    if (e.pointerType === "pen") this.penDown = false;
    if (this.erasing) {
      this.erasing = false;
      return;
    }
    if (!this.current) return;
    const stroke = this.current;
    this.current = null;
    this.strokes.push(stroke);
    if (this.onStroke) this.onStroke(stroke);
  }

  static distToSegment(px, py, ax, ay, bx, by) {
    const dx = bx - ax;
    const dy = by - ay;
    const len2 = dx * dx + dy * dy;
    let t = len2 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
    t = Math.max(0, Math.min(1, t));
    return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
  }

  strokeHits(stroke, x, y, radius) {
    const pts = stroke.points || [];
    if (!pts.length) return false;
    const reach = radius + (stroke.width || this.width) / 2;
    if (pts.length === 1) {
      return Math.hypot(pts[0][0] - x, pts[0][1] - y) <= reach;
    }
    for (let i = 1; i < pts.length; i++) {
      const [ax, ay] = pts[i - 1];
      const [bx, by] = pts[i];
      if (InkBoard.distToSegment(x, y, ax, ay, bx, by) <= reach) return true;
    }
    return false;
  }

  eraseAt(x, y) {
    if (!this.strokes.length) return;
    const remaining = [];
    const removed = [];
    for (const stroke of this.strokes) {
      if (this.strokeHits(stroke, x, y, this.eraseRadius)) removed.push(stroke);
      else remaining.push(stroke);
    }
    if (!removed.length) return;
    this.strokes = remaining;
    for (const stroke of removed) {
      if (this.onErase) this.onErase(stroke.id);
    }
    this.redraw();
  }

  undo() {
    const last = this.strokes.pop();
    if (last && this.onErase) this.onErase(last.id);
    this.redraw();
  }

  clearAll() {
    for (const s of this.strokes) {
      if (this.onErase) this.onErase(s.id);
    }
    this.strokes = [];
    this.redraw();
  }

  redraw() {
    const ctx = this.ctx;
    ctx.clearRect(0, 0, innerWidth, innerHeight);
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    const all = this.current ? this.strokes.concat([this.current]) : this.strokes;
    for (const stroke of all) {
      ctx.strokeStyle = this.color;
      ctx.lineWidth = this.width;
      ctx.beginPath();
      stroke.points.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
      ctx.stroke();
    }
  }
}
