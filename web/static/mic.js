// El celular como micrófono: manda el sonido tal cual (PCM) por el WebSocket de la sala, directo por el wifi de la
// casa. La PC lo mezcla, le pone los efectos y mide la nota para el puntaje.
// Además muestra la línea que te toca cantar (en dueto o pasando el micro cada uno ve la suya).
import { $, api, esc, connectRoom } from "./common.js";

const qs = new URLSearchParams(location.search);
let me = null;
let ctx = null, an = null, buf = null, timer = 0, wake = null, stream = null, track = null, muted = false, sending = false;

function status(t) {
  $("#status").textContent = t;
}
function setMe(p) {
  me = p;
  localStorage.micPlayer = JSON.stringify(p);
  document.documentElement.style.setProperty("--c", p.color || "#ff3d7f");
  $("#av").textContent = p.avatar || "🎤";
  $("#nm").textContent = p.name;
}

async function choose() {
  const players = await api("/api/players").catch(() => []);
  $("#bottom").innerHTML = `<div class="hint">¿Quién sos?</div><div class="who">${players.map((p) => `<button data-p="${p.id}" style="background:${p.color}">${esc(p.avatar || "")} ${esc(p.name)}</button>`).join("")}</div>
    <div class="hint">Si no aparecés, anotate primero desde la página de control (el otro QR).</div>`;
  $("#bottom").onclick = (e) => {
    const b = e.target.closest("[data-p]");
    if (!b) return;
    setMe(players.find((p) => p.id === Number(b.dataset.p)));
    ready();
  };
}

function ready() {
  $("#bottom").innerHTML = `<button id="start">🎤 Activar el micrófono</button><div class="hint">Dejá esta pantalla abierta mientras cantás: tu voz sale por los parlantes de la pantalla (por el wifi de la casa) y suma puntaje.</div>`;
  $("#start").onclick = start;
  room.send({ type: "hello", role: "mic", player_id: me.id });
}

async function start() {
  if (!navigator.mediaDevices?.getUserMedia) {
    status("Este navegador no deja usar el micrófono acá. Abrí el link https:// que muestra la pantalla.");
    return;
  }
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1, latency: 0 } });
  } catch (e) {
    status(e.name === "NotAllowedError" ? "No diste permiso para usar el micrófono" : "No se pudo abrir el micrófono");
    return;
  }
  ctx?.close().catch(() => {});
  sending = false;
  track = stream.getAudioTracks()[0];
  track.onended = () => { ready(); status("El celular cortó el micrófono: activalo de nuevo"); };
  track.onmute = track.onunmute = () => audioStatus();
  ctx = new (window.AudioContext || window.webkitAudioContext)();
  ctx.onstatechange = () => audioStatus();
  await ctx.resume();
  const src = ctx.createMediaStreamSource(stream);
  an = ctx.createAnalyser();
  an.fftSize = 2048;
  src.connect(an);
  buf = new Float32Array(an.fftSize);
  $("#bottom").innerHTML = `<button id="mute" class="mute">🔇 Silenciar</button>
    <div class="hint">Acercalo a la boca como un micrófono de verdad (a un palmo). Si se acopla o retumba, alejate un poco de la pantalla o bajá el retorno.</div>`;
  $("#mute").onclick = () => setMuted(!muted);
  try { wake = await navigator.wakeLock?.request("screen"); } catch {}
  clearInterval(timer);
  timer = setInterval(loop, 40);
  let node;
  try {
    await ctx.audioWorklet.addModule("/static/micpcm.worklet.js");
    node = new AudioWorkletNode(ctx, "micpcm", { numberOfOutputs: 0 });
  } catch (e) {
    console.warn("micrófono:", e);
    audioStatus();
    return;
  }
  sending = true;
  src.connect(node);
  node.port.onmessage = (e) => {
    if (muted) return;
    const pkt = new Uint8Array(4 + e.data.byteLength);
    new DataView(pkt.buffer).setUint32(0, ctx.sampleRate, true);
    pkt.set(new Uint8Array(e.data), 4);
    room.sendBinary(pkt);
  };
  audioStatus();
}

function setMuted(m) {
  muted = m;
  document.body.classList.toggle("muted", m);
  const b = $("#mute");
  if (b) b.textContent = m ? "🎤 Volver a activar" : "🔇 Silenciar";
  audioStatus();
}

