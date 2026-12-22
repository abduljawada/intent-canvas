// App: wires the ink layer, the ghost layer, the websocket and the server's agent messages.
const $ = (id) => document.getElementById(id);

const statusEl = $("status");
const agentStateEl = $("agentState");
const transcriptEl = $("transcript");
const panelEl = $("panel");
const panelToggle = $("panelToggle");
const panelClose = $("panelClose");
const ghostToggle = $("ghostToggle");
const cardEl = $("card");
const hintEl = $("hint");

const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");

function send(msg) {
  if (ws.readyState === WebSocket.OPEN) {
    ws.send(JSON.stringify(msg));
  }
}

/* ---------- transcript + typing field ---------- */
// The single editable field holds the committed transcript plus the user's unsent draft.
// `transcriptEntries` is the transcript source of truth; `draft` is whatever the user typed
// after it. Incoming messages re-render the committed part and leave the draft intact.
const transcriptEntries = [];
let draft = "";

function committedText() {
  return transcriptEntries.map((entry) => entry.text).join("\n");
}

function composeField() {
  const committed = committedText();
  if (!draft) return committed;
  return committed ? committed + "\n" + draft : draft;
}

function isAtBottom(el) {
  return el.scrollHeight - el.scrollTop - el.clientHeight <= 4;
}

// Read the textarea back into `draft`, so typing anywhere in the field is never lost.
function syncDraftFromField() {
  const value = transcriptEl.value;
  const committed = committedText();
  if (value.startsWith(committed)) {
    let rest = value.slice(committed.length);
    if (committed && rest.startsWith("\n")) rest = rest.slice(1);
    draft = rest;
    return;
  }
  if (!committed) { draft = value; return; }
  if (draft && value.endsWith(draft)) return;  // only the transcript body was edited
  // The user typed inside the committed transcript (or replaced the field): keep what they
  // added as the draft instead of dropping it on the next render.
  let p = 0;
  const maxP = Math.min(committed.length, value.length);
  while (p < maxP && committed[p] === value[p]) p++;
  let s = 0;
  while (s < committed.length - p && s < value.length - p &&
         committed[committed.length - 1 - s] === value[value.length - 1 - s]) s++;
  draft = value.slice(p, value.length - s);
}

function renderTranscript(forceScroll = false) {
  const el = transcriptEl;
  const active = document.activeElement === el;
  const atBottom = isAtBottom(el);
  const scrollTop = el.scrollTop;
  const caretFromEnd = active ? Math.max(0, el.value.length - el.selectionEnd) : null;
  el.value = composeField();
  if (active) {
    const pos = Math.max(0, el.value.length - caretFromEnd);
    try { el.setSelectionRange(pos, pos); } catch (e) { /* not focusable right now */ }
  }
  if (forceScroll || atBottom) {
    el.scrollTop = el.scrollHeight;
  } else {
    el.scrollTop = scrollTop;
  }
}

function addTranscript(text, role = "agent") {
  transcriptEntries.push({ role: role, text: text, mergeable: false });
  if (transcriptEntries.length > 300) transcriptEntries.splice(0, transcriptEntries.length - 300);
  renderTranscript();
}

// Streaming transcript deltas: merge consecutive chunks from the same speaker under one prefix.
function addTranscriptDelta(prefix, delta, role) {
  const last = transcriptEntries[transcriptEntries.length - 1];
  if (last && last.mergeable && last.role === role) {
    last.raw += delta;
    last.text = last.prefix + last.raw;
  } else {
    transcriptEntries.push({ role: role, prefix: prefix, raw: delta, text: prefix + delta, mergeable: true });
    if (transcriptEntries.length > 300) transcriptEntries.splice(0, transcriptEntries.length - 300);
  }
  renderTranscript();
}

/* ---------- ink + ghost ---------- */
const ghost = new GhostLayer($("ghost"));
const ink = new InkBoard(
  $("ink"),
  (stroke) => {
    ghost.overlap(stroke.box);  // provisional marks expire when ink changes beneath them
    if (hintEl) hintEl.style.display = "none";
    send({ type: "ink", stroke: stroke });
  },
  (id) => send({ type: "ink_erase", id: id })
);

/* ---------- tools ---------- */
const penTool = $("penTool");
const eraserTool = $("eraserTool");

function setTool(tool) {
  const active = ink.setTool(tool);
  penTool.classList.toggle("active", active === "pen");
  eraserTool.classList.toggle("active", active === "eraser");
}

penTool.onclick = () => setTool("pen");
eraserTool.onclick = () => setTool("eraser");
$("undo").onclick = () => ink.undo();
$("clear").onclick = () => ink.clearAll();

/* ---------- assistant panel ---------- */
function setPanel(open) {
  panelEl.classList.toggle("collapsed", !open);
  panelToggle.setAttribute("aria-expanded", String(open));
}

panelToggle.onclick = () => setPanel(panelEl.classList.contains("collapsed"));
panelClose.onclick = () => setPanel(false);

function setAgentState(label, kind) {
  agentStateEl.textContent = label;
  agentStateEl.className = "pill" + (kind ? " " + kind : "");
}

