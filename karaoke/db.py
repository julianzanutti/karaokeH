"""Base de datos SQLite: canciones, jugadores, favoritos y puntajes."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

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
        rows = self._q("SELECT * FROM songs WHERE id = ?", (song_id,))
        return _song_out(rows[0]) if rows else None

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
        sql = "SELECT s.*, " + (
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
        return self._x(
            "INSERT INTO scores (song_id, player_id, score, mode, difficulty, perf, details, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (song_id, player_id, int(score), mode, difficulty, perf, json.dumps(details or {}, ensure_ascii=False),
             time.time()),
        )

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
