const $ = (id) => document.getElementById(id);
const ink = $('ink'), ghost = $('ghost');
const ictx = ink.getContext('2d'), gctx = ghost.getContext('2d');
const now = () => Date.now();
const sessionId = 's_' + Math.random().toString(36).slice(2, 10) + Date.now().toString(36);

const state = {
  strokes: [], current: null, annotations: [], questions: [], card: null,
  transcript: '', interim: '', lastSpeech: 0, muted: false, analyzing: false,
  ghostVisible: true, arrowMode: false, speaking: false, replaying: false, events: [],
  strokeSeq: 0, utterances: [], speechStart: 0, lastAnchorAt: 0, micBlocked: false, micWanted: false,
  forceAfterAbort: false, tool: 'pen',
};

function log(type, data = {}) {
  const event = { t: new Date().toISOString(), type, ...data };
  state.events.push(event);
  try { localStorage.setItem('intentCanvasEvents', JSON.stringify(state.events)); } catch (e) { /* storage may be full */ }
  fetch('/api/session', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id: sessionId, event }),
  }).catch(() => {});
}

/* ---------- canvas ---------- */
function resize() {
  const r = ink.parentElement.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  for (const c of [ink, ghost]) {
    c.width = Math.max(1, Math.round(r.width * dpr));
    c.height = Math.max(1, Math.round(r.height * dpr));
  }
  ictx.setTransform(dpr, 0, 0, dpr, 0, 0);
  gctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  redrawInk(); drawGhost();
}
window.addEventListener('resize', resize);

function pt(e) {
  const r = ink.getBoundingClientRect();
  return [e.clientX - r.left, e.clientY - r.top];
}

function strokePath(ctx, s) {
  ctx.strokeStyle = s.color; ctx.lineWidth = s.width;
  ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  ctx.beginPath();
  s.points.forEach(([x, y], i) => i ? ctx.lineTo(x, y) : ctx.moveTo(x, y));
  ctx.stroke();
}

function redrawInk() {
  const r = ink.getBoundingClientRect();
  ictx.clearRect(0, 0, r.width, r.height);
  state.strokes.forEach((s) => strokePath(ictx, s));
}

let penActive = 0;
let erasing = false, erasedCount = 0;

function distToSegment(px, py, ax, ay, bx, by) {
  const dx = bx - ax, dy = by - ay;
  const len2 = dx * dx + dy * dy;
  let t = len2 ? ((px - ax) * dx + (py - ay) * dy) / len2 : 0;
  t = Math.max(0, Math.min(1, t));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}
function strokeHits(s, x, y, r) {
  const reach = r + (s.width || 3) / 2;
  if (s.points.length === 1) return Math.hypot(s.points[0][0] - x, s.points[0][1] - y) <= reach;
  for (let i = 1; i < s.points.length; i++) {
    const [ax, ay] = s.points[i - 1], [bx, by] = s.points[i];
    if (distToSegment(x, y, ax, ay, bx, by) <= reach) return true;
  }
  return false;
}
function eraseAt([x, y]) {
  const before = state.strokes.length;
  state.strokes = state.strokes.filter((s) => !strokeHits(s, x, y, 14));
  const removed = before - state.strokes.length;
  if (removed) { erasedCount += removed; redrawInk(); }
}

ink.addEventListener('pointerdown', (e) => {
  clearTimeout(timer);
  if (state.tool === 'eraser') {
    erasing = true; erasedCount = 0;
    try { ink.setPointerCapture(e.pointerId); } catch (err) { /* older browsers */ }
    eraseAt(pt(e));
    return;
  }
  if (e.pointerType === 'touch' && now() - penActive < 700) return;
  if (e.pointerType === 'pen') penActive = now();
  try { ink.setPointerCapture(e.pointerId); } catch (err) { /* older browsers */ }
  state.current = {
    points: [pt(e)],
    color: state.arrowMode ? '#d0664f' : '#1f1f1f',
    width: state.arrowMode ? 2.5 : 3,
    startedAt: now(),
  };
  $('hint').style.display = 'none';
});

