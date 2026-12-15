"use strict";
// ================= helpers =================
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x) => (x * 100).toFixed(1) + "%";

async function api(path, opts = {}) {
  const res = await fetch(path, opts);
  let body = null;
  try { body = await res.json(); } catch (_) { /* no body */ }
  if (!res.ok) throw new Error((body && body.detail) || `Request failed (${res.status})`);
  return body;
}

function timeAgo(ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 10) return "just now";
  if (s < 60) return `${Math.floor(s)} sec ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(ts * 1000).toLocaleDateString();
}

let SOUNDS = {}; // key -> {name, color, threshold, custom}

async function loadStatus() {
  const st = await api("/api/status");
  SOUNDS = {};
  st.sounds.forEach((s) => (SOUNDS[s.key] = s));
  renderChips();
}

function renderChips() {
  $("#soundChips").innerHTML = Object.entries(SOUNDS).map(([k, s]) =>
    `<span class="chip" style="color:${s.color}" data-key="${esc(k)}" title="Threshold ${s.threshold}">
       ${iconFor(s.custom ? "custom" : k, s.color)}<span style="color:var(--ink)">${esc(s.name)}</span>
       <span class="meter" style="width:0"></span></span>`).join("");
}

// ================= navigation =================
function showView(name) {
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("hidden", v.id !== "view-" + name));
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  if (name === "history") loadHistory();
  if (name === "custom") loadCustom();
  window.scrollTo({ top: 0 });
}
document.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => showView(b.dataset.view)));
document.querySelectorAll("[data-goto]").forEach((b) => b.addEventListener("click", () => showView(b.dataset.goto)));

// ================= microphone =================
// Browser "helpers" (noise suppression, echo cancellation, auto gain) change the
// sound and hurt recognition, so we turn them all off.
const MIC_CONSTRAINTS = {
  audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 },
};

async function openMic(onChunk) {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    throw new Error("This browser can't use the microphone here. Use Chrome/Edge/Firefox on http://localhost:8000.");
  }
  const stream = await navigator.mediaDevices.getUserMedia(MIC_CONSTRAINTS);
  let ctx, source;
  try {
    // Ask for 16 kHz directly (Chrome, Edge, Safari). The server resamples otherwise.
    ctx = new AudioContext({ sampleRate: 16000 });
    source = ctx.createMediaStreamSource(stream);
  } catch (_) {
    if (ctx) ctx.close();
    ctx = new AudioContext(); // e.g. Firefox: use the device rate
    source = ctx.createMediaStreamSource(stream);
  }
  await ctx.audioWorklet.addModule("/static/capture-worklet.js");
  const node = new AudioWorkletNode(ctx, "capture-processor", { numberOfInputs: 1, numberOfOutputs: 0, channelCount: 1, channelCountMode: "explicit" });
  node.port.onmessage = (e) => onChunk(e.data);
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 1024;
  source.connect(node);
  source.connect(analyser);
  if (ctx.state === "suspended") await ctx.resume();
  const settings = stream.getAudioTracks()[0].getSettings();
  return {
    ctx, stream, analyser, sampleRate: ctx.sampleRate, settings,
    close() { node.port.onmessage = null; stream.getTracks().forEach((t) => t.stop()); ctx.close(); },
  };
}

function micWarnings(settings) {
  const on = ["echoCancellation", "noiseSuppression", "autoGainControl"].filter((k) => settings[k] === true);
  return on.length ? `Note: your browser kept ${on.join(", ")} on; accuracy may be lower.` : "";
}

// ================= live listening =================
// ================= one clear sequence =================
// The big card always shows ONE source at a time:
//   mode "idle": not listening, no file shown
//   mode "live": microphone on  -> starting it closes any old file result and starts a new session
//   mode "file": not listening and a file was just analysed
// Uploading a file WHILE listening shows the result in the file panel only; the card stays live.
const ui = { mode: "idle" };
const live = { mic: null, ws: null, on: false, wakeLock: null, raf: 0, retry: 0 };
// Events of the current (or last) listening session, by id
const session = { events: new Map(), started: null, ended: null };

function setStatus(text, cls) {
  $("#statusText").textContent = text;
  $("#statusPill").className = "status-pill " + (cls || "");
}

function fmtTime(ts) { return new Date(ts * 1000).toLocaleTimeString(); }
function fmtDur(s) {
  s = Math.max(0, Math.round(s));
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}

// ---------- the big right-hand card ----------
let alertCardUntil = 0;
function setCard({ kicker = "", title, pill = "", time = "", icon = "quiet", color = "#8b6cf0", active = false }) {
  const card = $("#alertCard");
  card.classList.toggle("active", active);
  card.classList.toggle("idle", !active);
  card.style.setProperty("--acol", color);
  $("#alertCardIcon").innerHTML = iconFor(icon, color);
  $("#alertCardKicker").textContent = kicker;
  $("#alertCardTitle").textContent = title;
  $("#alertCardConf").textContent = pill;
  $("#alertCardTime").textContent = time;
}
function cardIdle() {
  alertCardUntil = 0;
  if (ui.mode === "live") setCard({ title: "All quiet", pill: "Listening…", kicker: "Microphone" });
  else setCard({ title: "Not listening", pill: "Tap the microphone to start" });
}

async function startListening() {
  $("#micError").textContent = "";
  try {
    live.mic = await openMic((buf) => {
      if (live.ws && live.ws.readyState === 1) live.ws.send(buf.buffer);
    });
  } catch (e) {
    $("#micError").textContent = "Microphone error: " + (e.message || e.name);
    return;
  }
  // New session: clear everything that belonged to the previous one or to a file.
  closeFileResult();
  hideOverlay();
  ui.mode = "live";
  session.events.clear(); session.started = new Date(); session.ended = null;
  renderSession();
  resetHearing();
  cardIdle();
  live.on = true;
  connectSocket();
  $("#micBtn").classList.add("on");
  $("#micBtn").setAttribute("aria-pressed", "true");
  $("#micBtn").setAttribute("aria-label", "Stop listening");
  $("#listenTitle").textContent = "Listening for important sounds…";
  $("#listenSub").textContent = "Speak, ring or make a sound near your mic. Tap the mic to stop.";
  $("#micError").textContent = micWarnings(live.mic.settings);
  drawWave();
  try { live.wakeLock = await navigator.wakeLock.request("screen"); } catch (_) { /* optional */ }
  if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
}

function connectSocket() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/listen`);
  ws.binaryType = "arraybuffer";
  live.ws = ws;
  setStatus("Connecting…", "warn");
  ws.onopen = () => ws.send(JSON.stringify({ sampleRate: live.mic.sampleRate }));
  ws.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.type === "started") { setStatus("Listening…", "on"); live.retry = 0; }
    else if (msg.type === "window") onWindow(msg);
    else if (msg.type === "error") $("#micError").textContent = msg.message;
  };
  ws.onclose = () => {
    if (!live.on) return;
    setStatus("Reconnecting…", "warn");
    live.retry = Math.min(live.retry + 1, 5);
    setTimeout(() => live.on && connectSocket(), 1000 * live.retry);
  };
}