function audioStatus() {
  if (!an || !$("#aud")) return;
  if (!sending) {
    $("#aud").textContent = "⚠️ Tu voz no está llegando";
    $("#aud").className = "aud off";
    return status("Este navegador no pudo mandar el sonido. Recargá la página o probá con Chrome.");
  }
  const live = ctx.state === "running" && track?.readyState === "live";
  if (!live && !muted) { // una llamada o la pantalla bloqueada cortan el micrófono del celular
    $("#aud").textContent = "⚠️ El celular cortó el micrófono";
    $("#aud").className = "aud off";
    return status("Tocá la pantalla para seguir cantando");
  }
  const ok = room.open();
  $("#aud").textContent = muted ? "🔇 Silenciado" : ok ? "🔊 Tu voz sale por los parlantes" : "⏳ Reconectando…";
  $("#aud").className = `aud ${muted ? "off" : ok ? "ok" : ""}`;
  status(muted ? "Micrófono en silencio" : "El karaoke te está escuchando");
}

let lv = 0;
function loop() {
  an.getFloatTimeDomainData(buf);
  let e = 0;
  for (let i = 0; i < buf.length; i++) e += buf[i] * buf[i];
  lv += ((muted ? 0 : Math.min(1, Math.sqrt(Math.sqrt(e / buf.length)) * 3)) - lv) * 0.4;
  $("#ring").style.setProperty("--lv", lv.toFixed(3));
}

function show(text, cls = "") {
  const b = $("#big");
  b.textContent = text;
  b.className = `big ${cls}`;
  void b.offsetWidth;
  b.classList.add("pop");
}

const room = connectRoom((msg) => {
  if (msg.type === "mic_ok") an ? audioStatus() : status("Conectado. Tocá el botón para activar el micrófono");
  else if (msg.type === "error") status(msg.text);
  else if (msg.type === "tv") {
    if (msg.turn) {
      $("#turn").classList.remove("on");
      void $("#turn").offsetWidth;
      $("#turn").classList.add("on");
      navigator.vibrate?.([60, 40, 60]);
    }
    if (msg.rating) {
      show(msg.rating + (msg.combo >= 3 ? ` x${msg.combo}` : ""));
      if (msg.key === "perfect") navigator.vibrate?.([30, 30, 30, 30, 80]);
      else if (msg.key === "great") navigator.vibrate?.(40);
    }
    if (msg.score != null) $("#score").textContent = `${Number(msg.score).toLocaleString("es-AR")} puntos`;
    if (msg.line !== undefined) showLine(msg.line);
    if (msg.ev === "start") { show("¡A cantar!"); $("#score").textContent = ""; showLine(null); }
    if (msg.ev === "end") { show("¡Bien ahí! Mirá la pantalla 👀"); showLine(null); }
  }
}, (ok) => {
  if (!ok) return status("Sin conexión con el karaoke… reintentando");
  if (me) room.send({ type: "hello", role: "mic", player_id: me.id });
  audioStatus();
});

// la letra que te toca (o la que canta otro, más apagada)
function showLine(ln) {
  const el = $("#line");
  if (!ln || !ln.text) {
    el.className = "line";
    el.textContent = "";
    return;
  }
  el.innerHTML = `${ln.mine ? "" : `<small>${esc(ln.who ? `canta ${ln.who}` : "escuchá")}</small>`}${esc(ln.text)}`;
  el.className = `line on ${ln.mine ? "mine" : "other"}`;
}

const wakeUp = async () => { if (ctx && ctx.state !== "running" && ctx.state !== "closed") { try { await ctx.resume(); } catch {} audioStatus(); } };
document.addEventListener("pointerdown", wakeUp);
document.addEventListener("visibilitychange", async () => {
  if (document.visibilityState === "visible") await wakeUp();
  if (document.visibilityState === "visible" && an && (!wake || wake.released)) {
    try { wake = await navigator.wakeLock?.request("screen"); } catch {}
  }
});

(async () => {
  const pid = Number(qs.get("p")) || JSON.parse(localStorage.micPlayer || "null")?.id;
  if (pid) {
    const players = await api("/api/players").catch(() => []);
    const p = players.find((x) => x.id === pid);
    if (p) {
      setMe(p);
      return ready();
    }
  }
  choose();
})();