ink.addEventListener('pointermove', (e) => {
  if (erasing) { eraseAt(pt(e)); return; }
  if (!state.current) return;
  if (e.pointerType === 'touch' && now() - penActive < 700) return;
  const p = pt(e);
  const prev = state.current.points[state.current.points.length - 1];
  if (Math.hypot(p[0] - prev[0], p[1] - prev[1]) < 1.2) return;
  state.current.points.push(p);
  ictx.strokeStyle = state.current.color;
  ictx.lineWidth = state.current.width;
  ictx.lineCap = 'round'; ictx.lineJoin = 'round';
  ictx.beginPath(); ictx.moveTo(prev[0], prev[1]); ictx.lineTo(p[0], p[1]); ictx.stroke();
});

function endStroke() {
  if (erasing) {
    erasing = false;
    if (erasedCount) log('erase', { count: erasedCount });
    return;
  }
  if (!state.current) return;
  const s = state.current;
  state.current = null;
  if (s.points.length < 2) return;
  state.strokes.push(s);
  s.id = ++state.strokeSeq;
  s.endedAt = now();
  log('stroke', { id: s.id, points: s.points, color: s.color, width: s.width, startedAt: s.startedAt, endedAt: s.endedAt });
  scheduleAnalysis();
}
ink.addEventListener('pointerup', endStroke);
ink.addEventListener('pointercancel', () => { state.current = null; erasing = false; });

/* ---------- AI ghost layer ---------- */
function arrow(ctx, x1, y1, x2, y2) {
  ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
  const ang = Math.atan2(y2 - y1, x2 - x1), L = 10;
  ctx.beginPath();
  ctx.moveTo(x2, y2);
  ctx.lineTo(x2 - L * Math.cos(ang - 0.4), y2 - L * Math.sin(ang - 0.4));
  ctx.lineTo(x2 - L * Math.cos(ang + 0.4), y2 - L * Math.sin(ang + 0.4));
  ctx.closePath(); ctx.fillStyle = ctx.strokeStyle; ctx.fill();
}

function drawGhost() {
  const r = ghost.getBoundingClientRect();
  gctx.clearRect(0, 0, r.width, r.height);
  if (!state.ghostVisible) return;
  gctx.font = '13px "Segoe UI", sans-serif';
  state.annotations.forEach((a) => {
    if (!Array.isArray(a.bbox) || a.bbox.length !== 4) return;
    const [x, y, w, h] = a.bbox.map((v) => (v <= 1 ? v : v / 1000));
    const bx = x * r.width, by = y * r.height, bw = w * r.width, bh = h * r.height;
    gctx.save();
    gctx.lineWidth = 1.5;
    gctx.strokeStyle = a.kind === 'question' ? '#c27c00' : '#2f7d5a';
    gctx.setLineDash(a.kind === 'question' ? [5, 4] : []);
    gctx.strokeRect(bx, by, bw, bh);
    gctx.setLineDash([]);
    if (a.kind === 'arrow' && Array.isArray(a.points_to)) {
      arrow(gctx, a.points_to[0] * r.width, a.points_to[1] * r.height, bx + bw / 2, by + bh / 2);
    }
    const label = a.text || (a.kind === 'arrow' ? 'this' : '');
    if (label) {
      const tw = gctx.measureText(label).width;
      gctx.fillStyle = 'rgba(255,255,255,.94)';
      gctx.fillRect(bx, Math.max(0, by - 20), tw + 10, 18);
      gctx.fillStyle = '#1f1f1f';
      gctx.fillText(label, bx + 5, Math.max(12, by - 6));
    }
    gctx.restore();
  });
}