function stopListening() {
  live.on = false;
  if (live.ws) live.ws.close();   // the server closes and saves the open events
  if (live.mic) live.mic.close();
  live.ws = live.mic = null;
  cancelAnimationFrame(live.raf);
  if (live.wakeLock) live.wakeLock.release().catch(() => {});
  live.wakeLock = null;
  $("#micBtn").classList.remove("on");
  $("#micBtn").setAttribute("aria-pressed", "false");
  $("#micBtn").setAttribute("aria-label", "Start listening");
  $("#listenTitle").textContent = "Tap the microphone to start listening";
  $("#listenSub").textContent = "Keep this page open. Alerts appear on screen — no sound needed.";
  ui.mode = "idle";
  session.ended = new Date();
  session.events.forEach((ev) => (ev.open = false));
  renderSession();
  resetHearing();
  cardIdle();
  setStatus("Not listening", "");
  document.querySelectorAll(".chip .meter").forEach((m) => (m.style.width = "0"));
  drawIdleWave();
  setTimeout(refreshRecent, 800);
}

$("#micBtn").addEventListener("click", () => (live.on ? stopListening() : startListening()));

function onWindow(msg) {
  if (ui.mode !== "live") return;
  for (const [k, v] of Object.entries(msg.scores)) {
    const s = SOUNDS[k];
    const m = document.querySelector(`.chip[data-key="${CSS.escape(k)}"] .meter`);
    if (s && m) m.style.width = Math.min(100, (v / s.threshold) * 100) + "%";
  }
  updateHearing(msg.top || [], msg.level);
  if (msg.events && msg.events.length) {
    msg.events.forEach((c) => session.events.set(c.event.id, c.event));
    renderSession();
  }
  msg.alerts.forEach((a) => showAlert(a, "live"));
}

