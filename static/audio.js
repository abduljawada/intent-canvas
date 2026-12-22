// Duplex audio, feature-flagged: only active when the server runs a realtime provider.
// Captures microphone audio as 24 kHz PCM16 and sends it as base64; queues audio deltas for playback.
class DuplexAudio {
  constructor(send) {
    this.send = send;
    this.enabled = false;
    this.ctx = null;
    this.node = null;
    this.playQueue = [];
    this.playing = false;
  }

  async start() {
    if (!navigator.mediaDevices || !window.AudioContext) {
      return false;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      this.ctx = new AudioContext();
      const source = this.ctx.createMediaStreamSource(stream);
      const processor = this.ctx.createScriptProcessor(4096, 1, 1);
      processor.onaudioprocess = (e) => this.onAudio(e.inputBuffer);
      source.connect(processor);
      processor.connect(this.ctx.destination);
      this.node = processor;
      this.enabled = true;
      return true;
    } catch (err) {
      return false;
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

  // Barge-in: drop whatever the agent was about to say.
  flush() {
    this.playQueue = [];
  }

  play(b64) {
    if (!b64) return;
    this.playQueue.push(b64);
    if (!this.playing) this.drain();
  }

  async drain() {
    this.playing = true;
    while (this.playQueue.length > 0) {
      const b64 = this.playQueue.shift();
      const binary = atob(b64);
      const bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      const pcm = new Int16Array(bytes.buffer);
      const ctx = this.ctx || new AudioContext({ sampleRate: 24000 });
      const buf = ctx.createBuffer(1, pcm.length, 24000);
      const ch = buf.getChannelData(0);
      for (let i = 0; i < pcm.length; i++) ch[i] = pcm[i] / 32768;
      const src = ctx.createBufferSource();
      src.buffer = buf;
      src.connect(ctx.destination);
      src.start();
      await new Promise((resolve) => setTimeout(resolve, (pcm.length / 24000) * 1000));
    }
    this.playing = false;
  }
}