/* ---------- voice ---------- */
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
function makeRecognition() {
  if (!SR) return null;
  const r = new SR();
  r.continuous = true;
  r.interimResults = true;
  r.lang = 'en-US';
  r.onresult = (e) => {
    const at = now();
    if (!state.speechStart) state.speechStart = at;
    let interim = '';
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const t = e.results[i][0].transcript;
      if (e.results[i].isFinal) {
        const finalText = t.trim();
        state.transcript += (state.transcript ? ' ' : '') + finalText;
        state.utterances.push({ text: finalText, start: state.speechStart || at, end: at });
        state.speechStart = 0;
        log('transcript', { text: state.transcript });
        maybeVoiceCommand(finalText);
      } else {
        interim += t;
      }
    }
    state.interim = interim;
    state.lastSpeech = at;
    renderTranscript(interim);
  };
  r.onend = () => {
    // A recognition session ends periodically (and on Android after a final result).
    // Keep whatever was still interim, then start a fresh session so speech doesn't just stop.
    if (state.interim.trim()) {
      const pending = state.interim.trim();
      state.transcript += (state.transcript ? ' ' : '') + pending;
      state.utterances.push({ text: pending, start: state.lastSpeech || now(), end: now() });
      state.interim = '';
      renderTranscript();
      log('transcript_flush', { text: state.transcript });
    }
    log('mic_end', { wanted: state.micWanted, speaking: state.speaking, blocked: state.micBlocked });
    if (state.micWanted && !state.speaking && !state.micBlocked) {
      setTimeout(() => {
        if (state.micWanted && !state.speaking && !state.micBlocked) {
          rec = makeRecognition();
          try { rec.start(); } catch (e) { /* already started */ }
        }
      }, 300);
    } else if (!state.micWanted) {
      setMic(false);
    }
  };
  r.onstart = () => { state.micBlocked = false; if (state.micWanted) setMic(true); };
  r.onerror = (e) => {
    if (['not-allowed', 'service-not-allowed', 'audio-capture'].includes(e.error)) {
      state.micBlocked = true;
      state.micWanted = false;
      setMic(false);
      $('micState').textContent = 'Mic blocked';
    }
  };
  return r;
}
let rec = makeRecognition();

function maybeVoiceCommand(text) {
  const t = text.toLowerCase().replace(/[^a-z ]/g, ' ').replace(/\s+/g, ' ').trim();
  if ($('card').classList.contains('hidden')) {
    if (/^(done|finish|finished|make the card|thats it|that s it)$/.test(t)) {
      log('voice_command', { command: 'finish' }); finishCard();
    }
    return;
  }
  if (/^(approve|approved|dispatch|send it|go ahead|looks good)$/.test(t)) {
    log('voice_command', { command: 'approve' }); $('approve').click();
  } else if (/^(discard|cancel|reject)$/.test(t)) {
    log('voice_command', { command: 'discard' }); $('discard').click();
  }
}

function startMic() {
  if (!rec || state.micWanted) return;
  state.micWanted = true;
  state.micBlocked = false;
  $('micState').textContent = 'Mic starting';
  try { rec.start(); } catch (e) { /* already started */ }
}
function stopMic() {
  state.micWanted = false;
  try { rec && rec.stop(); } catch (e) { /* already stopped */ }
  setMic(false);
}
function setMic(on) {
  $('micState').textContent = on ? 'Mic on' : 'Mic off';
  $('mute').classList.toggle('on', on);
}
function toggleMic() { state.micWanted ? stopMic() : startMic(); }

function renderTranscript(interim = '') {
  const el = $('transcript');
  if (document.activeElement === el) return;  // don't overwrite while the user edits
  el.value = state.transcript + (interim ? ' ' + interim : '');
  el.scrollTop = el.scrollHeight;
}

let speakWatchdog = null;
function speak(text) {
  if (!text || !window.speechSynthesis) return;
  state.speaking = true;
  try { rec && rec.stop(); } catch (e) { /* ignore */ }
  clearTimeout(speakWatchdog);
  speakWatchdog = setTimeout(() => {
    if (!state.speaking) return;
    state.speaking = false;
    log('tts_watchdog', {});
    if (state.micWanted && rec) { try { rec.start(); } catch (e) { /* ignore */ } }
  }, Math.min(30000, 3000 + text.length * 100));
  const u = new SpeechSynthesisUtterance(text);
  u.lang = 'en-US'; u.rate = 1;
  u.onend = () => {
    clearTimeout(speakWatchdog);
    state.speaking = false;
    if (state.micWanted && rec) { try { rec.start(); } catch (e) { /* ignore */ } }
  };
  window.speechSynthesis.cancel();
  window.speechSynthesis.speak(u);
}

