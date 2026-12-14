// Control desde el celular: elegir temas (solo, dueto, batalla o pasar el micro con amigos), agregar de YouTube o
// subir un archivo, ver la cola, manejar la reproducción y abrir el celu como micrófono.
import { $, $$, api, esc, fmtTime, STATUS, songName, songArtist, cover, connectRoom, toast, MIX_PRESETS, presetMix } from "./common.js";

const MODES = {
  solo: { label: "🎤 Solo", d: "Yo solo" },
  duo: { label: "💞 Dueto", d: "Cada uno su parte" },
  versus: { label: "⚔️ Batalla", d: "Todos todo, gana el mejor" },
  relay: { label: "🔁 Pasar el micro", d: "Por turnos" },
};
const S = { me: JSON.parse(localStorage.me || "null"), songs: [], players: [], room: { queue: [], now: null, options: {}, ranking: [] }, filter: "all", q: "", info: {} };

// ---------- quién soy ----------
function sheet(html) {
  $("#sheet").innerHTML = html;
  $("#sheetModal").classList.add("on");
}
function closeSheet() {
  $("#sheetModal").classList.remove("on");
}
$("#sheetModal").addEventListener("click", (e) => { if (e.target.id === "sheetModal") closeSheet(); });

async function askName() {
  const [players, avatars] = await Promise.all([api("/api/players").catch(() => []), api("/api/avatars").catch(() => [])]);
  S.players = players;
  let av = S.me?.avatar || avatars[Math.floor(Math.random() * avatars.length)] || "🎤";
  sheet(`<form id="nameForm" style="display:flex;flex-direction:column;gap:12px"><h2>¿Cómo te llamás?</h2>
    <p>Así sabemos quién canta cada tema y quién va ganando.</p>
    ${players.length ? `<div class="known">${players.map((p) => `<button type="button" data-n="${esc(p.name)}" style="background:${p.color};color:#111">${esc(p.avatar || "")} ${esc(p.name)}</button>`).join("")}</div><p>…o uno nuevo:</p>` : ""}
    <input id="nameInput" maxlength="24" placeholder="Tu nombre" autocomplete="nickname" value="${esc(S.me?.name || "")}">
    <div class="avs">${avatars.map((a) => `<button type="button" data-av="${esc(a)}" class="${a === av ? "on" : ""}">${a}</button>`).join("")}</div>
    <button class="primary">Entrar</button></form>`);
  $("#sheet").onclick = (e) => {
    const n = e.target.closest("[data-n]"), a = e.target.closest("[data-av]");
    if (n) { $("#nameInput").value = n.dataset.n; $("#nameForm").requestSubmit(); }
    if (a) { av = a.dataset.av; $$("[data-av]").forEach((x) => x.classList.toggle("on", x === a)); }
  };
  $("#nameForm").onsubmit = async (e) => {
    e.preventDefault();
    const name = $("#nameInput").value.trim();
    if (!name) return;
    let p = await api("/api/players", { method: "POST", body: { name } });
    const isKnown = players.some((x) => x.id === p.id);
    if (!isKnown || e.submitter) p = await api(`/api/players/${p.id}`, { method: "PATCH", body: { avatar: av } }).catch(() => p);
    S.me = p;
    localStorage.me = JSON.stringify(S.me);
    closeSheet();
    renderMe();
    loadSongs();
  };
}
function renderMe() {
  $("#me").textContent = S.me ? `${S.me.avatar || ""} ${S.me.name}` : "¿Quién sos?";
  document.documentElement.style.setProperty("--me", S.me?.color || "#ff3d7f");
  const link = $("#micLink");
  if (S.info.mic_url && S.me) {
    link.hidden = false;
    link.href = `${S.info.mic_url}?p=${S.me.id}`;
  }
}
$("#me").onclick = askName;

// ---------- pestañas ----------
$$("nav button").forEach((b) => b.addEventListener("click", () => {
  $$("nav button").forEach((x) => x.classList.toggle("on", x === b));
  $$("main section").forEach((s) => s.classList.toggle("on", s.id === `tab-${b.dataset.t}`));
  window.scrollTo(0, 0);
}));

