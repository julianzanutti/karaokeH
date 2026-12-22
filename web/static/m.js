// Control desde el celular: elegir temas (y que suenen en la tele), anotarse en la cola, agregar de YouTube o subir
// un archivo, manejar la reproducción y abrir el celu como micrófono.
import { $, $$, api, esc, fmtTime, STATUS, songName, songArtist, cover, connectRoom, toast, MIX_PRESETS, presetMix } from "./common.js";

const MODES = {
  solo: { label: "🎤 Solo", d: "Yo solo" },
  duo: { label: "💞 Dueto", d: "Cada uno su parte" },
  versus: { label: "⚔️ Batalla", d: "Todos todo, gana el mejor" },
  relay: { label: "🔁 Pasar el micro", d: "Por turnos" },
};
const GCOLORS = { Cumbia: "#ff8a3d", Cuarteto: "#ff3df2", "Romántica": "#ff3d7f", "Pop latino": "#3dd6ff", "Rock nacional": "#b43dff", Rock: "#9d7bff", Pop: "#5dc8ff", Tropical: "#ffd23d", Ranchera: "#5dff9b", Folklore: "#d9a45d", Tango: "#e0e0e0", "Reggaetón": "#3dffb4", "Electrónica": "#4dffea", Infantil: "#ffb3d9" };
const S = { me: JSON.parse(localStorage.me || "null"), songs: [], players: [], room: { queue: [], now: null, options: {}, ranking: [] }, filter: "all", genre: "", q: "", info: {} };
const plain = (s) => String(s || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const genreOf = (s) => s.genre || "Otros";

// ---------- quién soy ----------
function sheet(html) {
  $("#sheet").innerHTML = html;
  $("#sheetModal").classList.add("on");
  $("#sheet").scrollTop = 0;
}
function closeSheet() {
  $("#sheetModal").classList.remove("on");
}
$("#sheetModal").addEventListener("click", (e) => { if (e.target.id === "sheetModal") closeSheet(); });

async function askName(then) {
  const [players, avatars] = await Promise.all([api("/api/players").catch(() => []), api("/api/avatars").catch(() => [])]);
  S.players = players;
  let av = S.me?.avatar || avatars[Math.floor(Math.random() * avatars.length)] || "🎤", touched = false;
  sheet(`<form id="nameForm" style="display:flex;flex-direction:column;gap:12px"><h2>¿Cómo te llamás?</h2>
    <p>Así sabemos quién canta cada tema y quién va ganando.</p>
    ${players.length ? `<div class="known">${players.map((p) => `<button type="button" data-n="${esc(p.name)}" style="background:${p.color};color:#111">${esc(p.avatar || "")} ${esc(p.name)}</button>`).join("")}</div><p>…o uno nuevo:</p>` : ""}
    <input id="nameInput" maxlength="24" placeholder="Tu nombre" autocomplete="nickname" value="${esc(S.me?.name || "")}">
    <div class="avs">${avatars.map((a) => `<button type="button" data-av="${esc(a)}" class="${a === av ? "on" : ""}">${a}</button>`).join("")}</div>
    <button class="primary">Entrar</button></form>`);
  $("#sheet").onclick = (e) => {
    const n = e.target.closest("[data-n]"), a = e.target.closest("[data-av]");
    if (n) { $("#nameInput").value = n.dataset.n; $("#nameForm").requestSubmit(); }
    if (a) { av = a.dataset.av; touched = true; $$("[data-av]").forEach((x) => x.classList.toggle("on", x === a)); }
  };
  $("#nameForm").onsubmit = async (e) => {
    e.preventDefault();
    const name = $("#nameInput").value.trim();
    if (!name) return;
    try {
      let p = await api("/api/players", { method: "POST", body: { name } });
      const isKnown = players.some((x) => x.id === p.id);
      if (!isKnown || touched) p = await api(`/api/players/${p.id}`, { method: "PATCH", body: { avatar: av } }).catch(() => p);
      S.me = p;
      localStorage.me = JSON.stringify(S.me);
      closeSheet();
      renderMe();
      loadSongs();
      if (typeof then === "function") then();
    } catch (err) {
      toast(err.message);
    }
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
$("#me").onclick = () => askName();
const needMe = (fn) => (S.me ? fn() : askName(fn));

// ---------- pestañas ----------
function showTab(name) {
  $$("nav button").forEach((x) => x.classList.toggle("on", x.dataset.t === name));
  $$("main section").forEach((s) => s.classList.toggle("on", s.id === `tab-${name}`));
  window.scrollTo(0, 0);
}
$$("nav button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.t)));

// ---------- catálogo ----------
async function loadSongs() {
  try {
    S.songs = await api(`/api/songs${S.me ? `?player=${S.me.id}` : ""}`);
  } catch {
    return;
  }
  renderGenres();
  renderSongs();
}
function renderGenres() {
  const n = {};
  for (const s of S.songs) n[genreOf(s)] = (n[genreOf(s)] || 0) + 1;
  const list = Object.entries(n).sort((a, b) => (a[0] === "Otros") - (b[0] === "Otros") || b[1] - a[1]);
  if (S.genre && !n[S.genre]) S.genre = "";
  $("#genres").innerHTML = `<button data-g="" class="${S.genre ? "" : "on"}">Todos <small>${S.songs.length}</small></button>` +
    list.map(([g, c]) => `<button data-g="${esc(g)}" class="${S.genre === g ? "on" : ""}" style="--g:${GCOLORS[g] || "#b9aecb"}">${esc(g)} <small>${c}</small></button>`).join("");
}
function visibleSongs() {
  const words = plain(S.q).split(/\s+/).filter(Boolean);
  return S.songs.filter((s) => (S.filter !== "mine" || s.my_favorite) && (S.filter !== "duet" || s.duet) && (!S.genre || genreOf(s) === S.genre)
    && words.every((w) => plain(`${s.title} ${s.artist} ${s.track} ${s.genre}`).includes(w)))
    .sort((a, b) => (a.status !== "ready") - (b.status !== "ready") || plain(a.artist).localeCompare(plain(b.artist)) || plain(songName(a)).localeCompare(plain(songName(b))));
}
let renderQueued = false;
function renderSongs() {
  if (renderQueued) return;
  renderQueued = true;
  requestAnimationFrame(() => {
    renderQueued = false;
    const list = visibleSongs();
    $("#songs").innerHTML = list.length ? list.map((s) => {
      const ready = s.status === "ready";
      const sub = ready ? `${esc(songArtist(s))}${s.duet ? " · 💞" : ""}${s.best_score ? ` · 🏆 ${s.best_score}` : ""}`
        : s.status === "error" ? "No se pudo preparar" : `${esc(STATUS[s.status] || s.status)} ${Math.round(s.progress * 100)}%`;
      return `<div class="song ${ready ? "" : "dim"}" data-s="${s.id}">
        <div class="img" style="background-image:url('${esc(cover(s))}')">${s.genre ? `<i style="--g:${GCOLORS[s.genre] || "#b9aecb"}">${esc(s.genre)}</i>` : ""}</div>
        <div class="txt"><div class="t">${s.my_favorite ? '<span class="star">★</span> ' : ""}${esc(songName(s))}</div><div class="a">${sub}</div></div>
        ${ready ? `<button class="play" data-play="${s.id}" aria-label="Cantar ahora">▶</button>` : ""}</div>`;
    }).join("") : `<div class="empty">${S.songs.length ? "No hay temas así. Probá con otra búsqueda." : "Todavía no hay temas: agregá uno desde «Agregar»."}</div>`;
  });
}
$("#q").addEventListener("input", (e) => { S.q = e.target.value; renderSongs(); });
$("#genres").addEventListener("click", (e) => {
  const b = e.target.closest("button[data-g]");
  if (!b) return;
  S.genre = b.dataset.g;
  $$("#genres button").forEach((x) => x.classList.toggle("on", x === b));
  b.scrollIntoView({ inline: "center", block: "nearest", behavior: "smooth" });
  renderSongs();
});
$$(".chips.small button").forEach((b) => b.addEventListener("click", () => {
  if (b.dataset.f === "mine" && !S.me) return askName();
  S.filter = b.dataset.f;
  $$(".chips.small button").forEach((x) => x.classList.toggle("on", x === b));
  renderSongs();
}));
$("#songs").addEventListener("click", (e) => {
  const play = e.target.closest("[data-play]");
  if (play) return needMe(() => playNow(Number(play.dataset.play), [S.me.id], "solo"));
  const row = e.target.closest("[data-s]");
  if (row) needMe(() => songSheet(Number(row.dataset.s)));
});

function playNow(songId, players, mode) {
  const busy = !!S.room.now;
  room.send({ type: "play", song_id: songId, player_id: players[0], players, mode });
  closeSheet();
  navigator.vibrate?.(30);
  if (!busy) toast("¡Ahí va! Mirá la tele 🎤");
}

// El tema elegido: cantarlo ya o anotarse, solo o con amigos.
async function songSheet(songId) {
  const song = S.songs.find((s) => s.id === songId);
  if (!song) return;
  S.players = await api("/api/players").catch(() => S.players);
  let mode = "solo", friends = false;
  const mates = new Set();
  const ready = song.status === "ready";
  const render = () => {
    const others = S.players.filter((p) => p.id !== S.me.id);
    const busy = !!S.room.now;
    sheet(`<div class="hero" style="background-image:url('${esc(cover(song))}')"></div>
      <div><small class="g" style="--g:${GCOLORS[song.genre] || "#b9aecb"}">${esc(song.genre || "")}</small><h2>${esc(songName(song))}</h2><p>${esc(songArtist(song))}${song.duration ? ` · ${fmtTime(song.duration)}` : ""}</p></div>
      ${ready ? `<button class="primary huge" id="doPlay">${busy ? "▶ Cantarla después de este" : "▶ Cantar ahora"}</button>` : `<p class="hint">Se está preparando (${Math.round(song.progress * 100)}%). Anotate y arranca sola cuando esté lista.</p>`}
      <button id="doQueue">＋ Anotarme en la cola</button>
      <button class="ghost" id="friends">${friends ? "▾" : "▸"} Con amigos: dueto, batalla, pasar el micro</button>
      ${friends ? `<div class="modes">${Object.entries(MODES).map(([k, m]) => `<button data-mode="${k}" class="${k === mode ? "on" : ""}"><b>${m.label}</b><small>${m.d}</small></button>`).join("")}</div>
      ${mode !== "solo" ? `<p>¿Con quién? ${mode === "duo" ? "(elegí 1)" : "(hasta 3)"}</p><div class="people">${others.map((p) => `<button data-mate="${p.id}" class="${mates.has(p.id) ? "on" : ""}" style="--c:${p.color}">${esc(p.avatar || "")} ${esc(p.name)}</button>`).join("") || "<p>Todavía no hay más jugadores: que se anoten desde su celu.</p>"}</div>` : ""}` : ""}
      <button class="ghost" id="fav">${song.my_favorite ? "★ Quitar de mis favoritas" : "☆ Agregar a mis favoritas"}</button>`);
  };
  render();
  const who = () => {
    if (mode !== "solo" && !mates.size) { toast("Elegí con quién la cantás"); return null; }
    return [S.me.id, ...mates];
  };
  $("#sheet").onclick = async (e) => {
    const m = e.target.closest("[data-mode]"), p = e.target.closest("[data-mate]"), id = e.target.closest("button")?.id;
    if (m) {
      mode = m.dataset.mode;
      if (mode === "duo" && mates.size > 1) mates.clear();
      render();
    } else if (p) {
      const pid = Number(p.dataset.mate);
      if (mates.has(pid)) mates.delete(pid);
      else {
        if (mode === "duo") mates.clear();
        if (mates.size < 3) mates.add(pid);
      }
      render();
    } else if (id === "friends") {
      friends = !friends;
      if (!friends) { mode = "solo"; mates.clear(); }
      render();
    } else if (id === "doPlay") {
      const pl = who();
      if (pl) playNow(songId, pl, mode);
    } else if (id === "doQueue") {
      const pl = who();
      if (!pl) return;
      room.send({ type: "enqueue", song_id: songId, player_id: S.me.id, players: pl, mode });
      closeSheet();
      toast(S.room.now || S.room.queue.length ? "¡Anotado en la cola!" : "¡Anotado! Arranca en unos segundos");
      navigator.vibrate?.(30);
    } else if (id === "fav") {
      await api(`/api/songs/${song.id}/favorite`, { method: "POST", body: { player_id: S.me.id, on: !song.my_favorite } }).catch((err) => toast(err.message));
      song.my_favorite = song.my_favorite ? 0 : 1;
      render();
      renderSongs();
    }
  };
}

// ---------- agregar ----------
$("#addForm").addEventListener("submit", (e) => {
  e.preventDefault();
  needMe(search);
});
async function search() {
  const input = $("#addInput").value.trim();
  if (!input) return;
  $("#results").innerHTML = '<div class="empty">Buscando…</div>';
  try {
    const r = await api("/api/songs", { method: "POST", body: { input, player_id: S.me.id, queue: true } });
    if (r.results) {
      $("#results").innerHTML = r.results.map((x) => `<div class="song">
        <div class="img" style="background-image:url('${esc(x.thumbnail)}')"></div>
        <div class="txt"><div class="t">${esc(x.title)}</div><div class="a">${esc(x.channel)} · ${fmtTime(x.duration)}</div></div>
        <button class="primary" data-url="${esc(x.url)}" data-title="${esc(x.title)}" data-thumb="${esc(x.thumbnail)}">Elegir</button></div>`).join("") || '<div class="empty">Nada en YouTube.</div>';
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
}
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
  e.target.value = ""; // así se puede volver a elegir el mismo
  if (f) needMe(() => upload(f));
});
function upload(f) {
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
}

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
  if (now) {
    const next = queue[0];
    $("#now").innerHTML = `<div class="img" style="background-image:url('${esc(cover(now.song))}')"></div>
      <div class="txt"><small>Sonando ${now.mode && now.mode !== "solo" ? `· ${MODES[now.mode]?.label || ""}` : ""}</small><div class="t">${esc(songName(now.song))}</div><div class="a">${whoHtml(now)}${next ? ` · después: ${esc(songName(next.song))}` : ""}</div></div>
      <button data-c="toggle" aria-label="Pausa">⏯</button><button data-c="skip" aria-label="Terminar">⏭</button>`;
  }
  $("#queue").innerHTML = queue.length ? queue.map((q, i) => {
    const mine = S.me && (q.players || []).includes(S.me.id);
    const ready = q.song?.status === "ready";
    return `<div class="song">
      <div class="img" style="background-image:url('${esc(cover(q.song))}')"></div>
      <div class="txt"><div class="t">${i + 1}. ${esc(songName(q.song))}</div>
        <div class="a">${whoHtml(q)} ${q.mode !== "solo" ? `· ${MODES[q.mode]?.label || ""}` : ""}${ready ? "" : ` · preparándose ${Math.round((q.song?.progress || 0) * 100)}%`}</div></div>
      ${mine ? `<button data-rm="${q.qid}" aria-label="Sacar">✕</button>` : ""}</div>`;
  }).join("") : '<div class="empty">La cola está vacía.<br>Elegí un tema en «Temas» y tocá ▶ para cantarlo.</div>';
  $$("input[data-k]").forEach((el) => {
    const k = el.dataset.k;
    if (document.activeElement !== el && options[k] != null) el.value = options[k];
    el.nextElementSibling.textContent = `${Math.round(el.value * 100)}%`;
  });
  $$("#presets button").forEach((b) => b.classList.toggle("on", b.dataset.preset === options.preset));
  $("#rank").innerHTML = ranking.length ? ranking.map((r, i) => `<div class="song rank">
      <b class="pos">${["🥇", "🥈", "🥉"][i] || i + 1}</b><div class="txt"><div class="t" style="color:${r.color}">${esc(r.avatar || "")} ${esc(r.name)}</div><div class="a">${r.songs} ${r.songs === 1 ? "tema" : "temas"} · mejor ${r.best}</div></div><b>${r.total}</b></div>`).join("")
    : '<div class="empty">Todavía no hay puntajes.</div>';
}
$("#queue").addEventListener("click", (e) => { const b = e.target.closest("[data-rm]"); if (b) room.send({ type: "dequeue", qid: Number(b.dataset.rm) }); });
function control(c, v) {
  if (c === "stop" && !confirm("¿Salir del tema que está sonando?")) return;
  if (c === "skip" && !confirm("¿Terminar el tema que está sonando?")) return;
  room.send({ type: "control", action: c, value: v ?? null });
  navigator.vibrate?.(15);
}
$$(".pad button").forEach((b) => b.addEventListener("click", () => control(b.dataset.c, b.dataset.v ? Number(b.dataset.v) : null)));
$("#now").addEventListener("click", (e) => { const b = e.target.closest("button[data-c]"); if (b) control(b.dataset.c); else showTab("control"); });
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
  } else if (msg.type === "options") {
    S.room.options = { ...S.room.options, ...msg.options };
    renderRoom();
  } else if (msg.type === "song") {
    const i = S.songs.findIndex((s) => s.id === msg.song.id);
    if (i >= 0) {
      const old = S.songs[i], now = (S.songs[i] = { ...old, ...msg.song });
      if (old.genre !== now.genre) renderGenres();
      const row = $(`#songs [data-s="${now.id}"] .a`);
      const same = ["status", "title", "track", "artist", "genre", "thumbnail", "rev", "best_score", "duet"].every((k) => old[k] === now[k]);
      if (!same) renderSongs(); // un simple avance no rehace la lista: cambia el número y listo
      else if (row && now.status !== "ready" && now.status !== "error") row.textContent = `${STATUS[now.status] || now.status} ${Math.round(now.progress * 100)}%`;
      const queued = S.room.queue.filter((q) => q.song?.id === now.id);
      for (const q of queued) q.song = { ...q.song, ...msg.song };
      if (queued.length) renderRoom();
    } else {
      clearTimeout(songsTimer);
      songsTimer = setTimeout(loadSongs, 300);
    }
  } else if (msg.type === "deleted") {
    S.songs = S.songs.filter((s) => s.id !== msg.song_id);
    renderGenres();
    renderSongs();
  } else if (msg.type === "notice") {
    toast(msg.text);
  }
}, (ok) => {
  $("#net").hidden = ok;
  if (ok) { room.send({ type: "hello", role: "phone" }); loadSongs(); }
});

api("/api/info").then((i) => { S.info = i; renderMe(); }).catch(() => {});
renderMe();
if (!S.me) askName();