/* ---------- analysis ---------- */
let timer = null;
function scheduleAnalysis() {
  clearTimeout(timer);
  timer = setTimeout(() => {
    if (now() - state.lastSpeech < 1500) { scheduleAnalysis(); return; }
    if (state.strokes.length || state.transcript.trim()) analyze();
  }, 2000);
}

function setAnalyze(label) { $('analyzeState').textContent = label; }

function strokeBox(s) {
  const r = ink.getBoundingClientRect();
  const xs = s.points.map((p) => p[0]), ys = s.points.map((p) => p[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  return [x / r.width, y / r.height, (Math.max(...xs) - x) / r.width, (Math.max(...ys) - y) / r.height];
}
function unionBox(boxes) {
  const x = Math.min(...boxes.map((b) => b[0])), y = Math.min(...boxes.map((b) => b[1]));
  const x2 = Math.max(...boxes.map((b) => b[0] + b[2])), y2 = Math.max(...boxes.map((b) => b[1] + b[3]));
  return [x, y, x2 - x, y2 - y];
}
function buildAnchors() {
  const utterances = state.utterances.filter((u) => u.end > state.lastAnchorAt);
  const strokes = state.strokes.filter((s) => s.id && (s.endedAt || now()) > state.lastAnchorAt);
  return utterances.map((u) => {
    const hit = strokes.filter((s) => s.startedAt <= u.end && (s.endedAt || now()) >= u.start);
    return hit.length
      ? { text: u.text, strokes: hit.map((s) => s.id), bbox: unionBox(hit.map(strokeBox)), bbox_space: 'normalized' }
      : { text: u.text, strokes: [], bbox: null };
  });
}

let activeController = null;
let requestSeq = 0;

async function analyze(extra = {}) {
  if (state.analyzing) {
    setAnalyze('busy');
    return;
  }
  if (!state.strokes.length && !state.transcript.trim() && !extra.correction) return;
  const seq = ++requestSeq;
  state.analyzing = true;
  $('analyze').disabled = true;
  setAnalyze('thinking');
  log('analyze', { correction: !!extra.correction, forceCard: !!extra.forceCard });
  const controller = new AbortController();
  activeController = controller;
  let wasAborted = false;
  const abortTimer = setTimeout(() => controller.abort(), 150000);
  try {
    const res = await fetch('/api/analyze', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, signal: controller.signal,
      body: JSON.stringify({
        image: ink.toDataURL('image/png'),
        transcript: state.transcript,
        annotations: state.annotations,
        card: state.card,
        anchors: buildAnchors(),
        ...extra,
      }),
    });
    let data;
    try { data = await res.json(); } catch (e) { throw new Error('The server replied ' + res.status + ' ' + res.statusText); }
    if (seq !== requestSeq) return;  // a newer request replaced this one
    if (!res.ok || data.error) {
      const message = data.error || ('HTTP ' + res.status);
      showError(message); log('error', { message }); return;
    }
    if (Array.isArray(data.annotations)) { state.annotations = cleanAnnotations(data.annotations); drawGhost(); }
    const questions = Array.isArray(data.questions) ? data.questions.filter((q) => typeof q === 'string').slice(0, 2) : [];
    if (questions.length) {
      state.questions = questions;
      renderQuestions();
      speak(questions.join(' '));
    }
    if (data.card) showCard(data.card, data.confidence);
    setAnalyze(data.done ? 'card ready' : 'idle');
    state.lastAnchorAt = now();
    log('analyzed', { annotations: state.annotations, questions: state.questions, done: !!data.done });
  } catch (e) {
    if (seq !== requestSeq) return;
    wasAborted = e.name === 'AbortError';
    if (!state.forceAfterAbort) {
      const message = wasAborted ? 'The model took too long. Try again, or press Finish card.'
        : (e instanceof TypeError ? 'Could not reach the server. Is it still running?' : String(e));
      showError(message);
      log('error', { message });
    }
  } finally {
    clearTimeout(abortTimer);
    if (seq === requestSeq) {
      state.analyzing = false;
      activeController = null;
      $('analyze').disabled = false;
      const force = state.forceAfterAbort;
      state.forceAfterAbort = false;
      if (force && wasAborted) finishCard();
    }
  }
}

function finishCard() {
  if (state.forceAfterAbort) return;  // already queued
  if (state.analyzing) {
    state.forceAfterAbort = true;
    setAnalyze('forcing');
    if (activeController) activeController.abort();
    return;
  }
  $('finish').disabled = true;
  $('finish').textContent = 'Finishing…';
  analyze({ forceCard: true }).finally(() => {
    $('finish').disabled = false;
    $('finish').textContent = 'Finish card';
  });
}

function showError(text) {
  setAnalyze('error');
  const box = $('questions');
  box.replaceChildren();
  const el = document.createElement('div');
  el.className = 'question';
  el.textContent = '⚠ ' + text;
  box.appendChild(el);
}

function cleanAnnotations(list) {
  return list
    .filter((a) => a && typeof a === 'object' && Array.isArray(a.bbox) && a.bbox.length === 4
      && a.bbox.every((v) => Number.isFinite(Number(v))))
    .map((a) => {
      const out = { ...a, bbox: a.bbox.map((v) => Math.max(0, Math.min(1, Number(v)))) };
      if (Array.isArray(a.points_to) && a.points_to.length === 2
          && a.points_to.every((v) => Number.isFinite(Number(v)))) {
        out.points_to = a.points_to.map((v) => Math.max(0, Math.min(1, Number(v))));
      } else {
        delete out.points_to;
      }
      if (!['label', 'arrow', 'question'].includes(out.kind)) out.kind = 'label';
      out.text = String(out.text || '').slice(0, 120);
      return out;
    });
}

let correctionTimer = null, pendingCorrection = null;
function scheduleCorrection() {
  clearTimeout(correctionTimer);
  correctionTimer = setTimeout(() => {
    if (now() - state.lastSpeech < 1200) { scheduleCorrection(); return; }
    if (!pendingCorrection) return;
    const { tip, snapshot } = pendingCorrection;
    pendingCorrection = null;
    correctAt(tip, state.transcript.slice(snapshot).trim());
  }, 1500);
}

function correctAt([x, y], correctionText) {
  const r = ink.getBoundingClientRect();
  const size = Math.max(1, Math.min(220, Math.floor(r.width), Math.floor(r.height)));
  const cx = Math.max(0, Math.min(r.width - size, x - size / 2));
  const cy = Math.max(0, Math.min(r.height - size, y - size / 2));
  const dpr = window.devicePixelRatio || 1;
  const crop = document.createElement('canvas');
  crop.width = size; crop.height = size;
  crop.getContext('2d').drawImage(ink, cx * dpr, cy * dpr, size * dpr, size * dpr, 0, 0, size, size);
  analyze({
    image: crop.toDataURL('image/png'),
    correction: true,
    correctionText,
    arrowTip: [x / r.width, y / r.height],
  });
}

function renderQuestions() {
  const box = $('questions');
  box.replaceChildren();
  state.questions.forEach((q) => {
    const el = document.createElement('div');
    el.className = 'question'; el.textContent = q; box.appendChild(el);
  });
}

/* ---------- intent card ---------- */
function showCard(card, confidence) {
  state.card = card;
  $('card').classList.remove('hidden');
  $('confidence').textContent = confidence != null ? Math.round(confidence * 100) + '%' : '';
  $('cardPurpose').value = card.purpose || '';
  $('cardRegions').value = (card.regions || []).map((r) => r.name + ': ' + r.role).join('\n');
  $('cardConstraints').value = (card.constraints || []).join('\n');
  $('cardDeliverable').value = card.deliverable || '';
  $('cardAcceptance').value = (card.acceptance || []).join('\n');
  $('approve').disabled = false;
  $('approve').textContent = 'Approve & dispatch';
  if (!state.replaying) log('card', { card, confidence });
}

function currentCard() {
  return {
    purpose: $('cardPurpose').value,
    regions: $('cardRegions').value.split('\n').filter(Boolean).map((l) => {
      const [name, ...rest] = l.split(':');
      return { name: name.trim(), role: rest.join(':').trim() };
    }),
    constraints: $('cardConstraints').value.split('\n').filter(Boolean),
    deliverable: $('cardDeliverable').value,
    acceptance: $('cardAcceptance').value.split('\n').filter(Boolean),
  };
}

/* ---------- pen signature on the card ---------- */
function ptCard(e) {
  const r = $('card').getBoundingClientRect();
  return [e.clientX - r.left, e.clientY - r.top];
}
let sign = null;
$('card').addEventListener('pointerdown', (e) => {
  if (e.pointerType !== 'pen' || e.target.closest('input,textarea,button')) return;
  sign = [ptCard(e)];
});
$('card').addEventListener('pointermove', (e) => {
  if (!sign || e.pointerType !== 'pen') return;
  sign.push(ptCard(e));
});
$('card').addEventListener('pointerup', (e) => {
  if (!sign) return;
  if (e.pointerType === 'pen') sign.push(ptCard(e));
  const points = sign;
  sign = null;
  if (looksLikeCheck(points)) { log('pen_sign', { points: points.length }); $('approve').click(); }
});
function looksLikeCheck(pts) {
  if (pts.length < 5) return false;
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const w = Math.max(...xs) - Math.min(...xs), h = Math.max(...ys) - Math.min(...ys);
  if (w < 40 || h < 15) return false;
  const lowIndex = ys.indexOf(Math.max(...ys));
  if (lowIndex < pts.length * 0.15 || lowIndex > pts.length * 0.75) return false;
  const first = pts[0], low = pts[lowIndex], last = pts[pts.length - 1];
  return low[0] > first[0] && last[0] > low[0] && last[1] < low[1];
}

/* ---------- replay ---------- */
async function replay() {
  const res = await fetch('/api/session/' + sessionId);
  if (!res.ok) { setAnalyze('no session'); return; }
  const { events = [] } = await res.json();
  state.replaying = true;
  state.strokes = []; state.annotations = []; state.questions = []; state.card = null;
  $('card').classList.add('hidden');
  redrawInk(); drawGhost(); renderQuestions(); renderTranscript();
  for (const ev of events) {
    if (ev.type === 'stroke' && Array.isArray(ev.points)) {
      state.strokes.push({ points: ev.points, color: ev.color || '#1f1f1f', width: ev.width || 3 });
      redrawInk();
      await new Promise((resolve) => setTimeout(resolve, 45));
    } else if (ev.type === 'transcript') {
      state.transcript = ev.text || ''; renderTranscript();
    } else if (ev.type === 'analyzed') {
      state.annotations = ev.annotations || []; state.questions = ev.questions || [];
      drawGhost(); renderQuestions();
    } else if (ev.type === 'card') {
      showCard(ev.card, ev.confidence);
    }
  }
  state.replaying = false;
  setAnalyze('replayed');
}

/* ---------- controls ---------- */
function setTool(tool) {
  state.tool = tool;
  $('penTool').classList.toggle('active', tool === 'pen');
  $('eraserTool').classList.toggle('active', tool === 'eraser');
  ink.style.cursor = tool === 'eraser' ? 'cell' : 'crosshair';
}
$('penTool').onclick = () => setTool('pen');
$('eraserTool').onclick = () => setTool('eraser');

function setPanel(open) {
  $('panel').classList.toggle('collapsed', !open);
  $('panelToggle').setAttribute('aria-expanded', String(open));
}
$('panelToggle').onclick = () => setPanel($('panel').classList.contains('collapsed'));
$('panelClose').onclick = () => setPanel(false);

function setArrowMode(on) {
  state.arrowMode = on;
}

$('undo').onclick = () => { state.strokes.pop(); log('undo'); redrawInk(); };
$('clear').onclick = () => {
  state.strokes = []; state.annotations = []; state.questions = []; state.card = null;
  state.transcript = ''; renderTranscript(); renderQuestions();
  $('card').classList.add('hidden'); redrawInk(); drawGhost(); log('clear');
};
$('mute').onclick = () => toggleMic();
$('analyze').onclick = () => analyze();
$('finish').onclick = () => finishCard();
$('transcript').addEventListener('input', (e) => {
  state.transcript = e.target.value;
  state.interim = '';
});
$('discard').onclick = () => { $('card').classList.add('hidden'); state.card = null; log('discard'); };
let dispatching = false;
$('approve').onclick = async () => {
  if (dispatching) return;
  dispatching = true;
  $('approve').disabled = true;
  const card = currentCard();
  try {
    const res = await fetch('/api/dispatch', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ card, image: ink.toDataURL('image/png'), transcript: state.transcript, session_id: sessionId, repo: $('target').value }),
    });
    const data = await res.json().catch(() => ({}));
    const ok = res.ok && data.ok;
    $('approve').textContent = ok ? 'Dispatched ✓' : 'Dispatch failed';
    $('approve').disabled = ok;
    if (!ok) $('taskState').textContent = data.error || ('The server replied ' + res.status);
    log('dispatch', { ok, id: data.id || null, task_id: data.task_id || null });
    if (!ok) return;
    if (data.task_id) {
      $('taskState').textContent = 'Task ' + data.task_id + ' · dispatched, waiting for the worker…';
      $('discard').textContent = 'Close';
      pollTask(data.task_id);
    }
  } catch (e) {
    $('approve').textContent = 'Dispatch failed';
    $('approve').disabled = false;
    $('taskState').textContent = String(e);
    log('error', { message: String(e) });
  } finally {
    dispatching = false;
  }
};

