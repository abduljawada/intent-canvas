// App: wires the ink layer, the ghost layer, the websocket and the server's agent messages.
const statusEl = document.getElementById("status");
const transcriptEl = document.getElementById("transcript");
const cardOverlay = document.getElementById("cardOverlay");
const cardText = document.getElementById("cardText");

const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");

function send(msg) {
  if (ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(msg));
  }
}

function addTranscript(text) {
  const div = document.createElement("div");
  div.textContent = text;
  transcriptEl.appendChild(div);
  transcriptEl.scrollTop = transcriptEl.scrollHeight;
}

const ghost = new GhostLayer(document.getElementById("ghost"));
const ink = new InkBoard(
  document.getElementById("ink"),
  (stroke) => {
    ghost.overlap(stroke.box);  // provisional marks expire when ink changes beneath them
    send({ type: "ink", stroke: stroke });
  },
  (id) => send({ type: "ink_erase", id: id })
);

const audio = new DuplexAudio(send);
const micBtn = document.getElementById("micBtn");

function updateMicButton() {
  if (!micBtn) return;
  if (audio.enabled) {
    micBtn.textContent = "Mic on";
  } else {
    micBtn.textContent = "Mic off";
  }
}

if (micBtn) {
  micBtn.onclick = async () => {
    if (audio.enabled) {
      audio.stop();
      audio.flush();
      updateMicButton();
      return;
    }
    micBtn.textContent = "Mic starting...";
    const ok = await audio.start();
    if (!ok) {
      audio.flush();
      micBtn.textContent = "Mic unavailable";
      addTranscript("Agent: microphone unavailable (needs HTTPS or localhost and permission)");
      return;
    }
    updateMicButton();
  };
  updateMicButton();
}

ws.onopen = () => { statusEl.textContent = "connected"; };
ws.onclose = () => { statusEl.textContent = "disconnected"; };
ws.onerror = () => { statusEl.textContent = "connection error"; };

ws.onmessage = (ev) => {
  let msg;
  try { msg = JSON.parse(ev.data); } catch (e) { return; }
  switch (msg.type) {
    case "session":
      statusEl.textContent = "session " + msg.id + " (" + msg.provider + ")";
      break;
    case "annotate":
      ghost.add(msg);
      break;
    case "annotate_remove":
      ghost.remove(msg.id);
      break;
    case "say":
      addTranscript("Agent: " + msg.text);
      break;
    case "transcript":
      addTranscript((msg.role === "user" ? "You: " : "Agent: ") + msg.delta);
      break;
    case "audio":
      audio.play(msg.data);
      break;
    case "card":
      cardText.textContent = JSON.stringify(msg.card, null, 2);
      cardOverlay.hidden = false;
      break;
  }
};

document.getElementById("hideGhost").onclick = () => {
  const visible = ghost.toggle();
  document.getElementById("hideGhost").textContent = visible ? "Hide agent layer" : "Show agent layer";
};
document.getElementById("undo").onclick = () => ink.undo();
document.getElementById("clear").onclick = () => ink.clearAll();
document.getElementById("cardBtn").onclick = () => send({ type: "card_request" });
document.getElementById("cardClose").onclick = () => { cardOverlay.hidden = true; };

document.getElementById("sayForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const input = document.getElementById("sayInput");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  audio.flush();  // barge-in: stop the agent's queued speech when the user speaks
  addTranscript("You: " + text);
  send({ type: "speech", text: text, t: Date.now() / 1000 });
});