// ---------- "Now hearing": what YAMNet hears right now (any of 521 sounds) ----------
// Average over the last 4 windows (~1 s) so the label doesn't flicker.
const hear = { hist: [] };
const ALERT_LABELS = new Set(["Doorbell", "Ding-dong", "Knock", "Baby cry, infant cry", "Smoke detector, smoke alarm",
  "Fire alarm", "Siren", "Civil defense siren", "Police car (siren)", "Ambulance (siren)", "Fire engine, fire truck (siren)"]);
const QUIET_LEVEL = 0.003; // about -50 dBFS, same as the server

function updateHearing(top, level) {
  hear.hist.push(level !== undefined && level < QUIET_LEVEL ? {} : Object.fromEntries(top));
  if (hear.hist.length > 4) hear.hist.shift();
  const avg = {};
  hear.hist.forEach((h) => Object.entries(h).forEach(([l, v]) => (avg[l] = (avg[l] || 0) + v / hear.hist.length)));
  const ranked = Object.entries(avg).sort((a, b) => b[1] - a[1]).slice(0, 3);
  $("#nhBars").innerHTML = ranked.length && ranked[0][1] >= 0.15 ? ranked.map(([l, v], i) =>
    `<li class="${i ? "" : "first"}"><span class="nh-l">${esc(l)}</span><span class="g-bar"><span style="width:${Math.round(v * 100)}%"></span></span><span class="nh-p">${Math.round(v * 100)}%</span></li>`).join("")
    : `<li class="muted">Nothing clear (quiet or background noise)</li>`;
  if (Date.now() < alertCardUntil) return;   // an alert is on the card
  const best = ranked.length && ranked[0][1] >= 0.35 ? ranked[0] : null;
  if (best) {
    const [label, score] = best;
    setCard({ kicker: "Microphone · sounds like", title: label,
      pill: ALERT_LABELS.has(label) ? `${Math.round(score * 100)}% · checking…` : `${Math.round(score * 100)}% · not an alert sound` });
  } else cardIdle();
}

function resetHearing() {
  hear.hist = [];
  $("#nhBars").innerHTML = live.on ? `<li class="muted">Listening…</li>`
    : `<li class="muted small">Start listening to see what the microphone hears.</li>`;
}

// ---------- session events (grouped, with duration and count) ----------
function eventRow(ev, offsets) {
  const icon = ev.kind === "alert" ? iconFor(ev.custom ? "custom" : ev.key, ev.color) : `<span class="ev-dot"></span>`;
  const when = offsets
    ? `${ev.start.toFixed(1)}–${ev.end.toFixed(1)} s`
    : `${fmtTime(ev.start_time)}${ev.open ? "" : " – " + fmtTime(ev.end_time)}`;
  const count = ev.occurrences > 1 ? `<span class="ev-count">×${ev.occurrences}</span>` : "";
  const live_ = ev.open ? `<span class="badge live-badge">ongoing</span>` : "";
  return `<li class="ev ${ev.kind}" style="--c:${ev.color || "#7C6FA8"}">
    <span class="ev-ico">${icon}</span>
    <span class="ev-main"><span class="ev-name">${esc(ev.name)} ${count} ${live_}</span>
      <span class="ev-sum">${esc(ev.summary || "")}</span></span>
    <span class="ev-when">${when}<br><span class="muted">${fmtDur(ev.duration)}</span></span></li>`;
}

function renderSession() {
  const evs = [...session.events.values()].sort((a, b) => (b.open - a.open) || (b.start - a.start));
  const title = !session.started ? "Session events"
    : session.ended ? `Last session (${session.started.toLocaleTimeString()} – ${session.ended.toLocaleTimeString()})`
    : `This session (since ${session.started.toLocaleTimeString()})`;
  $("#sessionTitle").textContent = title;
  $("#sessionList").innerHTML = evs.length
    ? evs.slice(0, 8).map((e) => eventRow(e)).join("") + (evs.length > 8 ? `<li class="muted small">+${evs.length - 8} more in History</li>` : "")
    : `<li class="muted small">${session.started ? "Nothing yet. Repeated sounds are grouped into one event." : "Start listening to begin a session."}</li>`;
}