function pollTask(taskId) {
  const el = $('taskState');
  let tries = 0;
  const tick = async () => {
    tries += 1;
    try {
      const res = await fetch('/api/task/' + encodeURIComponent(taskId));
      const data = await res.json();
      if (data.error) { el.textContent = 'Task ' + taskId + ': ' + data.error; return; }
      el.textContent = 'Task ' + taskId + ' · ' + (data.status || '?') +
        (data.run_summary ? '\n' + data.run_summary : data.latest_summary ? '\n' + data.latest_summary : '');
      if (!['done', 'blocked', 'archived'].includes(data.status)) {
        if (tries < 60) setTimeout(tick, 5000);
        else el.textContent += '\n(still running; check the task on the board)';
      }
    } catch (e) {
      if (tries < 60) setTimeout(tick, 5000);
    }
  };
  tick();
}

/* ---------- target picker ---------- */
async function loadTargets() {
  try {
    const res = await fetch('/api/repos');
    const data = await res.json();
    const select = $('target');
    select.replaceChildren();
    for (const repo of data.repos || []) select.add(new Option(repo.name, repo.name));
    select.add(new Option('+ New project…', '__new__'));
    if ([...select.options].some((o) => o.value === 'intent-canvas')) select.value = 'intent-canvas';
  } catch (e) { /* an empty select falls back to the server's default project */ }
}
$('target').onchange = () => {
  if ($('target').value !== '__new__') return;
  const name = prompt('New project name (letters, numbers, dashes):');
  if (!name) { $('target').value = $('target').options[0]?.value || ''; return; }
  const option = new Option(name + ' (new)', 'new:' + name);
  $('target').add(option);
  $('target').value = option.value;
};

/* ---------- test hook ---------- */
window.__test = {
  addStroke(points) { state.strokes.push({ points, color: '#1f1f1f', width: 3 }); redrawInk(); },
  setTranscript(t) { state.transcript = t; renderTranscript(); },
  analyze,
  voiceCommand: (text) => maybeVoiceCommand(text),
  replay,
  utterance: (text) => state.utterances.push({ text, start: now() - 500, end: now() }),
  anchors: () => buildAnchors(),
  strokeCount: () => state.strokes.length,
  tool: () => state.tool,
  setTool,
  state: () => ({
    sessionId, strokes: state.strokes.length, annotations: state.annotations,
    questions: state.questions, card: state.card, transcript: state.transcript,
  }),
  clear() { $('clear').click(); },
};

resize();
drawGhost();
setMic(false);
loadTargets();
