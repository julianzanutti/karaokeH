import QtQuick

Dialog {
    id: m
    property int sid
    property var v: null
    boxWidth: 760
    function load() { v = app.songInfo(sid); heading = v.title }
    Component.onCompleted: load()
    component Opt: Btn { width: parent.width; size: 28 }
    Opt { text: app.appMode === "ensayo" ? "Cantar o tocar" : "Cantar"; icon: 0xE720; primary: true; preferred: true; visible: !!m.v && m.v.ready; onActivated: { m.done(undefined); ui.sing(m.sid) } }
    Opt { text: "Reintentar"; icon: 0xE72C; primary: true; preferred: true; visible: !!m.v && m.v.status === "error"; onActivated: { app.call("POST", "/api/songs/" + m.sid + "/retry", {}, () => {}); m.done(undefined) } }
    Opt { text: "Sumar a la cola"; icon: 0xE710; visible: !!m.v && m.v.status !== "error"; onActivated: { const id = m.sid; m.done(undefined); ui.dialog("PickPlayer", { heading: "¿Quién la canta?", reply: r => { if (r !== undefined) { app.send({ type: "enqueue", song_id: id, players: r ? [r] : [], mode: "solo" }); app.toast("Anotado en la cola") } } }) } }
    Opt { text: "Sumar a una lista…"; icon: 0xE8FD; visible: !!m.v && app.appMode === "ensayo"
        onActivated: { const id = m.sid; m.done(undefined)
            const put = l => app.call("PATCH", "/api/lists/" + l.id, { songs: l.songs.concat([{ song_id: id, key: null, tempo: null, note: "" }]) }, (r, e) => { if (!e) { app.sfx("great"); app.toast("Sumado a «" + l.name + "»") } })
            ui.dialog("Elegir", { heading: "¿A qué lista?", options: [...app.songLists.map(x => ({ v: x.id, t: x.name })), { v: -1, t: "＋ Lista nueva" }], reply: v => {
                if (v === undefined) return
                if (v > 0) put(app.songLists.find(x => x.id === v))
                else ui.dialog("Escribir", { heading: "Lista nueva", hint: "Ej.: Show del sábado", yes: "Crear", reply: t => { if (t) app.call("POST", "/api/lists", { name: t }, r => { if (r) put(r) }) } })
            } }) } }
    Opt { text: m.v && m.v.favorite ? "Quitar de favoritas" : "Marcar como favorita"; icon: m.v && m.v.favorite ? 0xE735 : 0xE734; onActivated: app.call("POST", "/api/songs/" + m.sid + "/favorite", { on: !m.v.favorite }, () => m.load()) }
    Opt { text: "Género: " + (m.v && m.v.genre ? m.v.genre : "sin elegir"); icon: 0xE8EC; onActivated: { const id = m.sid, g = m.v ? m.v.genre : ""; m.done(undefined); ui.dialog("Generos", { sid: id, current: g }) } }
    Opt { text: "Acordes y cifrado"; icon: 0xE8D6; visible: !!m.v && m.v.ready && app.appMode === "ensayo"; onActivated: { const id = m.sid; m.done(undefined); ui.dialog("Acordes", { sid: id }) } }
    Opt { text: "Pistas para un DAW o un sampler"; icon: 0xE8D6; visible: !!m.v && m.v.ready; onActivated: { const id = m.sid; m.done(undefined); ui.dialog("Pistas", { sid: id }) } }
    Opt { text: "Editar letra, partes y sonido"; icon: 0xE70F; onActivated: { const id = m.sid; m.done(undefined); ui.go("Editor", { sid: id }) } }
    Opt { text: "Separar de nuevo"; icon: 0xE72C; visible: !!m.v && m.v.ready; onActivated: { const id = m.sid; m.done(undefined); ui.ask("¿Separar de nuevo?", "Se vuelven a sacar la voz y los instrumentos con los modelos elegidos en Ajustes → Avanzado. Las pistas de ahora se reemplazan recién cuando terminan las nuevas. La letra y los acordes no se tocan.", "Separar", false, () => app.call("POST", "/api/songs/" + id + "/separate", {}, r => { if (r) app.toast("Separando de nuevo, de fondo") })) } }
    Opt { text: "Sorpresa"; icon: 0xE8B1; onActivated: { const id = app.randomSong(); m.done(undefined); if (id > 0) { app.sfx("fanfare"); ui.lastSong = id; ui.sing(id) } } }
}