// ---------- catálogo ----------
async function loadSongs() {
  S.songs = await api(`/api/songs${S.me ? `?player=${S.me.id}` : ""}`);
  renderSongs();
}
function renderSongs() {
  const words = S.q.toLowerCase().split(/\s+/).filter(Boolean);
  const list = S.songs.filter((s) => (S.filter !== "mine" || s.my_favorite) && (S.filter !== "duet" || s.duet) && words.every((w) => `${s.title} ${s.artist} ${s.track}`.toLowerCase().includes(w)));
  $("#songs").innerHTML = list.length ? list.map((s) => {
    const ready = s.status === "ready";
    return `<div class="item ${ready ? "" : "dim"}">
      <div class="img" style="background-image:url('${esc(cover(s))}')"></div>
      <div style="min-width:0"><div class="t">${s.favorite ? '<span class="star">★</span> ' : ""}${esc(songName(s))}</div>
        <div class="a">${esc(songArtist(s))}${s.duet ? " · 💞" : ""}${s.best_score ? ` · 🏆 ${s.best_score}` : ""}${ready ? "" : ` · ${esc(STATUS[s.status] || s.status)} ${s.status === "error" ? "" : Math.round(s.progress * 100) + "%"}`}</div></div>
      <div class="acts"><button data-fav="${s.id}" class="${s.my_favorite ? "star" : ""}">${s.my_favorite ? "★" : "☆"}</button>
        ${s.status === "error" ? "" : `<button class="primary" data-q="${s.id}">＋ Cola</button>`}</div></div>`;
  }).join("") : `<div class="empty">${S.songs.length ? "No hay coincidencias." : "El catálogo está vacío: agregá un tema."}</div>`;
}
$("#q").addEventListener("input", (e) => { S.q = e.target.value; renderSongs(); });
$$(".chips button").forEach((b) => b.addEventListener("click", () => {
  S.filter = b.dataset.f;
  $$(".chips button").forEach((x) => x.classList.toggle("on", x === b));
  renderSongs();
}));
$("#songs").addEventListener("click", async (e) => {
  const t = e.target.closest("button");
  if (!t) return;
  if (t.dataset.q) {
    if (!S.me) return askName();
    enqueueSheet(Number(t.dataset.q));
  } else if (t.dataset.fav) {
    if (!S.me) return askName();
    const s = S.songs.find((x) => x.id === Number(t.dataset.fav));
    await api(`/api/songs/${s.id}/favorite`, { method: "POST", body: { player_id: S.me.id, on: !s.my_favorite } });
    s.my_favorite = s.my_favorite ? 0 : 1;
    renderSongs();
  }
});

// ¿Cómo la cantás? Solo o con amigos (dueto, batalla, pasar el micro)
async function enqueueSheet(songId) {
  const song = S.songs.find((s) => s.id === songId);
  S.players = await api("/api/players").catch(() => S.players);
  let mode = "solo";
  const mates = new Set();
  const render = () => {
    const others = S.players.filter((p) => p.id !== S.me.id);
    sheet(`<h2>${esc(songName(song))}</h2><p>¿Cómo la cantás?</p>
      <div class="modes">${Object.entries(MODES).map(([k, m]) => `<button data-mode="${k}" class="${k === mode ? "on" : ""}"><b>${m.label}</b><small>${m.d}</small></button>`).join("")}</div>
      ${mode !== "solo" ? `<p>¿Con quién? ${mode === "duo" ? "(elegí 1)" : "(hasta 3)"}</p><div class="people">${others.map((p) => `<button data-mate="${p.id}" class="${mates.has(p.id) ? "on" : ""}" style="--c:${p.color}">${esc(p.avatar || "")} ${esc(p.name)}</button>`).join("") || "<p>Todavía no hay más jugadores: que se anoten desde su celu.</p>"}</div>` : ""}
      <button class="primary" id="doQueue">＋ Anotarme en la cola</button>`);
  };
  render();
  $("#sheet").onclick = (e) => {
    const m = e.target.closest("[data-mode]"), p = e.target.closest("[data-mate]");
    if (m) {
      mode = m.dataset.mode;
      if (mode === "duo" && mates.size > 1) mates.clear();
      render();
    } else if (p) {
      const id = Number(p.dataset.mate);
      if (mates.has(id)) mates.delete(id);
      else {
        if (mode === "duo") mates.clear();
        if (mates.size < 3) mates.add(id);
      }
      render();
    } else if (e.target.id === "doQueue") {
      if (mode !== "solo" && !mates.size) return toast("Elegí con quién la cantás");
      const players = [S.me.id, ...mates];
      room.send({ type: "enqueue", song_id: songId, player_id: S.me.id, players, mode: mode === "solo" ? "solo" : mode });
      closeSheet();
      toast("¡Anotado en la cola!");
      navigator.vibrate?.(30);
    }
  };
}

