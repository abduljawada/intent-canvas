// Ghost layer: the agent's marks only. Labels, arrows and questions anchored to regions.
// Provisional: when new ink overlaps a mark's region, that mark expires.
class GhostLayer {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.annotations = new Map();
    this.visible = true;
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
    this.draw();
  }

  add(ann) {
    this.annotations.set(ann.id, ann);
    this.draw();
  }

  remove(id) {
    this.annotations.delete(id);
    this.draw();
  }

  clear() {
    this.annotations.clear();
    this.draw();
  }

  toggle() {
    this.visible = !this.visible;
    this.canvas.style.display = this.visible ? "block" : "none";
    this.draw();
    return this.visible;
  }

  overlap(box) {
    for (const ann of this.annotations.values()) {
      const r = ann.region || [0, 0, 0, 0];
      if (!(box[2] < r[0] || r[2] < box[0] || box[3] < r[1] || r[3] < box[1])) {
        this.remove(ann.id);
      }
    }
  }

  drawArrow(ctx, x1, y1, x2, y2) {
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
    const ang = Math.atan2(y2 - y1, x2 - x1);
    const L = 9;
    ctx.beginPath();
    ctx.moveTo(x2, y2);
    ctx.lineTo(x2 - L * Math.cos(ang - 0.4), y2 - L * Math.sin(ang - 0.4));
    ctx.lineTo(x2 - L * Math.cos(ang + 0.4), y2 - L * Math.sin(ang + 0.4));
    ctx.closePath();
    ctx.fillStyle = ctx.strokeStyle;
    ctx.fill();
  }

  draw() {
    const ctx = this.ctx;
    ctx.clearRect(0, 0, innerWidth, innerHeight);
    if (!this.visible) return;
    for (const ann of this.annotations.values()) {
      const r = ann.region || [0, 0, 0, 0];
      const w = r[2] - r[0];
      const h = r[3] - r[1];
      const color = ann.kind === "question" ? "#d93025" : "#5b5fc7";
      ctx.save();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = color;
      if (ann.kind === "question") ctx.setLineDash([6, 4]);
      ctx.strokeRect(r[0] - 4, r[1] - 4, w + 8, h + 8);
      ctx.setLineDash([]);
      if (ann.kind === "arrow" && Array.isArray(ann.anchor)) {
        this.drawArrow(ctx, ann.anchor[0], ann.anchor[1], r[0] + w / 2, r[1] + h / 2);
      } else {
        const dotX = Math.max(0, r[0] - 4);
        const dotY = Math.max(0, r[1] - 4);
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(dotX, dotY, 3, 0, Math.PI * 2);
        ctx.fill();
      }
      const text = ann.text || "";
      if (text) {
        ctx.font = "13px \"Segoe UI\", system-ui, sans-serif";
        const tw = Math.ceil(ctx.measureText(text).width) + 12;
        const lx = r[0] - 4;
        const ly = (r[1] - 24) < 48 ? Math.min(innerHeight - 30, r[1] + 30) : Math.max(18, r[1] - 24);
        ctx.fillStyle = "rgba(255, 255, 255, 0.94)";
        ctx.fillRect(lx, ly - 14, tw, 18);
        ctx.strokeStyle = color;
        ctx.lineWidth = 1;
        ctx.strokeRect(lx + 0.5, ly - 13.5, tw - 1, 17);
        ctx.fillStyle = "#1f1f1f";
        ctx.fillText(text, lx + 6, ly);
      }
      ctx.restore();
    }
  }
}