// Waveform bars like the design.
function drawWave() {
  const cv = $("#wave"), g = cv.getContext("2d");
  const data = new Uint8Array(live.mic.analyser.fftSize);
  const loop = () => {
    if (!live.mic) return;
    cv.width = cv.clientWidth * devicePixelRatio; cv.height = 60 * devicePixelRatio;
    live.mic.analyser.getByteTimeDomainData(data);
    const bars = Math.floor(cv.width / (7 * devicePixelRatio));
    g.clearRect(0, 0, cv.width, cv.height);
    g.fillStyle = "#7c5ce6";
    const step = Math.floor(data.length / bars);
    for (let i = 0; i < bars; i++) {
      let peak = 0;
      for (let j = 0; j < step; j++) peak = Math.max(peak, Math.abs(data[i * step + j] - 128));
      const edge = Math.sin(Math.PI * (i + 0.5) / bars);
      const h = Math.max(2 * devicePixelRatio, Math.min(1, peak / 50) * cv.height * edge);
      g.fillRect(i * 7 * devicePixelRatio, (cv.height - h) / 2, 3 * devicePixelRatio, h);
    }
    live.raf = requestAnimationFrame(loop);
  };
  loop();
}
function drawIdleWave() {
  const cv = $("#wave"), g = cv.getContext("2d");
  cv.width = cv.clientWidth * devicePixelRatio; cv.height = 60 * devicePixelRatio;
  const bars = Math.floor(cv.width / (7 * devicePixelRatio));
  g.clearRect(0, 0, cv.width, cv.height);
  g.fillStyle = "#b9a6f0";
  for (let i = 0; i < bars; i++) {
    const edge = Math.sin(Math.PI * (i + 0.5) / bars);
    const h = (4 + 22 * edge * Math.abs(Math.sin(i * 0.7))) * devicePixelRatio;
    g.fillRect(i * 7 * devicePixelRatio, (cv.height - h) / 2, 3 * devicePixelRatio, h);
  }
}

// ================= alerts =================
let overlayTimer = 0, currentOverlay = null, titleTimer = 0;
const STAY_UNTIL_DISMISSED = new Set(["smoke_alarm", "siren"]);
const PRIORITY = { smoke_alarm: 3, siren: 2 };
const lastShown = {};            // event id -> when its overlay was last shown
const REOPEN_AFTER_MS = 10000;
const nth = (n) => n === 2 ? "2nd" : n === 3 ? "3rd" : `${n}th`;

// a.repeat = the same event happened again (e.g. 2nd ring): update, don't create a new alert.
function showAlert(a, source) {
  const color = a.color || "#8B5CF6";
  const iconKey = a.custom ? "custom" : a.sound;
  const n = a.occurrences || 1;
  const again = a.repeat ? ` — ${nth(n)} time` : "";
  alertCardUntil = Date.now() + 30000;
  setCard({ active: true, color, icon: iconKey,
    kicker: source === "live" ? "Microphone" : "From uploaded file",
    title: `${a.name} Detected!` + (n > 1 ? ` ×${n}` : ""),
    pill: `Confidence: ${pct(a.confidence)}`,
    time: source === "live" ? new Date().toLocaleTimeString() + (n > 1 ? ` · ${nth(n)} time in this event` : "")
                            : `at ${a.t.toFixed(1)} s in the file` });
  // Repeats of the same event (2nd knock, 3rd ring...) don't create a new full-screen alert:
  //  * overlay still open  -> just update its text
  //  * overlay dismissed   -> re-open only if at least 10 s passed since it was last shown
  const overlayOpen = !$("#overlay").classList.contains("hidden");
  if (a.repeat && a.event_id !== undefined) {
    if (overlayOpen && currentOverlay && currentOverlay.event_id === a.event_id) {
      $("#overlayTitle").textContent = `${a.name}! (again)`;
      $("#overlayConf").textContent = `Confidence ${pct(a.confidence)} · ${new Date().toLocaleTimeString()} · ${nth(n)} time`;
      refreshRecent(); return;
    }
    if (Date.now() - (lastShown[a.event_id] || 0) < REOPEN_AFTER_MS) { refreshRecent(); return; }
  }
  if (a.event_id !== undefined) lastShown[a.event_id] = Date.now();
  // Full-screen overlay (a smoke alarm is never replaced by a lower-priority sound)
  if (currentOverlay && currentOverlay.sound !== a.sound &&
      (PRIORITY[currentOverlay.sound] || 0) > (PRIORITY[a.sound] || 0)) { refreshRecent(); return; }
  currentOverlay = a;
  $("#overlay").style.setProperty("--ocol", color);
  $("#overlayIcon").innerHTML = iconFor(iconKey, color);
  $("#overlayTitle").textContent = `${a.name}!` + (a.repeat ? ` (again)` : "");
  $("#overlayConf").textContent = (source === "live" ? "" : "From uploaded file · ") +
    `Confidence ${pct(a.confidence)} · ${new Date().toLocaleTimeString()}` + (n > 1 ? ` · ${nth(n)} time` : "");
  $("#overlay").classList.remove("hidden");
  $("#overlayDismiss").focus();
  clearTimeout(overlayTimer);
  if (!STAY_UNTIL_DISMISSED.has(a.sound)) overlayTimer = setTimeout(hideOverlay, 30000);
  if (navigator.vibrate) navigator.vibrate([400, 200, 400, 200, 400]);
  flashTitle(a.name);
  if (source === "live" && document.hidden && "Notification" in window && Notification.permission === "granted") {
    try { new Notification(`${a.name} detected` + (a.repeat ? " again" : ""), { body: `Confidence ${pct(a.confidence)}`, requireInteraction: true }); } catch (_) {}
  }
  refreshRecent();
}