// ---------- agregar ----------
$("#addForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!S.me) return askName();
  const input = $("#addInput").value.trim();
  if (!input) return;
  $("#results").innerHTML = '<div class="empty">Buscando…</div>';
  try {
    const r = await api("/api/songs", { method: "POST", body: { input, player_id: S.me.id, queue: true } });
    if (r.results) {
      $("#results").innerHTML = r.results.map((x) => `<div class="item">
        <div class="img" style="background-image:url('${esc(x.thumbnail)}')"></div>
        <div style="min-width:0"><div class="t">${esc(x.title)}</div><div class="a">${esc(x.channel)} · ${fmtTime(x.duration)}</div></div>
        <div class="acts"><button class="primary" data-url="${esc(x.url)}" data-title="${esc(x.title)}" data-thumb="${esc(x.thumbnail)}">Elegir</button></div></div>`).join("") || '<div class="empty">Nada en YouTube.</div>';
    } else if (r.playlist) {
      $("#results").innerHTML = `<div class="empty">Es una lista de ${r.playlist.items.length} temas: agregala desde la tele (Agregar → Lista de YouTube).</div>`;
    } else {
      $("#results").innerHTML = "";
      $("#addInput").value = "";
      toast(r.created ? "Agregada y anotada en la cola. Se está preparando." : "Ya estaba: te anoté en la cola.");
      loadSongs();
    }
  } catch (err) {
    $("#results").innerHTML = "";
    toast(err.message);
  }
});
$("#results").addEventListener("click", async (e) => {
  const b = e.target.closest("button[data-url]");
  if (!b) return;
  b.disabled = true;
  try {
    const r = await api("/api/songs", { method: "POST", body: { input: b.dataset.url, title: b.dataset.title, thumbnail: b.dataset.thumb, player_id: S.me.id, queue: true } });
    b.textContent = "✓";
    toast(r.created ? "Agregada y anotada en la cola. Se está preparando." : "Ya estaba: te anoté en la cola.");
    loadSongs();
  } catch (err) {
    b.disabled = false;
    toast(err.message);
  }
});
$("#file").addEventListener("change", (e) => {
  const f = e.target.files[0];
  if (!f) return;
  if (!S.me) return askName();
  const box = $("#upl");
  box.innerHTML = `<p class="hint">${esc(f.name)}</p><div class="bar"><i style="width:0"></i></div>`;
  const xhr = new XMLHttpRequest();
  xhr.open("POST", `/api/upload?name=${encodeURIComponent(f.name)}&player_id=${S.me.id}&queue=true`);
  xhr.upload.onprogress = (ev) => { if (ev.lengthComputable) $("#upl .bar i").style.width = `${(ev.loaded / ev.total) * 100}%`; };
  xhr.onload = () => {
    let d = {};
    try { d = JSON.parse(xhr.responseText); } catch {}
    box.innerHTML = `<p class="hint">${xhr.status < 300 ? "✓ Subido: se está preparando y quedó en la cola a tu nombre." : `✕ ${esc(d.detail || "No se pudo subir")}`}</p>`;
    if (xhr.status < 300) loadSongs();
  };
  xhr.onerror = () => (box.innerHTML = '<p class="hint">✕ Se cortó la conexión</p>');
  xhr.send(f);
  e.target.value = "";
});

