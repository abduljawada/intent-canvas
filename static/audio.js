// Duplex audio for GPT-Live: captures microphone audio as 24 kHz PCM16 and sends it as base64;
// queues the agent's audio deltas for playback through one shared 24 kHz AudioContext.
class DuplexAudio {
  constructor(send) {
    this.send = send;
    this.enabled = false;
    this.ctx = null;
    this.stream = null;
    this.source = null;
    this.node = null;
    this.playQueue = [];
    this.playing = false;
    this.generation = 0;
    this.currentSource = null;
    this._timer = null;
    this._resolveWait = null;
  }

  ensureContext() {
    if (!this.ctx) {
      try {
        this.ctx = new AudioContext({ sampleRate: 24000 });
      } catch (err) {
        this.ctx = new AudioContext();
      }
    }
    if (this.ctx.state === "suspended") {
      this.ctx.resume().catch(() => {});
    }
    return this.ctx;
  }

  async start() {
    if (this.enabled) return true;
    if (!navigator.mediaDevices || !window.AudioContext) {
      return false;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const ctx = this.ensureContext();
      const source = ctx.createMediaStreamSource(stream);
      const processor = ctx.createScriptProcessor(4096, 1, 1);
      processor.onaudioprocess = (e) => this.onAudio(e.inputBuffer);
      source.connect(processor);
      processor.connect(ctx.destination);
      this.stream = stream;
      this.source = source;
      this.node = processor;
      this.enabled = true;
      return true;
    } catch (err) {
      return false;
    }
  }

  stop() {
    this.enabled = false;
    if (this.node) {
      this.node.onaudioprocess = null;
      try { this.node.disconnect(); } catch (err) { /* already disconnected */ }
      this.node = null;
    }
    if (this.source) {
      try { this.source.disconnect(); } catch (err) { /* already disconnected */ }
      this.source = null;
    }
    if (this.stream) {
      for (const track of this.stream.getTracks()) track.stop();
      this.stream = null;
    }
  }

  onAudio(buffer) {
    if (!this.enabled) return;
    const input = buffer.getChannelData(0);
    const pcm = new Int16Array(input.length);
    for (let i = 0; i < input.length; i++) {
      const s = Math.max(-1, Math.min(1, input[i]));
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    const bytes = new Uint8Array(pcm.buffer);
    let binary = "";
    for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
    this.send({ type: "audio", data: btoa(binary), t: Date.now() / 1000 });
  }

  // Barge-in: drop whatever the agent was about to say, and stop the chunk playing now.
  flush() {
    this.playQueue = [];
    this.generation++;
    if (this._timer) {
      clearTimeout(this._timer);
      this._timer = null;
    }
    if (this._resolveWait) {
      const resolve = this._resolveWait;
      this._resolveWait = null;
      resolve();
    }
    if (this.currentSource) {
      try { this.currentSource.stop(); } catch (err) { /* already stopped */ }
      this.currentSource = null;
    }
    this.playing = false;
  }

  play(b64) {
    if (!b64) return;
    this.playQueue.push(b64);
    if (!this.playing) this.drain();
  }

  async drain() {
    this.playing = true;
    const gen = this.generation;
    const ctx = this.ensureContext();
    while (this.playQueue.length > 0) {
      if (gen !== this.generation) return;
      const b64 = this.playQueue.shift();
      const binary = atob(b64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      const pcm = new Int16Array(bytes.buffer);
      const buf = ctx.createBuffer(1, pcm.length, 24000);
      const ch = buf.getChannelData(0);
      for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.connect(ctx.destination);
      this.currentSource = src;
      src.start();
      await new Promise((resolve) => {
        this._resolveWait = resolve;
        this._timer = setTimeout(() => {
          this._resolveWait = null;
          resolve();
        }, (pcm.length / 24000) * 1000);
      });
      this._timer = null;
      if (this.currentSource === src) this.currentSource = null;
      if (gen !== this.generation) return;
    }
    this.playing = false;
  }
}
