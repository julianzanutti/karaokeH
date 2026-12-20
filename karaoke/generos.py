"""Género de un tema, para filtrar el catálogo: primero por artistas conocidos y si no, preguntándole a iTunes.

Son pocos géneros y en castellano, pensados para una noche de karaoke en Argentina (no los 400 de las tiendas)."""
from __future__ import annotations

import json
import re
import logging
import unicodedata
import urllib.parse
import urllib.request

log = logging.getLogger("karaoke.generos")

GENRES = ["Cumbia", "Cuarteto", "Romántica", "Pop latino", "Rock nacional", "Rock", "Pop", "Tropical", "Ranchera",
          "Folklore", "Tango", "Reggaetón", "Electrónica", "Infantil", "Otros"]

ARTISTS = {
    "Cumbia": ["gilda", "los palmeras", "karina", "la delio valdez", "los angeles azules", "grupo sombras", "rafaga",
               "selena", "damas gratis", "pibes chorros", "los charros", "amar azul", "antonio rios", "leo mattioli",
               "la nueva luna", "agapornis", "ke personajes", "los del fuego", "la base musical", "grupo frontera",
               "rodrigo tapari", "nene malo", "joe luciano", "los totora", "mala fama", "commanche", "los wachiturros"],
    "Cuarteto": ["la mona jimenez", "rodrigo", "luck ra", "ulises bueno", "jean carlos", "q' lokura", "q lokura",
                 "la konga", "chebere", "trulala", "banda xxi", "walter olmos", "sabroso", "damian cordoba"],
    "Romántica": ["sandro", "pimpinela", "cristian castro", "jose jose", "sergio denis", "son by four", "luis miguel",
                  "estela raval", "camilo sesto", "roberto carlos", "jose luis perales", "rocio jurado", "raphael",
                  "leonardo favio", "palito ortega", "dyango", "marco antonio solis", "ricardo montaner",
                  "chayanne", "alejandro fernandez", "luis fonsi", "franco de vita", "carlos rivera", "abel pintos"],
    "Pop latino": ["diego torres", "thalia", "gloria trevi", "shakira", "ricky martin", "juanes", "reik", "sin bandera",
                   "camila", "jesse & joy", "jesse y joy", "laura pausini", "alejandro sanz", "david bisbal",
                   "enrique iglesias", "paulina rubio", "lali", "tini", "maria becerra", "abba"],
    "Rock nacional": ["soda stereo", "gustavo cerati", "los autenticos decadentes", "vicentico", "los fabulosos cadillacs",
                      "charly garcia", "fito paez", "andres calamaro", "los enanitos verdes", "patricio rey",
                      "indio solari", "la renga", "los piojos", "babasonicos", "virus", "los redondos", "divididos",
                      "spinetta", "joaquin sabina", "manu chao", "los abuelos de la nada", "miguel mateos", "ciro"],
    "Tropical": ["celia cruz", "marc anthony", "juan luis guerra", "gilberto santa rosa", "la sonora dinamita",
                 "carlos vives", "grupo niche", "oscar d'leon", "elvis crespo", "hector lavoe"],
    "Ranchera": ["rocio durcal", "joan sebastian", "vicente fernandez", "juan gabriel", "pedro infante",
                 "jorge negrete", "ana gabriel", "lucero"],
    "Folklore": ["soledad", "los nocheros", "chaqueno palavecino", "mercedes sosa", "los tekis", "abel pintos folklore",
                 "jorge rojas", "los manseros santiaguenos", "los chalchaleros", "facundo toro"],
    "Tango": ["carlos gardel", "astor piazzolla", "julio sosa", "adriana varela"],
}

# géneros de iTunes (en inglés y en castellano) -> los de acá
ITUNES = {"cumbia": "Cumbia", "cuarteto": "Cuarteto", "tropical": "Tropical", "salsa": "Tropical", "merengue": "Tropical",
          "bachata": "Tropical", "regional mexicano": "Ranchera", "regional mexican": "Ranchera", "ranchera": "Ranchera",
          "mariachi": "Ranchera", "folk": "Folklore", "folclore": "Folklore", "tango": "Tango", "urbano latino": "Reggaetón",
          "urban latin": "Reggaetón", "reggaeton": "Reggaetón", "rock en español": "Rock nacional",
          "rock alternativo latino": "Rock nacional", "latin rock": "Rock nacional", "rock y alternativo": "Rock nacional",
          "balada": "Romántica", "baladas y boleros": "Romántica", "pop latino": "Pop latino", "latin pop": "Pop latino",
          "latino": "Pop latino", "latin": "Pop latino", "rock": "Rock", "alternative": "Rock", "alternativa": "Rock",
          "metal": "Rock", "hard rock": "Rock", "pop": "Pop", "dance": "Electrónica", "electronic": "Electrónica",
          "electrónica": "Electrónica", "children's music": "Infantil", "infantil": "Infantil", "música infantil": "Infantil"}


def plain(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c)).strip()


def by_artist(artist: str) -> str:
    a = plain(artist)
    if not a:
        return ""
    # el nombre entero, o seguido de otro artista ("Soda Stereo feat. ...", "Los Palmeras, ..."); un nombre de varias
    # palabras también adentro ("La Mona Jiménez"). Nunca un pedazo: "Selena Gomez" no es Selena, ni "Camila Cabello" Camila.
    parts = [p.strip() for p in re.split(r",|&|\+|/| feat\.? | ft\.? | featuring ", a)]
    for genre, names in ARTISTS.items():
        for n in names:
            if n in parts or (" " in n and len(n) > 5 and f" {n} " in f" {a} "):
                return genre
    return ""


ITUNES = {plain(k): v for k, v in ITUNES.items()}  # iTunes en castellano trae tildes: se comparan sin ellas


def from_itunes(artist: str, track: str, timeout: float = 6) -> str:
    q = urllib.parse.urlencode({"term": f"{artist} {track}".strip(), "entity": "song", "limit": 3, "country": "AR"})
    try:
        with urllib.request.urlopen(f"https://itunes.apple.com/search?{q}", timeout=timeout) as r:
            data = json.load(r)
    except Exception as e:  # noqa: BLE001 — sin internet o iTunes caído: queda sin género
        log.info("iTunes no contestó (%s)", e)
        return ""
    for item in data.get("results") or []:
        g = plain(item.get("primaryGenreName") or "")
        if g in ITUNES:
            return ITUNES[g]
    return ""


def guess(artist: str, track: str) -> str:
    return by_artist(artist) or from_itunes(artist, track)