// ---------- cola, ahora y ranking ----------
function whoHtml(q) {
  const pl = q.players_info?.length ? q.players_info : [{ name: "Cualquiera", color: "#fff" }];
  return `<span class="who">${pl.map((p) => `<b style="--c:${p.color}">${esc(p.avatar || "")} ${esc(p.name)}</b>`).join(" + ")}</span>`;
}
function renderRoom() {
  const { queue, now, options, ranking } = S.room;
  $("#qc").hidden = !queue.length;
  $("#qc").textContent = queue.length;
  $("#now").hidden = !now;
  if (now) $("#now").innerHTML = `<small>Cantando ahora ${now.mode && now.mode !== "solo" ? `· ${MODES[now.mode]?.label || ""}` : ""}</small><div>${whoHtml(now)} · ${esc(songName(now.song))}</div>`;
  $("#queue").innerHTML = queue.length ? queue.map((q, i) => {
    const mine = S.me && (q.players || []).includes(S.me.id);
    const ready = q.song?.status === "ready";
    return `<div class="item">
      <div class="img" style="background-image:url('${esc(cover(q.song))}')"></div>
      <div style="min-width:0"><div class="t">${i + 1}. ${esc(songName(q.song))}</div>
        <div class="a">${whoHtml(q)} ${q.mode !== "solo" ? `· ${MODES[q.mode]?.label || ""}` : ""}${ready ? "" : ` · preparándose ${Math.round((q.song?.progress || 0) * 100)}%`}</div></div>
      <div class="acts">${mine ? `<button data-rm="${q.qid}">✕</button>` : ""}</div></div>`;
  }).join("") : '<div class="empty">La cola está vacía. ¡Anotate!</div>';
  $$("input[data-k]").forEach((el) => {
    const k = el.dataset.k;
    if (document.activeElement !== el && options[k] != null) el.value = options[k];
    el.nextElementSibling.textContent = `${Math.round(el.value * 100)}%`;
  });
  $$("#presets button").forEach((b) => b.classList.toggle("on", b.dataset.preset === options.preset));
  $("#rank").innerHTML = ranking.length ? ranking.map((r, i) => `<div class="item" style="grid-template-columns:2rem 1fr auto">
      <b>${["🥇", "🥈", "🥉"][i] || i + 1}</b><div><div class="t" style="color:${r.color}">${esc(r.avatar || "")} ${esc(r.name)}</div><div class="a">${r.songs} temas · mejor ${r.best}</div></div><b>${r.total}</b></div>`).join("")
    : '<div class="empty">Todavía no hay puntajes.</div>';
}
$("#queue").addEventListener("click", (e) => { if (e.target.dataset.rm) room.send({ type: "dequeue", qid: Number(e.target.dataset.rm) }); });
$$(".pad button").forEach((b) => b.addEventListener("click", () => {
  if (b.dataset.c === "stop" && !confirm("¿Salir de la canción que está sonando?")) return;
  room.send({ type: "control", action: b.dataset.c, value: b.dataset.v ? Number(b.dataset.v) : null });
  navigator.vibrate?.(15);
}));
let guideDefault = 0.15;
api("/api/settings").then((p) => { guideDefault = p.guide_default ?? 0.15; }).catch(() => {});
$("#presets").innerHTML = Object.entries(MIX_PRESETS).map(([k, p]) => `<button data-preset="${k}">${p.label}</button>`).join("");
$("#presets").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-preset]");
  if (b) room.send({ type: "options", options: { ...presetMix(b.dataset.preset, guideDefault), preset: b.dataset.preset } });
});
let sendTimer = null, pending = {};
$$("input[data-k]").forEach((el) => el.addEventListener("input", () => {
  el.nextElementSibling.textContent = `${Math.round(el.value * 100)}%`;
  Object.assign(pending, { [el.dataset.k]: Number(el.value) }, el.dataset.k === "master" ? {} : { preset: "custom" });
  if (!sendTimer) sendTimer = setTimeout(() => { room.send({ type: "options", options: pending }); pending = {}; sendTimer = null; }, 100);
}));

let songsTimer;
const room = connectRoom((msg) => {
  if (msg.type === "room") {
    S.room = msg;
    renderRoom();
  } else if (msg.type === "song") {
    const i = S.songs.findIndex((s) => s.id === msg.song.id);
    if (i >= 0) {
      S.songs[i] = { ...S.songs[i], ...msg.song };
      renderSongs();
    } else {
      clearTimeout(songsTimer);
      songsTimer = setTimeout(loadSongs, 300);
    }
  } else if (msg.type === "deleted") {
    S.songs = S.songs.filter((s) => s.id !== msg.song_id);
    renderSongs();
  }
}, (ok) => { if (ok) room.send({ type: "hello", role: "phone" }); });

api("/api/info").then((i) => { S.info = i; renderMe(); }).catch(() => {});
renderMe();
if (!S.me) askName();
loadSongs();