function hideOverlay() {
  $("#overlay").classList.add("hidden");
  currentOverlay = null;
  clearTimeout(overlayTimer);
}
$("#overlayDismiss").addEventListener("click", hideOverlay);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideOverlay(); });

function flashTitle(name) {
  clearInterval(titleTimer);
  let n = 0;
  titleTimer = setInterval(() => {
    document.title = n % 2 ? "SoundAware" : `⚠ ${name}!`;
    if (++n > 20) { clearInterval(titleTimer); document.title = "SoundAware"; }
  }, 1000);
}

// ================= audio file test =================
function encodeWav(samples, sampleRate) {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const w = (o, s) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  w(0, "RIFF"); v.setUint32(4, 36 + samples.length * 2, true); w(8, "WAVE"); w(12, "fmt ");
  v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
  v.setUint32(24, sampleRate, true); v.setUint32(28, sampleRate * 2, true);
  v.setUint16(32, 2, true); v.setUint16(34, 16, true); w(36, "data"); v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return new Blob([buf], { type: "audio/wav" });
}

// Decode any format the browser understands (mp3, m4a, ogg...) into a mono WAV.
async function fileToWav(file) {
  try {
    const ctx = new AudioContext();
    const audio = await ctx.decodeAudioData(await file.arrayBuffer());
    ctx.close();
    const mono = new Float32Array(audio.length);
    for (let c = 0; c < audio.numberOfChannels; c++) {
      const d = audio.getChannelData(c);
      for (let i = 0; i < d.length; i++) mono[i] += d[i] / audio.numberOfChannels;
    }
    return encodeWav(mono, audio.sampleRate);
  } catch (_) {
    return file; // let the server try
  }
}

$("#fileInput").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  const whileListening = live.on;
  // A new file replaces the old file result completely.
  if (!whileListening) { hideOverlay(); ui.mode = "file"; alertCardUntil = 0;
    setCard({ kicker: "Uploaded file", title: "Analysing…", pill: file.name }); }
  $("#fileCard").classList.remove("hidden");
  $("#fileName").textContent = file.name;
  $("#fileSummary").textContent = "Analysing…";
  $("#fileNote").textContent = whileListening ? "Listening continues. This result is only for the uploaded file; the big card keeps showing the microphone." : "";
  $("#guessList").innerHTML = "";
  $("#fileEvents").innerHTML = "";
  $("#fileLegend").innerHTML = "";
  try {
    const fd = new FormData();
    fd.append("file", await fileToWav(file), "upload.wav");
    fd.append("name", file.name);
    const res = await api("/api/detect-file", { method: "POST", body: fd });
    if (!res.guesses || !res.events) {
      $("#fileSummary").textContent = "The server is running an older version of SoundAware. Stop it (Ctrl+C), start it again with: python run.py, then reload this page (Ctrl+F5).";
      return;
    }
    const g = res.guesses[0];
    const alertEvents = res.events.filter((ev) => ev.kind === "alert");
    const alertNames = Object.values(SOUNDS).map((x) => x.name).join(", ");
    let html = `<span class="sounds-like">Sounds like: <b>${g && !res.mostly_silent ? esc(g.label) : "silence"}</b>` +
      (g && !res.mostly_silent ? ` <span class="muted">(${Math.round(g.score * 100)}%)</span>` : "") + `</span><br>` +
      `<b>${res.duration.toFixed(1)} s analysed.</b> `;
    if (alertEvents.length) {
      html += `Alerts: ${esc(alertEvents.map((ev) => ev.summary).join("; "))}.`;
    } else {
      html += `No alert: ` + (g && !res.mostly_silent ? `"${esc(g.label)}" is not one of the alert sounds` : "nothing clear was heard") +
        `. <span class="muted small">Alert sounds: ${esc(alertNames)}.</span>`;
    }
    $("#fileSummary").innerHTML = html;
    renderGuesses(res);
    $("#fileEvents").innerHTML = res.events.length ? res.events.map((ev) => eventRow(ev, true)).join("")
      : `<li class="muted small">No sound lasted long enough to count as an event.</li>`;
    drawFileChart(res);
    if (live.on || ui.mode !== "file") return;          // the card belongs to the microphone
    if (res.alerts.length) showAlert(res.alerts[0], "file");
    else if (g && !res.mostly_silent)
      setCard({ kicker: "Uploaded file · sounds like", title: g.label, pill: `${Math.round(g.score * 100)}% · not an alert sound`, time: file.name });
    else setCard({ kicker: "Uploaded file", title: "Silence", pill: "Nothing clear was heard", time: file.name });
  } catch (err) {
    $("#fileSummary").textContent = "Error: " + err.message;
    if (ui.mode === "file") setCard({ kicker: "Uploaded file", title: "Could not analyse", pill: file.name });
  }
});

