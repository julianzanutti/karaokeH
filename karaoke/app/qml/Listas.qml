import QtQuick

// Listas de ensayo: el repertorio de un show o de una clase, en orden, con el tono y la velocidad de cada tema.
Page {
    id: p
    hints: [["ok", "Elegir"], ["lr", "Cambiar"], ["back", "Volver"]]
    property int lid: params.lid || 0
    readonly property var lists: app.songLists
    readonly property var cur: lists.find(x => x.id === lid) || lists[0] || null
    readonly property var rows: cur ? cur.songs : []
    property var week: null
    function opened() { app.call("GET", "/api/practice?days=7", {}, r => { if (p && r) p.week = r }) }
    function patch(b) { app.call("PATCH", "/api/lists/" + cur.id, b, () => {}) }
    function put(k, field, v) { patch({ songs: rows.map((s, i) => i === k ? Object.assign({}, s, { [field]: v }) : s) }) }
    function move(k, d) { const a = rows.slice(), x = a.splice(k, 1)[0]; a.splice(k + d, 0, x); patch({ songs: a }) }
    function create() { ui.dialog("Escribir", { heading: "Lista nueva", hint: "Ej.: Show del sábado", yes: "Crear", reply: t => { if (t) app.call("POST", "/api/lists", { name: t }, r => { if (r && p) p.lid = r.id }) } }) }
    function play(k) { app.call("POST", "/api/lists/" + cur.id + "/queue", { from: k }, (r, e) => { if (!e && r) { app.sfx("select"); if (r.queued) app.nextSoon(); else app.toast("Ningún tema de la lista está listo") } }) }
    function mins(s) { const m = Math.round(s / 60); return m < 60 ? m + " min" : Math.floor(m / 60) + " h " + (m % 60 ? m % 60 + " min" : "") }

    Column {
        id: side
        anchors { left: parent.left; top: parent.top; leftMargin: Theme.px(64); topMargin: Theme.px(10) }
        width: Theme.px(420); spacing: Theme.px(12)
        T { text: "Listas"; title: true; size: 56 }
        Repeater { model: p.lists; Btn { required property var modelData; required property int index; preferred: index === 0; width: side.width; size: 26; on: !!p.cur && p.cur.id === modelData.id; text: modelData.name + "  ·  " + modelData.songs.length; onActivated: p.lid = modelData.id } }
        Btn { width: side.width; size: 26; icon: 0xE710; text: "Lista nueva"; primary: !p.lists.length; preferred: !p.lists.length; onActivated: p.create() }
        Rectangle { visible: !!p.week && p.week.total > 60; width: side.width; height: wk.implicitHeight + Theme.px(44); radius: Theme.px(22); color: Theme.panel
            Column { id: wk; anchors { left: parent.left; right: parent.right; verticalCenter: parent.verticalCenter; margins: Theme.px(22) } spacing: Theme.px(8)
                T { text: "Esta semana"; size: 21; color: Theme.soft }
                T { text: p.week ? p.mins(p.week.total) + " de ensayo" : ""; title: true; size: 32 }
                Repeater { model: p.week ? p.week.songs.filter(x => x.seconds >= 60).slice(0, 4) : []; T { required property var modelData; width: parent.width; size: 20; color: Theme.soft; text: app.songInfo(modelData.song_id).title + " · " + p.mins(modelData.seconds) } } } }
    }
    Column {
        visible: !p.cur
        anchors { left: side.right; leftMargin: Theme.px(60); right: parent.right; rightMargin: Theme.px(64); verticalCenter: parent.verticalCenter }
        spacing: Theme.px(20)
        T { width: parent.width; text: "Armá el repertorio de tu próximo show"; title: true; size: 54; wrapMode: Text.Wrap }
        T { width: parent.width; size: 27; color: Theme.soft; wrapMode: Text.Wrap; text: "Una lista guarda los temas en orden, cada uno con su tono y su velocidad. Se tocan de corrido, uno atrás del otro. Los temas se suman desde «Temas», con sus opciones (Más → Sumar a una lista)." }
    }
    Column {
        visible: !!p.cur
        anchors { left: side.right; leftMargin: Theme.px(40); right: parent.right; rightMargin: Theme.px(64); top: side.top; bottom: foot.top }
        spacing: Theme.px(16)
        Item { width: parent.width; height: Theme.px(70)
            T { width: parent.width - btns.width - Theme.px(20); anchors.verticalCenter: parent.verticalCenter; title: true; size: 44; text: p.cur ? p.cur.name : "" }
            Row { id: btns; anchors { right: parent.right; verticalCenter: parent.verticalCenter } spacing: Theme.px(12)
                T { anchors.verticalCenter: parent.verticalCenter; size: 23; color: Theme.soft; text: p.mins(p.rows.reduce((n, s) => n + (app.songInfo(s.song_id).seconds || 0) / (s.tempo || 1), 0)) }
                Btn { text: "Tocar la lista"; icon: 0xE768; primary: true; size: 25; enabled: p.rows.length > 0; onActivated: p.play(0) }
                Btn { icon: 0xE70F; size: 25; onActivated: ui.dialog("Escribir", { heading: "Cambiar el nombre", text: p.cur.name, reply: t => { if (t) p.patch({ name: t }) } }) }
                Btn { icon: 0xE74D; size: 25; onActivated: ui.ask("¿Borrar «" + p.cur.name + "»?", "Se borra la lista. Los temas quedan.", "Borrar", true, () => app.call("DELETE", "/api/lists/" + p.cur.id, {}, () => {})) } } }
        T { visible: !p.rows.length; width: parent.width; wrapMode: Text.Wrap; size: 27; color: Theme.soft; text: "Todavía está vacía. En «Temas», abrí las opciones de un tema y elegí «Sumar a una lista»." }
        ListView {
            id: lv
            width: parent.width; height: parent.height - Theme.px(90); clip: true; spacing: Theme.px(10); cacheBuffer: 2000; model: p.rows.length
            boundsBehavior: Flickable.StopAtBounds
            property real keep: 0
            onContentYChanged: hold.restart()
            onCountChanged: { hold.stop(); Qt.callLater(() => { lv.contentY = Math.max(0, Math.min(lv.keep, lv.contentHeight - lv.height)) }) }
            Timer { id: hold; interval: 150; onTriggered: lv.keep = lv.contentY }
            delegate: Rectangle {
                id: it
                required property int index
                readonly property var e: p.rows[index] || ({ song_id: 0 })
                readonly property var s: { app.wipCount; return app.songInfo(e.song_id) }
                width: lv.width; height: Theme.px(104); radius: Theme.px(20); color: Theme.panel
                T { x: Theme.px(18); width: Theme.px(48); anchors.verticalCenter: parent.verticalCenter; text: it.index + 1; title: true; size: 34; color: Theme.gold }
                Cover { id: c; x: Theme.px(72); anchors.verticalCenter: parent.verticalCenter; width: Theme.px(132); height: Theme.px(75); radius: Theme.px(10); source: it.s.cover || ""; label: it.s.title || ""; seed: it.e.song_id }
                Column { anchors { left: c.right; leftMargin: Theme.px(18); right: b.left; rightMargin: Theme.px(12); verticalCenter: parent.verticalCenter }
                    T { width: parent.width; text: it.s.title || ""; title: true; size: 27 }
                    T { width: parent.width; size: 20; color: Theme.soft; text: (it.s.artist || "") + (it.s.songKey ? " · en " + it.s.songKey : "") + (it.s.duration ? " · " + it.s.duration : "") } }
                Row { id: b; anchors { right: parent.right; rightMargin: Theme.px(14); verticalCenter: parent.verticalCenter } spacing: Theme.px(8)
                    Spin { width: Theme.px(230); size: 20; value: it.e.key === null || it.e.key === undefined ? 99 : it.e.key; options: { const a = [{ v: 99, t: "Tono: el suyo" }]; for (let k = -6; k <= 6; k++) a.push({ v: k, t: "Tono " + (k ? (k > 0 ? "+" : "") + k : "original") }); return a } onPicked: v => p.put(it.index, "key", v === 99 ? null : v) }
                    Spin { width: Theme.px(230); size: 20; value: it.e.tempo || 0; options: { const a = [{ v: 0, t: "Vel.: la suya" }]; for (let t = 50; t <= 130; t += 5) a.push({ v: t / 100, t: t + " %" }); return a } onPicked: v => p.put(it.index, "tempo", v || null) }
                    Btn { icon: 0xE70E; size: 20; enabled: it.index > 0; onActivated: p.move(it.index, -1) }
                    Btn { icon: 0xE70D; size: 20; enabled: it.index < p.rows.length - 1; onActivated: p.move(it.index, 1) }
                    Btn { icon: 0xE768; size: 20; onActivated: p.play(it.index) }
                    Btn { icon: 0xE711; size: 20; onActivated: p.patch({ songs: p.rows.filter((_, i) => i !== it.index) }) } }
            }
        }
    }
    Item { id: foot; anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: Theme.px(64) } height: Theme.px(74); Hints { items: p.hints; anchors.verticalCenter: parent.verticalCenter } }
}
