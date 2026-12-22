"""Base de datos SQLite: canciones, jugadores, favoritos, puntajes, listas de temas y lo que se practicó."""
from __future__ import annotations

import datetime
import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    youtube_id TEXT UNIQUE,
    url TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    artist TEXT NOT NULL DEFAULT '',
    track TEXT NOT NULL DEFAULT '',
    duration REAL NOT NULL DEFAULT 0,
    thumbnail TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'queued',
    progress REAL NOT NULL DEFAULT 0,
    stage TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '',
    lyrics_source TEXT NOT NULL DEFAULT '',
    lyrics_offset REAL NOT NULL DEFAULT 0,
    language TEXT NOT NULL DEFAULT '',
    favorite INTEGER NOT NULL DEFAULT 0,
    play_count INTEGER NOT NULL DEFAULT 0,
    last_played REAL NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS players (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    color TEXT NOT NULL DEFAULT '#ff3d7f',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS favorites (
    player_id INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    song_id INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    PRIMARY KEY (player_id, song_id)
);
CREATE TABLE IF NOT EXISTS scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    song_id INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    player_id INTEGER REFERENCES players(id) ON DELETE SET NULL,
    score INTEGER NOT NULL,
    created_at REAL NOT NULL
);
-- 4.0: listas de temas (un ensayo, un show, una fiesta). key y tempo vacíos = como esté el tema
CREATE TABLE IF NOT EXISTS lists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS list_songs (
    list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    pos INTEGER NOT NULL,
    song_id INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    key INTEGER,
    tempo REAL,
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (list_id, pos)
);
-- 4.0: cuánto se practicó cada tema, por día (el día de esta PC) y por instrumento
CREATE TABLE IF NOT EXISTS practice (
    song_id INTEGER NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
    day TEXT NOT NULL,
    instrument TEXT NOT NULL DEFAULT '',
    seconds REAL NOT NULL DEFAULT 0,
    tempo REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (song_id, day, instrument)
);
"""

# Columnas agregadas en la 2.0: se suman solas a una base de la 1.0 (no se borra nada).
MIGRATIONS = {
    "songs": {
        "options": "TEXT NOT NULL DEFAULT '{}'",  # ajustes propios del tema: tono, velocidad, recorte, mezcla
        "duet": "INTEGER NOT NULL DEFAULT 0",  # la letra tiene partes de dueto
        "source": "TEXT NOT NULL DEFAULT 'youtube'",  # youtube | file
        # 3.0
        "avail": "REAL NOT NULL DEFAULT 0",  # si se puede cantar a medio hacer: segundos de voz listos (0 = todo)
        "done": "INTEGER NOT NULL DEFAULT 1",  # 0 = todavía falta algún retoque (batería, coros...)
        "rev": "INTEGER NOT NULL DEFAULT 0",  # cambia cuando cambian la letra o las notas
        # 3.2: para músicos
        "chords": "TEXT NOT NULL DEFAULT ''",  # '' sin analizar | web (cifrado de internet) | audio | none
        "bpm": "REAL NOT NULL DEFAULT 0",
        "song_key": "TEXT NOT NULL DEFAULT ''",  # tonalidad, ej. "Bm"
        # 3.3
        "genre": "TEXT NOT NULL DEFAULT ''",  # Cumbia, Pop latino, Balada... (lo adivina al bajarlo; se puede cambiar)
    },
    "players": {
        "avatar": "TEXT NOT NULL DEFAULT ''",
        # 4.0: la nota más grave y la más aguda que canta (MIDI); 0 = todavía no se sabe
        "lo": "REAL NOT NULL DEFAULT 0",
        "hi": "REAL NOT NULL DEFAULT 0",
    },
    "scores": {
        "mode": "TEXT NOT NULL DEFAULT 'solo'",
        "difficulty": "TEXT NOT NULL DEFAULT 'normal'",
        "perf": "TEXT NOT NULL DEFAULT ''",  # misma actuación (dueto o batalla) = mismo id
        "details": "TEXT NOT NULL DEFAULT '{}'",
    },
}

SONG_FIELDS = {
    "url", "title", "artist", "track", "duration", "thumbnail", "status", "progress", "stage", "error",
    "lyrics_source", "lyrics_offset", "language", "favorite", "play_count", "last_played", "youtube_id",
    "options", "duet", "source", "avail", "done", "rev", "chords", "bpm", "song_key", "genre",
}
# lo que se practicó de cada tema (sale del índice: con 1000 temas y dos meses de práctica suma 30 ms a la lista)
PRACTICED = """COALESCE((SELECT SUM(seconds) FROM practice WHERE song_id = s.id), 0) AS practice_s,
               COALESCE((SELECT MAX(day) FROM practice WHERE song_id = s.id), '') AS practice_last"""
PLAYER_COLORS = ["#ff3d7f", "#3dd6ff", "#ffd23d", "#5dff9b", "#b43dff", "#ff8a3d", "#3dffb4", "#ff3df2"]
AVATARS = ["🎤", "🎸", "🥁", "🎹", "🎷", "🦊", "🐱", "🐸", "🦄", "🐙", "👽", "🤖", "🔥", "⭐", "🌈", "💎"]


def _song_out(row: dict[str, Any]) -> dict[str, Any]:
    try:
        row["options"] = json.loads(row.get("options") or "{}")
    except (TypeError, ValueError):
        row["options"] = {}
    return row


class DB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA journal_mode = WAL")
        # Con FULL cada avance de un tema esperaba al disco con el candado tomado, y por ese mismo candado pasa la sala
        # (y detrás la voz de los celulares). Con WAL no hay riesgo de romper la base: un corte de luz pierde lo último.
        self.conn.execute("PRAGMA synchronous = NORMAL")
        self.conn.executescript(SCHEMA)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        for table, cols in MIGRATIONS.items():
            have = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            for col, decl in cols.items():
                if col not in have:
                    self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        # los jugadores de la 1.0 no tenían ícono: se les asigna uno
        for r in self.conn.execute("SELECT id FROM players WHERE avatar = ''").fetchall():
            self.conn.execute("UPDATE players SET avatar = ? WHERE id = ?", (AVATARS[(r["id"] - 1) % len(AVATARS)], r["id"]))
        self.conn.execute("CREATE INDEX IF NOT EXISTS scores_song ON scores(song_id, score DESC)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS scores_time ON scores(created_at)")

    def _q(self, sql: str, args: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, args).fetchall()]

    def _many(self, *steps: tuple[str, list[tuple]]) -> None:
        """Varios cambios juntos: o quedan todos o ninguno."""
        with self._lock, self.conn:
            for sql, rows in steps:
                self.conn.executemany(sql, rows)

    def _x(self, sql: str, args: tuple = ()) -> int:
        with self._lock:
            cur = self.conn.execute(sql, args)
            self.conn.commit()
            return cur.lastrowid or cur.rowcount

    # ---- canciones ----
    def add_song(self, url: str, youtube_id: str | None, title: str = "", source: str = "youtube") -> tuple[int, bool]:
        """Devuelve (id, creada). Si el video ya está en el catálogo, devuelve el existente."""
        if youtube_id:
            found = self._q("SELECT id FROM songs WHERE youtube_id = ?", (youtube_id,))
            if found:
                return found[0]["id"], False
        sid = self._x(
            "INSERT INTO songs (url, youtube_id, title, source, created_at, done) VALUES (?, ?, ?, ?, ?, 0)",
            (url, youtube_id, title, source, time.time()),
        )
        return sid, True

    def get_song(self, song_id: int) -> dict[str, Any] | None:
        return self.get_songs([song_id]).get(song_id)

    def get_songs(self, ids: Iterable[int]) -> dict[int, dict[str, Any]]:
        """Varios temas de una (la cola de la noche puede tener una lista entera): {id: tema}."""
        ids = tuple(ids)
        rows = self._q(f"SELECT s.*, {PRACTICED} FROM songs s WHERE s.id IN ({', '.join('?' * len(ids))})", ids) if ids else []
        return {r["id"]: _song_out(r) for r in rows}

    def update_song(self, song_id: int, **fields: Any) -> None:
        bad = set(fields) - SONG_FIELDS
        if bad:
            raise ValueError(f"campos desconocidos: {bad}")
        if not fields:
            return
        if isinstance(fields.get("options"), dict):
            fields["options"] = json.dumps(fields["options"], ensure_ascii=False)
        cols = ", ".join(f"{k} = ?" for k in fields)
        self._x(f"UPDATE songs SET {cols} WHERE id = ?", (*fields.values(), song_id))

    def delete_song(self, song_id: int) -> None:
        self._x("DELETE FROM songs WHERE id = ?", (song_id,))

    def list_songs(self, query: str = "", player_id: int | None = None, only_ready: bool = False,
                   favorites_only: bool = False) -> list[dict[str, Any]]:
        sql = f"SELECT s.*, {PRACTICED}, " + (
            "EXISTS(SELECT 1 FROM favorites f WHERE f.song_id = s.id AND f.player_id = ?) AS my_favorite"
            if player_id else "0 AS my_favorite"
        ) + """, (SELECT MAX(score) FROM scores sc WHERE sc.song_id = s.id) AS best_score,
               (SELECT p.name FROM scores sc JOIN players p ON p.id = sc.player_id WHERE sc.song_id = s.id
                ORDER BY sc.score DESC LIMIT 1) AS best_name
               FROM songs s WHERE 1=1"""
        args: list[Any] = [player_id] if player_id else []
        if query:
            for word in query.split():
                sql += " AND (s.title LIKE ? OR s.artist LIKE ? OR s.track LIKE ? OR s.genre LIKE ?)"
                args += [f"%{word}%"] * 4
        if only_ready:
            sql += " AND s.status = 'ready'"
        if favorites_only:
            if player_id:
                sql += " AND EXISTS(SELECT 1 FROM favorites f WHERE f.song_id = s.id AND f.player_id = ?)"
                args.append(player_id)
            else:
                sql += " AND s.favorite = 1"
        sql += " ORDER BY s.favorite DESC, s.artist COLLATE NOCASE, s.track COLLATE NOCASE, s.title COLLATE NOCASE"
        return [_song_out(r) for r in self._q(sql, tuple(args))]

    def pending_songs(self) -> list[dict[str, Any]]:
        return [_song_out(r) for r in self._q("SELECT * FROM songs WHERE status != 'error' AND (status != 'ready' OR done = 0) ORDER BY id")]

    def mark_played(self, song_id: int) -> None:
        self._x("UPDATE songs SET play_count = play_count + 1, last_played = ? WHERE id = ?", (time.time(), song_id))

    # ---- jugadores ----
    def get_or_create_player(self, name: str) -> dict[str, Any]:
        name = " ".join(name.split())[:24]
        if not name:
            raise ValueError("nombre vacío")
        rows = self._q("SELECT * FROM players WHERE name = ?", (name,))
        if rows:
            return rows[0]
        n = self._q("SELECT COUNT(*) AS n FROM players")[0]["n"]
        pid = self._x(
            "INSERT INTO players (name, color, avatar, created_at) VALUES (?, ?, ?, ?)",
            (name, PLAYER_COLORS[n % len(PLAYER_COLORS)], AVATARS[n % len(AVATARS)], time.time()),
        )
        return self._q("SELECT * FROM players WHERE id = ?", (pid,))[0]

    def list_players(self) -> list[dict[str, Any]]:
        return self._q("SELECT * FROM players ORDER BY name COLLATE NOCASE")

    def get_player(self, player_id: int) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM players WHERE id = ?", (player_id,))
        return rows[0] if rows else None

    def update_player(self, player_id: int, **fields: Any) -> dict[str, Any] | None:
        clean: dict[str, Any] = {}
        if "name" in fields:
            name = " ".join(str(fields["name"]).split())[:24]
            if not name:
                raise ValueError("nombre vacío")
            other = self._q("SELECT id FROM players WHERE name = ? AND id != ?", (name, player_id))
            if other:
                raise ValueError("Ya hay alguien con ese nombre")
            clean["name"] = name
        if "avatar" in fields:
            clean["avatar"] = str(fields["avatar"])[:8]
        if "color" in fields and str(fields["color"]).startswith("#") and len(str(fields["color"])) in (4, 7):
            clean["color"] = str(fields["color"])
        if clean:
            cols = ", ".join(f"{k} = ?" for k in clean)
            self._x(f"UPDATE players SET {cols} WHERE id = ?", (*clean.values(), player_id))
        return self.get_player(player_id)

    def delete_player(self, player_id: int) -> None:
        self._x("DELETE FROM players WHERE id = ?", (player_id,))

    def set_favorite(self, player_id: int, song_id: int, on: bool) -> None:
        if on:
            self._x("INSERT OR IGNORE INTO favorites (player_id, song_id) VALUES (?, ?)", (player_id, song_id))
        else:
            self._x("DELETE FROM favorites WHERE player_id = ? AND song_id = ?", (player_id, song_id))

    # ---- puntajes ----
    def add_score(self, song_id: int, player_id: int | None, score: int, mode: str = "solo",
                  difficulty: str = "normal", perf: str = "", details: dict[str, Any] | None = None) -> int:
        if player_id and details:
            self._heard(player_id, details.get("lo"), details.get("hi"))
        return self._x(
            "INSERT INTO scores (song_id, player_id, score, mode, difficulty, perf, details, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (song_id, player_id, int(score), mode, difficulty, perf, json.dumps(details or {}, ensure_ascii=False),
             time.time()),
        )

    def _heard(self, player_id: int, lo: Any, hi: Any) -> None:
        """El registro del que canta se va acomodando de a poco: un tema raro no lo cambia de golpe."""
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in (lo, hi)) or not 20 <= lo < hi <= 100:
            return
        self._x("""UPDATE players SET lo = ROUND(CASE WHEN hi > 0 THEN 0.7 * lo + 0.3 * ? ELSE ? END, 2),
                   hi = ROUND(CASE WHEN hi > 0 THEN 0.7 * hi + 0.3 * ? ELSE ? END, 2) WHERE id = ?""",
                (lo, lo, hi, hi, player_id))

    def best_score(self, song_id: int) -> int:
        rows = self._q("SELECT MAX(score) AS m FROM scores WHERE song_id = ?", (song_id,))
        return int(rows[0]["m"] or 0)

    def song_scores(self, song_id: int, limit: int = 10) -> list[dict[str, Any]]:
        return self._q(
            """SELECT sc.id, sc.score, sc.mode, sc.difficulty, sc.created_at, p.name, p.color, p.avatar
               FROM scores sc LEFT JOIN players p ON p.id = sc.player_id
               WHERE sc.song_id = ? ORDER BY sc.score DESC LIMIT ?""",
            (song_id, limit),
        )

    def ranking(self, since: float = 0) -> list[dict[str, Any]]:
        return self._q(
            """SELECT p.id AS player_id, p.name, p.color, p.avatar, COUNT(sc.id) AS songs, SUM(sc.score) AS total,
                      MAX(sc.score) AS best, CAST(AVG(sc.score) AS INTEGER) AS average
               FROM scores sc JOIN players p ON p.id = sc.player_id
               WHERE sc.created_at >= ? GROUP BY p.id ORDER BY total DESC""",
            (since,),
        )

    def recent_scores(self, since: float = 0, limit: int = 30) -> list[dict[str, Any]]:
        return self._q(
            """SELECT sc.*, p.name, p.color, p.avatar, s.title, s.artist, s.track FROM scores sc
               LEFT JOIN players p ON p.id = sc.player_id JOIN songs s ON s.id = sc.song_id
               WHERE sc.created_at >= ? ORDER BY sc.created_at DESC LIMIT ?""",
            (since, limit),
        )

    # ---- listas de temas ----
    def lists(self, list_id: int | None = None) -> list[dict[str, Any]]:
        """Las listas con sus temas en orden; primero la que se tocó último."""
        with self._lock:
            out = self._q("SELECT id, name, updated_at FROM lists WHERE ?1 IS NULL OR id = ?1"
                          " ORDER BY updated_at DESC, id DESC", (list_id,))
            songs = self._q("SELECT list_id, song_id, key, tempo, note FROM list_songs WHERE ?1 IS NULL OR list_id = ?1"
                            " ORDER BY list_id, pos", (list_id,))
        by_id: dict[int, dict[str, Any]] = {x["id"]: {**x, "songs": []} for x in out}
        for r in songs:
            by_id[r.pop("list_id")]["songs"].append(r)
        return list(by_id.values())

    def get_list(self, list_id: int) -> dict[str, Any] | None:
        return next(iter(self.lists(list_id)), None)

    def add_list(self, name: str, songs: list[dict[str, Any]]) -> dict[str, Any]:
        now = time.time()
        lid = self._x("INSERT INTO lists (name, created_at, updated_at) VALUES (?, ?, ?)", (name, now, now))
        return self.update_list(lid, songs=songs)

    def update_list(self, list_id: int, name: str | None = None, songs: list[dict[str, Any]] | None = None
                    ) -> dict[str, Any] | None:
        """songs reemplaza el orden entero. Los temas que ya no están en el catálogo se saltean."""
        steps: list[tuple[str, list[tuple]]] = [("UPDATE lists SET updated_at = ? WHERE id = ?", [(time.time(), list_id)])]
        if name is not None:
            steps.append(("UPDATE lists SET name = ? WHERE id = ?", [(name, list_id)]))
        if songs is not None:
            steps.append(("DELETE FROM list_songs WHERE list_id = ?", [(list_id,)]))
            steps.append(("""INSERT INTO list_songs (list_id, pos, song_id, key, tempo, note)
                             SELECT ?, ?, id, ?, ?, ? FROM songs WHERE id = ?""",
                          [(list_id, i, x["key"], x["tempo"], x["note"], x["song_id"]) for i, x in enumerate(songs)]))
        self._many(*steps)
        return self.get_list(list_id)

    def delete_list(self, list_id: int) -> None:
        self._x("DELETE FROM lists WHERE id = ?", (list_id,))

    # ---- práctica ----
    def add_practice(self, song_id: int, seconds: float, instrument: str = "", tempo: float = 1.0, day: str = "") -> None:
        """Suma al día de hoy; de la velocidad queda la más alta a la que se llegó."""
        self._x("""INSERT INTO practice (song_id, day, instrument, seconds, tempo) VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT (song_id, day, instrument) DO UPDATE
                   SET seconds = seconds + excluded.seconds, tempo = MAX(tempo, excluded.tempo)""",
                (song_id, day or datetime.date.today().isoformat(), instrument, seconds, tempo))

    def practice(self, days: int = 30) -> dict[str, Any]:
        """Lo practicado en los últimos días (hoy incluido): por día, por tema y en total."""
        since = ((datetime.date.today() - datetime.timedelta(days=days - 1)).isoformat(),)
        by_day = self._q("SELECT day, SUM(seconds) AS seconds FROM practice WHERE day >= ? GROUP BY day ORDER BY day", since)
        songs = self._q("""SELECT song_id, SUM(seconds) AS seconds, MAX(day) AS last, MAX(tempo) AS tempo FROM practice
                           WHERE day >= ? GROUP BY song_id ORDER BY seconds DESC""", since)
        return {"days": by_day, "songs": songs, "total": sum(d["seconds"] for d in by_day)}