function closeFileResult() {
  $("#fileCard").classList.add("hidden");
  if (ui.mode === "file") { ui.mode = "idle"; hideOverlay(); cardIdle(); }
}
$("#fileClose").addEventListener("click", closeFileResult);

function renderGuesses(res) {
  if (res.mostly_silent || !res.guesses.length) {
    $("#guessList").innerHTML = `<li class="muted">The clip is (almost) silent. Try a louder recording.</li>`;
    return;
  }
  $("#guessList").innerHTML = res.guesses.map((g, i) => {
    const p = Math.round(g.score * 100);
    const sure = g.score >= 0.6 ? "likely" : g.score >= 0.3 ? "possible" : "unsure";
    return `<li class="${i === 0 ? "first" : ""}">
      <span class="g-label">${esc(g.label)}</span>
      <span class="g-bar"><span style="width:${p}%"></span></span>
      <span class="g-pct">${p}%</span>
      <span class="g-note muted small">${sure} · peak at ${g.t.toFixed(1)} s</span></li>`;
  }).join("");
}

function drawFileChart(res) {
  const cv = $("#fileChart"), g = cv.getContext("2d");
  const W = (cv.width = cv.clientWidth * devicePixelRatio), H = (cv.height = 170 * devicePixelRatio);
  const pad = 26 * devicePixelRatio;
  const tl = res.timeline, T = Math.max(res.duration, tl[tl.length - 1].t);
  const x = (t) => pad + (t / T) * (W - 2 * pad), y = (v) => H - pad - v * (H - 2 * pad);
  g.clearRect(0, 0, W, H);
  g.font = `${11 * devicePixelRatio}px sans-serif`; g.fillStyle = "#666";
  g.fillText("1.0", 2, y(1) + 4); g.fillText("0", 8, y(0) + 4); g.fillText(`${T.toFixed(1)} s`, W - pad - 20 * devicePixelRatio, H - 6);
  g.strokeStyle = "#ccc"; g.beginPath(); g.moveTo(pad, y(0)); g.lineTo(W - pad, y(0)); g.stroke();
  const legend = [];
  res.sounds.forEach((s) => {
    const vals = tl.map((w) => w.scores[s.key] || 0);
    if (Math.max(...vals) < 0.05) return; // hide sounds that never appear
    g.strokeStyle = s.color; g.lineWidth = 2.5 * devicePixelRatio;
    g.beginPath(); tl.forEach((w, i) => (i ? g.lineTo : g.moveTo).call(g, x(w.t), y(vals[i]))); g.stroke();
    g.setLineDash([6, 6]); g.lineWidth = 1;
    g.beginPath(); g.moveTo(pad, y(s.threshold)); g.lineTo(W - pad, y(s.threshold)); g.stroke(); g.setLineDash([]);
    legend.push(`<span style="--c:${s.color}">${esc(s.name)} (dashed = threshold ${s.threshold.toFixed(2)})</span>`);
  });
  res.alerts.forEach((a) => {
    g.fillStyle = a.color; g.beginPath(); g.arc(x(a.t), y(Math.min(a.confidence, 1)), 6 * devicePixelRatio, 0, 7); g.fill();
  });
  $("#fileLegend").innerHTML = legend.join("") || "<span class='muted'>No watched sound scored above 5%.</span>";
}

