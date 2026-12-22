"""El cifrado de un tema en un PDF para imprimir o llevar en el celular: en el tono y con la cejilla que se eligieron,
y con las correcciones del músico. Si el tema no tiene cifrado de internet, se arma con la letra y los acordes del
audio, cada acorde sobre la palabra en la que cambia."""
from __future__ import annotations

import html
from pathlib import Path

from .musico import Chords


def from_lyrics(ch: Chords, lines: list[dict], offset: float = 0.0) -> list[dict]:
    """Renglones {kind, text, t, chords: [{col, n}]} como los de un cifrado, hechos con los tiempos."""
    out: list[dict] = []
    parts = list(ch.sections)
    segs = [(s["t"] - offset, s["show"]) for s in ch.segs if s["n"] != "N"]
    prev = 0.0
    for ln in lines:
        while parts and parts[0][0] <= ln["start"] + 0.01:
            t, name = parts.pop(0)
            out.append({"kind": "section", "text": name, "t": t, "chords": []})
        loose = [(t, n) for t, n in segs if prev <= t < ln["start"] - 0.25]
        if loose:  # lo que suena sin letra
            out.append({"kind": "chords", "text": "", "t": loose[0][0], "chords": _spread([(0, n) for _, n in loose])})
        text, cols = "", []
        words = ln.get("words") or [{"w": ln["text"], "start": ln["start"], "end": ln["end"]}]
        for w in words:
            cols.append((w.get("start", ln["start"]), len(text)))
            text += w["w"] + " "
        put = []
        for t, n in segs:
            if ln["start"] - 0.25 <= t < ln["end"]:
                put.append((max((c for s, c in cols if s <= t + 0.25), default=0), n))
        prev = max(prev, ln["end"])
        out.append({"kind": "sung" if put else "lyric", "text": text.rstrip(), "t": ln["start"], "chords": _spread(put)})
    tail = [(t, n) for t, n in segs if t >= prev]
    for t, name in parts:
        out.append({"kind": "section", "text": name, "t": t, "chords": []})
    if tail:
        out.append({"kind": "chords", "text": "", "t": tail[0][0], "chords": _spread([(0, n) for _, n in tail])})
    return out


def _spread(put: list[tuple[int, str]]) -> list[dict]:
    """Que dos acordes no se pisen: el segundo se corre a la derecha."""
    out, free = [], 0
    for col, n in put:
        col = max(col, free)
        out.append({"col": col, "n": n})
        free = col + len(n) + 1
    return out


def _over(chords: list[dict]) -> str:
    s = ""
    for c in chords:
        s = s.ljust(c["col"]) + ("" if not s or c["col"] > len(s) or s.endswith(" ") else " ") + c["n"]
    return s


def page(title: str, artist: str, ch: Chords, rows: list[dict]) -> str:
    info = [x for x in (f"Tono {ch.key}" if ch.key else "", f"{round(ch.bpm)} bpm" if ch.bpm else "",
                        f"compás de {ch.meter}" if ch.meter != 4 else "",
                        f"cejilla en el {ch.capo} (los acordes son los que suenan)" if ch.capo else "") if x]
    out = [f"<h1>{html.escape(title)}</h1><p>{html.escape(artist)}</p><p class='i'>{html.escape(' · '.join(info))}</p>"]
    for r in rows:
        if r["kind"] == "section":
            out.append(f"<h3>{html.escape(r['text'])}</h3>")
            continue
        body = ""
        if r["chords"]:
            for chunk in _wrap(r):
                body += f"<b>{html.escape(_over(chunk['chords']))}</b>\n" if chunk["chords"] else ""
                body += html.escape(chunk["text"]) + "\n" if chunk["text"].strip() else ""
        elif r["text"].strip():
            body = html.escape(r["text"]) + "\n"
        out.append(f"<pre>{body.rstrip(chr(10)) or '&nbsp;'}</pre>")
    src = (ch.source or {}).get("site")
    out.append(f"<p class='i'>{'Cifrado de ' + html.escape(src) + ', acomodado' if src else 'Hecho'} con KaraokeH</p>")
    return "".join(out)


def _wrap(r: dict, width: int = 78) -> list[dict]:
    """Un renglón muy largo se corta en varios, con sus acordes."""
    text = r["text"] if r["kind"] in ("sung", "lyric") else r.get("bare", "")
    full = max([len(text)] + [c["col"] + len(c["n"]) for c in r["chords"]])
    if full <= width:
        return [{"text": text, "chords": r["chords"]}]
    out, a = [], 0
    while a < full:
        b = a + width
        if b < full:
            cut = [i for i in range(a + width // 2, b + 1) if text[i: i + 1] in (" ", "")
                   and not any(c["col"] < i < c["col"] + len(c["n"]) for c in r["chords"])]
            b = cut[-1] if cut else b
        out.append({"text": text[a:b], "chords": [{"col": c["col"] - a, "n": c["n"]} for c in r["chords"] if a <= c["col"] < b]})
        a = b
    return out


CSS = """h1 { font-size: 20pt; margin: 0 } p { font-size: 11pt; margin: 0 } .i { color: #666; font-size: 9pt; margin-bottom: 8px }
h3 { font-size: 11pt; margin-top: 12px; margin-bottom: 2px; color: #a0144a } pre { font-family: %s; font-size: 10pt; margin: 0 }
b { color: #a0144a }"""


def save(out: Path, title: str, artist: str, ch: Chords, lines: list[dict], offset: float, mono: str) -> Path:
    from PySide6.QtCore import QMarginsF, QSizeF
    from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

    rows = ch.sheet or from_lyrics(ch, lines, offset)
    if not any(r["chords"] for r in rows):
        raise RuntimeError("Este tema todavía no tiene acordes")
    out.parent.mkdir(parents=True, exist_ok=True)
    pdf = QPdfWriter(str(out))
    pdf.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                  QMarginsF(15, 14, 15, 14), QPageLayout.Unit.Millimeter))
    pdf.setTitle(title)
    pdf.setResolution(96)
    doc = QTextDocument()
    doc.documentLayout().setPaintDevice(pdf)
    doc.setDefaultStyleSheet(CSS % mono)
    doc.setHtml(page(title, artist, ch, rows))
    doc.setPageSize(QSizeF(pdf.width(), pdf.height()))
    doc.print_(pdf)
    return out
