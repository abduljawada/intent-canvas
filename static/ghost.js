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

  draw() {
    const ctx = this.ctx;
    ctx.clearRect(0, 0, innerWidth, innerHeight);
    if (!this.visible) return;
    for (const ann of this.annotations.values()) {
      const r = ann.region || [0, 0, 0, 0];
      const w = r[2] - r[0];
      const h = r[3] - r[1];
      ctx.save();
      ctx.setLineDash([6, 4]);
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = ann.kind === "question" ? "#b05a2b" : "#2b6aa3";
      ctx.strokeRect(r[0] - 4, r[1] - 4, w + 8, h + 8);
      ctx.setLineDash([]);
      const text = ann.text || "";
      ctx.font = "13px system-ui, sans-serif";
      const tw = Math.ceil(ctx.measureText(text).width) + 12;
      const lx = r[0] - 4;
      const ly = (r[1] - 24) < 48 ? Math.min(innerHeight - 30, r[1] + 30) : Math.max(18, r[1] - 24);
      ctx.fillStyle = ann.kind === "question" ? "rgba(176, 90, 43, 0.92)" : "rgba(43, 106, 163, 0.92)";
      ctx.fillRect(lx, ly - 14, tw, 18);
      ctx.fillStyle = "#fffdf7";
      ctx.fillText(text, lx + 6, ly);
      if (ann.kind === "question") {
        ctx.fillStyle = "rgba(176, 90, 43, 0.92)";
        ctx.beginPath();
        ctx.arc(r[0] - 4, r[1] - 4, 4, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }
  }
}
