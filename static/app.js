// App: wires the ink layer, the ghost layer, the websocket and the server's agent messages.
// The board is voice-only: the only control surface is the floating bottom toolbar, and the
// only agent output is speech (audio) plus marks on the ghost layer.
const $ = (id) => document.getElementById(id);

const statusDot = $("statusDot");
const penTool = $("penTool");
const eraserTool = $("eraserTool");
const layerBtn = $("layerBtn");
const layerSlash = $("layerSlash");
const micBtn = $("micBtn");
const micOffIcon = $("micOffIcon");
const micOnIcon = $("micOnIcon");

const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");

function send(msg) {
  if (ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(msg));
  }
}

function setConnection(state, label) {
  statusDot.className = "statusDot" + (state ? " " + state : "");
  statusDot.setAttribute("aria-label", label);
  statusDot.title = label;
}

/* ---------- ink + ghost ---------- */
const ghost = new GhostLayer($("ghost"));
const ink = new InkBoard(
  $("ink"),
  (stroke) => {
    ghost.overlap(stroke.box);  // provisional marks expire when ink changes beneath them
    send({ type: "ink", stroke: stroke });
  },
  (id) => send({ type: "ink_erase", id: id })
);

/* ---------- tools ---------- */
function setTool(tool) {
  const active = ink.setTool(tool);
  penTool.classList.toggle("active", active === "pen");
  eraserTool.classList.toggle("active", active === "eraser");
}

penTool.onclick = () => setTool("pen");
eraserTool.onclick = () => setTool("eraser");
$("undo").onclick = () => ink.undo();
$("clear").onclick = () => ink.clearAll();

/* ---------- agent layer toggle ---------- */
function setGhostVisible(visible) {
  layerBtn.classList.toggle("active", visible);
  layerBtn.classList.toggle("off", !visible);
  layerBtn.setAttribute("aria-pressed", String(visible));
  const label = visible ? "Hide agent layer" : "Show agent layer";
  layerBtn.title = label;
  layerBtn.setAttribute("aria-label", label);
  layerSlash.classList.toggle("hidden", visible);
}

layerBtn.onclick = () => setGhostVisible(ghost.toggle());
setGhostVisible(ghost.visible);

/* ---------- audio ---------- */
const audio = new DuplexAudio(send);
let micErrorTimer = null;

function setMicState(state) {
  micBtn.classList.toggle("on", state === "on");
  micBtn.classList.toggle("starting", state === "starting");
  micBtn.classList.toggle("error", state === "error");
  micBtn.setAttribute("aria-pressed", String(state === "on"));
  micOnIcon.classList.toggle("hidden", state !== "on");
  micOffIcon.classList.toggle("hidden", state === "on");
  const label = state === "on" ? "Stop microphone"
    : state === "starting" ? "Starting microphone"
    : state === "error" ? "Microphone unavailable"
    : "Start microphone";
  micBtn.title = label;
  micBtn.setAttribute("aria-label", label);
}

micBtn.onclick = async () => {
  if (micErrorTimer) {
    clearTimeout(micErrorTimer);
    micErrorTimer = null;
  }
  if (audio.enabled) {
    audio.stop();
    audio.flush();  // barge-in: stop queued/playing agent speech when the mic goes off
    setMicState("off");
    return;
  }
  setMicState("starting");
  const ok = await audio.start();
  if (!ok) {
    audio.flush();
    setMicState("error");
    console.error("Hermes Board: microphone unavailable (needs HTTPS or localhost and permission)");
    micErrorTimer = setTimeout(() => {
      micErrorTimer = null;
      if (!audio.enabled) setMicState("off");
    }, 1600);
    return;
  }
  setMicState("on");
};
setMicState("off");

/* ---------- websocket lifecycle ---------- */
ws.onopen = () => setConnection("connected", "Connected");
ws.onclose = () => setConnection("disconnected", "Disconnected");
ws.onerror = () => setConnection("error", "Connection error");

ws.onmessage = (ev) => {
  let msg;
  try { msg = JSON.parse(ev.data); } catch (e) { return; }
  switch (msg.type) {
    case "session":
      if (msg.provider === "openai_live") {
        setConnection("live", "Connected · live voice");
      } else {
        setConnection("connected", "Connected · " + msg.provider);
      }
      break;
    case "annotate":
      ghost.add(msg);
      break;
    case "annotate_remove":
      ghost.remove(msg.id);
      break;
    case "audio":
      audio.play(msg.data);
      break;
    case "say":
    case "transcript":
    case "card":
      // Voice-only board: text output is ignored, not rendered.
      console.debug("Hermes Board: ignoring text message", msg.type);
      break;
  }
};

/* ---------- test hook ---------- */
window.__board = {
  strokeCount: () => ink.strokes.length,
  tool: () => ink.tool,
  ghostVisible: () => ghost.visible,
  annotationCount: () => ghost.annotations.size,
  micOn: () => audio.enabled,
  audio: audio,
};