// ================= history =================
function iconForRow(r) { return iconFor(r.sound.startsWith("custom_") ? "custom" : r.sound, r.color); }

async function refreshRecent() {
  try {
    const rows = await api("/api/history?limit=3");
    $("#recentList").innerHTML = rows.length ? rows.map((r) =>
      `<li><span class="ico">${iconForRow(r)}</span><span>${esc(r.name)}${r.occurrences > 1 ? ` <span class="ev-count">×${r.occurrences}</span>` : ""}</span><span class="when" data-ts="${r.start_time}">${timeAgo(r.start_time)}</span></li>`).join("")
      : `<li class="empty">No alerts yet.</li>`;
  } catch (_) { /* server not ready */ }
}
setInterval(() => document.querySelectorAll(".when[data-ts]").forEach((el) => (el.textContent = timeAgo(+el.dataset.ts))), 15000);

let historyKind = "alert";
async function loadHistory() {
  const rows = await api(`/api/events?limit=500&kind=${historyKind}`);
  document.querySelectorAll(".hist-filter button").forEach((b) => b.classList.toggle("on", b.dataset.kind === historyKind));
  if (!rows.length) { $("#timeline").innerHTML = `<p class="muted">No events yet.</p>`; return; }
  let html = "", day = "";
  rows.forEach((r) => {
    const d = new Date(r.start_time * 1000).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    if (d !== day) { html += `${day ? "</ol>" : ""}<h3 class="tl-day">${esc(d)}</h3><ol class="tl">`; day = d; }
    const src = r.source === "live" ? "Microphone"
      : `File: ${esc(r.file_name || "")}` + (r.file_offset != null ? ` (at ${r.file_offset.toFixed(1)} s)` : "");
    const icon = r.kind === "alert" ? iconForRow(r) : `<span class="ev-dot"></span>`;
    html += `<li class="tl-item ${r.kind}" style="--c:${r.color || "#7C6FA8"}">
      <div class="tl-time">${fmtTime(r.start_time)}<br><span class="muted small">to ${fmtTime(r.end_time)}</span></div>
      <div class="tl-dot">${icon}</div>
      <div class="tl-body"><div class="tl-name">${esc(r.name)}
          ${r.occurrences > 1 ? `<span class="ev-count">×${r.occurrences}</span>` : ""}
          ${r.kind === "alert" ? `<span class="badge alert-badge">alert</span>` : ""}
          ${r.ongoing ? `<span class="badge live-badge">ongoing</span>` : ""}</div>
        <div class="tl-sum">${esc(r.summary)}</div>
        <div class="muted small">${fmtDur(r.duration || 0)} · ${r.occurrences} time${r.occurrences > 1 ? "s" : ""} · peak ${pct(r.confidence)} · ${src}</div></div></li>`;
  });
  $("#timeline").innerHTML = html + "</ol>";
}
document.querySelectorAll(".hist-filter button").forEach((b) => b.addEventListener("click", () => { historyKind = b.dataset.kind; loadHistory(); }));
$("#clearHistory").addEventListener("click", async () => {
  if (!confirm("Delete all history?")) return;
  await api("/api/history", { method: "DELETE" });
  loadHistory(); refreshRecent();
});

// ================= custom sounds =================
const rec = { mic: null, chunks: [], sid: null, timer: 0, started: 0 };
const MAX_REC_SECONDS = 10;

async function loadCustom() {
  const items = await api("/api/custom");
  $("#customList").innerHTML = items.length ? items.map(customCard).join("")
    : `<div class="card muted">No custom sounds yet. Add one above.</div>`;
}

