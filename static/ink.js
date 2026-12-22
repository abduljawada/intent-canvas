// Ink layer: human strokes only. Pen and mouse draw; touch is ignored while a pen is down.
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

  start(e) {
    if (e.pointerType === "pen") this.penDown = true;
    if (e.pointerType === "touch" && this.penDown) return;
    this.current = {
      id: this.nextId++,
      points: [[e.clientX, e.clientY, e.pressure || 0.5]],
      box: [e.clientX, e.clientY, e.clientX, e.clientY],
      t: Date.now() / 1000,
    };
    try { this.canvas.setPointerCapture(e.pointerId); } catch (err) { /* synthetic events have no active pointer */ }
  }

  move(e) {
    if (!this.current) return;
    if (e.pointerType === "touch" && this.penDown) return;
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
    if (!this.current) return;
    const stroke = this.current;
    this.current = null;
    this.strokes.push(stroke);
    if (this.onStroke) this.onStroke(stroke);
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
      ctx.strokeStyle = "#2f2a22";
      ctx.lineWidth = 3;
      ctx.beginPath();
      stroke.points.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
      ctx.stroke();
    }
  }
}