/* ---------- agent layer toggle ---------- */
ghostToggle.onclick = () => {
  const visible = ghost.toggle();
  ghostToggle.textContent = visible ? "Layer on" : "Layer off";
  ghostToggle.classList.toggle("off", !visible);
  ghostToggle.setAttribute("aria-pressed", String(visible));
};

/* ---------- audio ---------- */
const audio = new DuplexAudio(send);
const micBtn = $("micBtn");
const micState = $("micState");

function updateMicButton(label) {
  micState.textContent = label || (audio.enabled ? "Mic on" : "Mic off");
  micBtn.classList.toggle("on", audio.enabled);
}

micBtn.onclick = async () => {
  if (audio.enabled) {
    audio.stop();
    audio.flush();  // barge-in: stop queued/playing agent speech when the mic goes off
    updateMicButton();
    return;
  }
  micState.textContent = "Mic starting…";
  const ok = await audio.start();
  if (!ok) {
    audio.flush();
    updateMicButton("Mic unavailable");
    addTranscript("Agent: microphone unavailable (needs HTTPS or localhost and permission)", "system");
    return;
  }
  updateMicButton();
};
updateMicButton();

/* ---------- intent card ---------- */
function formatList(value) {
  if (value == null) return "";
  if (typeof value === "string") return value;
  if (Array.isArray(value)) {
    return value.map((item) => (typeof item === "string" ? item : JSON.stringify(item))).join("\n");
  }
  return String(value);
}

function formatRegions(regions) {
  if (regions == null) return "";
  if (typeof regions === "string") return regions;
  if (!Array.isArray(regions)) return JSON.stringify(regions, null, 2);
  return regions.map((region) => {
    if (region == null) return "";
    if (typeof region === "string") return region;
    if (typeof region !== "object") return String(region);
    const name = region.name || region.label || region.title || "";
    const box = region.box || region.region || region.bbox;
    if (Array.isArray(box)) {
      const nums = box.map((n) => (Number.isFinite(Number(n)) ? Math.round(Number(n) * 100) / 100 : n));
      return (name ? name + ": " : "") + "[" + nums.join(", ") + "]";
    }
    if (region.role) return (name ? name + ": " : "") + region.role;
    return JSON.stringify(region);
  }).join("\n");
}

function showCard(card) {
  card = card || {};
  $("cardPurpose").value = card.purpose || "";
  $("cardRegions").value = formatRegions(card.regions);
  $("cardConstraints").value = formatList(card.constraints);
  $("cardDeliverable").value = card.deliverable || "";
  $("cardAcceptance").value = formatList(card.acceptance);
  cardEl.classList.remove("hidden");
  setPanel(true);
}

$("cardClose").onclick = () => { cardEl.classList.add("hidden"); };
$("cardCloseX").onclick = () => { cardEl.classList.add("hidden"); };

/* ---------- typed speech + card request ---------- */
const sayForm = $("sayForm");

transcriptEl.addEventListener("input", syncDraftFromField);

function submitSay() {
  syncDraftFromField();
  const text = draft.trim();
  if (!text) return;
  audio.flush();  // barge-in: stop the agent's queued speech when the user speaks
  draft = "";
  addTranscript("You: " + text, "you");
  send({ type: "speech", text: text, t: Date.now() / 1000 });
}

sayForm.addEventListener("submit", (e) => {
  e.preventDefault();
  submitSay();
});

transcriptEl.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.shiftKey || e.isComposing) return;  // Shift+Enter inserts a newline
  e.preventDefault();
  submitSay();
});

$("cardBtn").onclick = () => send({ type: "card_request" });

/* ---------- websocket lifecycle ---------- */
ws.onopen = () => {
  statusEl.textContent = "connected";
  setAgentState("connected", "on");
};
ws.onclose = () => {
  statusEl.textContent = "disconnected";
  setAgentState("offline", "warn");
};
ws.onerror = () => {
  statusEl.textContent = "connection error";
  setAgentState("error", "warn");
};

ws.onmessage = (ev) => {
  let msg;
  try { msg = JSON.parse(ev.data); } catch (e) { return; }
  switch (msg.type) {
    case "session":
      statusEl.textContent = "session " + msg.id + " · " + msg.provider;
      setAgentState(msg.provider === "openai_live" ? "live" : "connected", "live");
      break;
    case "annotate":
      ghost.add(msg);
      break;
    case "annotate_remove":
      ghost.remove(msg.id);
      break;
    case "say":
      addTranscript("Agent: " + msg.text, "agent");
      break;
    case "transcript": {
      const mine = msg.role === "user";
      addTranscriptDelta(mine ? "You: " : "Agent: ", msg.delta || "", mine ? "you" : "agent");
      break;
    }
    case "audio":
      audio.play(msg.data);
      break;
    case "card":
      showCard(msg.card);
      break;
  }
};

/* ---------- test hook ---------- */
window.__board = {
  strokeCount: () => ink.strokes.length,
  tool: () => ink.tool,
  ghostVisible: () => ghost.visible,
  transcript: () => transcriptEntries.map((e) => e.text),
};