function customCard(s) {
  const n = s.n_samples, ready = s.ready;
  let badge = ready ? `<span class="badge ok">Active</span>` : `<span class="badge wait">${5 - n} more recording${5 - n === 1 ? "" : "s"} needed</span>`;
  let note = "";
  if (ready && s.separation !== null && s.separation < 0) {
    badge = `<span class="badge warn">Active (weak match)</span>`;
    note = `<p class="small muted">This sound looks a lot like some everyday sounds, so it uses a strict threshold and may be missed. Try recording closer to the sound.</p>`;
  }
  return `<div class="card custom-item" data-id="${s.id}">
    <div class="card-head"><h3>${iconFor("custom", "#8B5CF6").replace("<svg", "<svg style='width:34px;height:34px'")} ${esc(s.name)}</h3>${badge}</div>
    <div class="progress"><div style="width:${(n / 10) * 100}%"></div></div>
    <div class="small muted">${n} / 10 recordings${ready ? ` · match threshold ${s.threshold}` : ""}</div>
    ${note}
    <p class="rec-status" id="rs-${s.id}"></p>
    <div class="row">
      <button class="btn primary" data-act="rec" ${n >= 10 ? "disabled" : ""}><span class="rec-dot"></span> Record</button>
      <label class="btn ghost">Upload clip<input type="file" accept="audio/*" data-act="upload" hidden ${n >= 10 ? "disabled" : ""}></label>
      <button class="btn danger" data-act="del">Delete</button>
    </div></div>`;
}

$("#newCustomForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#customError").textContent = "";
  try {
    await api("/api/custom", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: $("#newCustomName").value }) });
    $("#newCustomName").value = "";
    loadCustom();
  } catch (err) { $("#customError").textContent = err.message; }
});

$("#customList").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-act]");
  if (!btn) return;
  const sid = btn.closest(".custom-item").dataset.id;
  if (btn.dataset.act === "del") {
    if (!confirm("Delete this custom sound and its recordings?")) return;
    await api(`/api/custom/${sid}`, { method: "DELETE" });
    loadCustom(); loadStatus();
  } else if (btn.dataset.act === "rec") {
    if (rec.mic) await stopRecording(); else startRecording(sid, btn);
  }
});

$("#customList").addEventListener("change", async (e) => {
  if (e.target.dataset.act !== "upload" || !e.target.files[0]) return;
  const sid = e.target.closest(".custom-item").dataset.id;
  await uploadSample(sid, await fileToWav(e.target.files[0]));
});

async function startRecording(sid, btn) {
  const status = $(`#rs-${sid}`);
  try {
    rec.chunks = [];
    rec.mic = await openMic((buf) => rec.chunks.push(new Float32Array(buf)));
  } catch (err) { status.textContent = "Microphone error: " + err.message; return; }
  rec.sid = sid; rec.started = Date.now();
  btn.classList.add("recording");
  btn.innerHTML = "■ Stop";
  const tick = () => {
    const s = (Date.now() - rec.started) / 1000;
    status.textContent = `Recording… ${s.toFixed(1)} s — make the sound now, then press Stop.`;
    if (s >= MAX_REC_SECONDS) stopRecording();
  };
  tick();
  rec.timer = setInterval(tick, 200);
}

async function stopRecording() {
  clearInterval(rec.timer);
  const { mic, sid } = rec;
  rec.mic = null;
  if (!mic) return;
  const sr = mic.sampleRate;
  mic.close();
  const total = rec.chunks.reduce((n, c) => n + c.length, 0);
  const all = new Float32Array(total);
  let o = 0; rec.chunks.forEach((c) => { all.set(c, o); o += c.length; });
  if (total < sr * 0.5) { $(`#rs-${sid}`).textContent = "Too short. Record at least half a second."; loadCustom(); return; }
  await uploadSample(sid, encodeWav(all, sr));
}

async function uploadSample(sid, blob) {
  const status = $(`#rs-${sid}`);
  if (status) status.textContent = "Saving…";
  try {
    const fd = new FormData();
    fd.append("file", blob, "sample.wav");
    await api(`/api/custom/${sid}/sample`, { method: "POST", body: fd });
    await loadCustom();
    await loadStatus();
  } catch (err) {
    await loadCustom();
    const st = $(`#rs-${sid}`);
    if (st) st.textContent = "Error: " + err.message;
  }
}

// ================= start =================
(async function init() {
  drawIdleWave();
  cardIdle();
  renderSession();
  try {
    await loadStatus();
    const st = await api("/api/status");
    if (st.version !== "3") $("#versionWarn").textContent = "The server is running an older version. Stop it (Ctrl+C) and run: python run.py again, then reload this page.";
  } catch (_) { setStatus("Server not ready", "warn"); }
  refreshRecent();
  if (!window.isSecureContext) {
    $("#micError").textContent = "The microphone only works on http://localhost or https. Open the page with that address.";
  }
})();
window.addEventListener("resize", () => { if (!live.on) drawIdleWave(); });
