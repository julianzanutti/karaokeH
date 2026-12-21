// Utilidades compartidas por la tele y los celulares.
export const $ = (s, el = document) => el.querySelector(s);
export const $$ = (s, el = document) => [...el.querySelectorAll(s)];

export async function api(path, opts = {}) {
  const init = { ...opts, headers: { "Content-Type": "application/json", ...(opts.headers || {}) } };
  if (init.body && typeof init.body !== "string") init.body = JSON.stringify(init.body);
  const r = await fetch(path, init);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || `Error ${r.status}`);
  return data;
}

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

export function fmtTime(s) {
  s = Math.max(0, Math.floor(s || 0));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export const STATUS_ORDER = ["queued", "downloading", "separating", "lyrics", "pitch", "ready", "error"];
export const STATUS = {
  queued: "En cola",
  downloading: "Bajando",
  separating: "Separando pistas",
  lyrics: "Letra",
  pitch: "Notas",
  ready: "Lista",
  error: "Error",
};

export function songName(s) {
  if (!s) return "";
  return s.track ? s.track : s.title;
}
export function songArtist(s) {
  return s?.artist || "";
}
export function cover(s) {
  if (s?.thumbnail) return s.thumbnail;
  if (s?.youtube_id) return `https://i.ytimg.com/vi/${s.youtube_id}/hqdefault.jpg`;
  return placeholder(songName(s) || "?", s?.id || 0);
}

// portada generada para los temas propios sin imagen (un degradé con las iniciales)
const PH = ["#ff3d7f", "#7b5cff", "#3dd6ff", "#ffd23d", "#5dff9b", "#ff8a3d"];
export function placeholder(text, seed = 0) {
  const a = PH[seed % PH.length], b = PH[(seed + 2) % PH.length];
  const ini = String(text).split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 100"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect width="160" height="100" fill="url(#g)"/><text x="80" y="64" font-family="Bahnschrift,Segoe UI,sans-serif" font-weight="700" font-size="40" fill="rgba(255,255,255,.9)" text-anchor="middle">${ini.replace(/[<&"]/g, "")}</text></svg>`;
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
}

// WebSocket de la sala con reconexión automática.
export function connectRoom(onMessage, onStatus = () => {}) {
  let ws;
  let retry = 500;
  const pending = [];
  function open() {
    ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
    ws.onopen = () => {
      retry = 500;
      onStatus(true);
      // lo que se tocó hace rato no vale: "pausa" o "cantar ahora" ejecutado un minuto después molesta
      for (const p of pending.splice(0)) if (Date.now() - p.t < 8000) ws.send(p.data);
    };
    ws.onmessage = (e) => onMessage(JSON.parse(e.data));
    ws.onclose = () => {
      onStatus(false);
      setTimeout(open, retry);
      retry = Math.min(retry * 2, 5000);
    };
  }
  open();
  return {
    send(msg) {
      const data = JSON.stringify(msg);
      if (ws && ws.readyState === 1) ws.send(data);
      else pending.push({ data, t: Date.now() });
    },
    open: () => !!ws && ws.readyState === 1,
    // sonido: si la red no da abasto se descarta lo viejo (mejor un corte que ir cada vez más atrasado)
    sendBinary(buf) {
      if (ws && ws.readyState === 1 && ws.bufferedAmount < 24000) ws.send(buf);
    },
  };
}

export function toast(msg, ms = 3000) {
  let box = $("#toasts");
  if (!box) {
    box = document.createElement("div");
    box.id = "toasts";
    document.body.append(box);
  }
  const t = document.createElement("div");
  t.className = "toast";
  t.textContent = msg;
  box.append(t);
  setTimeout(() => t.classList.add("out"), ms);
  setTimeout(() => t.remove(), ms + 400);
}

// Mezclas rápidas. "guide" = voz principal, "backing" = coros (si el tema los tiene separados).
export const MIX_PRESETS = {
  karaoke: { label: "🎤 Karaoke", hint: "Sin voz (queda una guía bajita)" },
  sin_voz: { label: "🎸 Solo instrumentos", hint: "Nada de voz" },
  solo_voz: { label: "🗣 Solo voz", hint: "Sin instrumentos" },
  original: { label: "🎵 Original", hint: "Como el tema original" },
  sin_bateria: { label: "🥁 Sin batería", hint: "Para tocar la batería encima" },
  con_coros: { label: "👥 Karaoke con coros", hint: "Sin voz principal, con coros" },
};
export function presetMix(name, guideDefault = 0.15) {
  const all = { guide: 1, backing: 1, drums: 1, bass: 1, other: 1 };
  switch (name) {
    case "karaoke": return { ...all, guide: guideDefault, backing: guideDefault };
    case "sin_voz": return { ...all, guide: 0, backing: 0 };
    case "solo_voz": return { guide: 1, backing: 1, drums: 0, bass: 0, other: 0 };
    case "sin_bateria": return { ...all, guide: guideDefault, backing: guideDefault, drums: 0 };
    case "con_coros": return { ...all, guide: guideDefault, backing: 1 };
    default: return all;
  }
}
