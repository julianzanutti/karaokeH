import QtQuick
import QtQuick.Dialogs

Page {
    id: p
    property string tab: "yt"
    property var results: []
    property var list: null
    property var chosen: ({})
    property string state_: ""
    property var added: ({})
    readonly property var prep: app.preparing // una sola lectura por aviso de avance, no una por renglón
    hints: [["ok", "Elegir"], ["x", "Escribir"], ["lb", ""], ["rb", "Cambiar pestaña"]]
    function opened() { app.call("POST", "/api/warm", {}, () => {}); if (params.query) { q.text = params.query; search() } Nav.focus(params.query ? q : q, true) }
    function letter(c) { if (tab === "yt") { Nav.focus(q, true); q.append(c) } }
    function input(a) { if (a === "x") { const f = tab === "many" ? many : q; if (Nav.pad) ui.keyboard(f); else Nav.focus(f); return true } return false }
    function search() {
        const t = q.text.trim()
        if (!t) return
        results = []; list = null; state_ = "Buscando…"
        app.call("POST", "/api/songs", { input: t, limit: 12 }, (r, e) => {
            if (!p) return
            state_ = ""
            if (e) return
            if (r.playlist) { list = r.playlist; const c = {}; for (let i = 0; i < r.playlist.items.length; i++) c[i] = true; chosen = c }
            else if (r.results) { results = r.results; if (!r.results.length) state_ = "No encontré nada con eso." }
            else if (r.song) { app.sfx("great"); app.toast(r.created ? "Agregado: ya se está preparando" : "Ese tema ya estaba"); q.text = "" }
            Qt.callLater(() => { if (grid.count) Nav.focus(grid.itemAtIndex(0)) })
        })
    }
    function add(x) {
        const a = Object.assign({}, added); a[x.youtube_id] = true; added = a
        app.call("POST", "/api/songs", { input: x.url, title: x.title, thumbnail: x.thumbnail }, (r, e) => { if (!e) { app.sfx("great"); ui.lastSong = r.song.id; app.toast(r.created ? "Preparándose: en segundos se puede cantar" : "Ese tema ya estaba") } else if (p) { const b = Object.assign({}, p.added); delete b[x.youtube_id]; p.added = b } })
    }
    FileDialog { id: files; title: "Elegí tus temas"; fileMode: FileDialog.OpenFiles; nameFilters: ["Música y videos (*.mp3 *.m4a *.wav *.flac *.ogg *.opus *.aac *.wma *.mp4 *.mov *.webm *.mkv *.avi *.m4v)"]; onAccepted: app.importFiles(selectedFiles) }

    Column {
        id: top
        anchors { left: parent.left; top: parent.top; leftMargin: Theme.px(64); topMargin: Theme.px(10) }
        width: Theme.px(1240); spacing: Theme.px(20)
        Row { spacing: Theme.px(14)
            Btn { text: "YouTube"; on: p.tab === "yt"; onActivated: p.tab = "yt" }
            Btn { text: "Varios a la vez"; on: p.tab === "many"; onActivated: p.tab = "many" }
            Btn { text: "Archivos de la " + Theme.pc; icon: 0xE8B7; onActivated: files.open() } }
        Row { visible: p.tab === "yt"; spacing: Theme.px(16)
            Field { id: q; preferred: true; width: Theme.px(1020); icon: 0xE721; hint: "Artista y tema, o pegá un link de YouTube (video o lista)"; onAccepted: p.search() }
            Btn { text: "Buscar"; primary: true; height: Theme.px(68); onActivated: p.search() } }
        T { visible: text !== ""; text: p.state_; size: 28; color: Theme.soft }
    }

    // ---- resultados
    GridView {
        id: grid
        visible: p.tab === "yt" && !p.list
        anchors { left: top.left; top: top.bottom; topMargin: Theme.px(24); bottom: foot.top }
        width: Theme.px(1260); clip: true
        cellWidth: width / 3; cellHeight: Theme.px(340)
        cacheBuffer: 2000
        model: p.results
        delegate: Focusable {
            id: r
            required property var modelData
            width: grid.cellWidth - Theme.px(22); height: grid.cellHeight - Theme.px(22)
            readonly property bool got: !!p.added[modelData.youtube_id]
            onActivated: if (!got) p.add(modelData)
            Cover { id: rc; width: parent.width; height: width * 0.5625; source: r.modelData.thumbnail; label: r.modelData.title
                Rectangle { anchors { fill: parent; margins: -Theme.px(5) } radius: Theme.px(20); color: "transparent"; border.width: r.focused ? Theme.px(5) : 0; border.color: "white" }
                Rectangle { anchors.fill: parent; radius: Theme.px(16); color: "#c00b0711"; visible: r.got; Column { anchors.centerIn: parent; Icon { code: 0xE73E; size: 50; color: Theme.green; anchors.horizontalCenter: parent.horizontalCenter } T { text: "Agregado"; title: true; size: 26 } } } }
            T { id: rt; anchors { top: rc.bottom; topMargin: Theme.px(12) } width: parent.width; text: r.modelData.title; title: true; size: 23; maximumLineCount: 2; wrapMode: Text.Wrap; lineHeight: 0.95 }
            T { anchors { top: rt.bottom } width: parent.width; size: 20; color: Theme.soft; text: r.modelData.channel + " · " + Math.floor(r.modelData.duration / 60) + ":" + String(Math.floor(r.modelData.duration % 60)).padStart(2, "0") }
            TapHandler { onTapped: { Nav.focus(r, true); r.activate() } }
        }
    }
    // ---- lista de YouTube
    Column {
        visible: p.tab === "yt" && !!p.list
        anchors { left: top.left; top: top.bottom; topMargin: Theme.px(20); bottom: foot.top }
        width: Theme.px(1240); spacing: Theme.px(14)
        T { text: p.list ? p.list.title + " · " + p.list.items.length + " temas" : ""; title: true; size: 34; width: parent.width }
        Row { spacing: Theme.px(14)
            Btn { text: "Agregar los elegidos (" + Object.values(p.chosen).filter(x => x).length + ")"; primary: true; onActivated: { const items = p.list.items.filter((_, i) => p.chosen[i]).map(x => x.url); if (items.length) app.call("POST", "/api/songs/batch", { items: items }, (r, e) => { if (!e) { app.sfx("great"); app.toast("Agregando " + (r.accepted || 0) + (r.accepted === 1 ? " tema" : " temas") + (r.left_out ? " (quedaron afuera " + r.left_out + ": agregalos después)" : "")); p.list = null } }) } }
            Btn { text: "Ninguno / todos"; onActivated: { const all = Object.values(p.chosen).every(x => x), c = {}; p.list.items.forEach((_, i) => c[i] = !all); p.chosen = c } } }
        ListView { id: plist; width: parent.width; height: parent.height - Theme.px(150); clip: true; spacing: Theme.px(8); cacheBuffer: 2000; model: p.list ? p.list.items : []
            delegate: Focusable { id: li; required property var modelData; required property int index; width: plist.width; height: Theme.px(70); onActivated: { app.sfx("toggle"); const c = Object.assign({}, p.chosen); c[index] = !c[index]; p.chosen = c }
                Rectangle { anchors.fill: parent; radius: Theme.px(14); color: li.focused ? Theme.text : Theme.raised; opacity: p.chosen[li.index] ? 1 : 0.5 }
                Icon { x: Theme.px(22); height: parent.height; code: p.chosen[li.index] ? 0xE73E : 0xE739; size: 24; color: li.focused ? Theme.ink : Theme.accent }
                T { anchors { left: parent.left; leftMargin: Theme.px(76); right: parent.right; rightMargin: Theme.px(20); verticalCenter: parent.verticalCenter } text: li.modelData.title; size: 25; color: li.focused ? Theme.ink : Theme.text }
                TapHandler { onTapped: { Nav.focus(li, true); li.activate() } } } }
    }
    // ---- varios
    Column {
        visible: p.tab === "many"
        anchors { left: top.left; top: top.bottom; topMargin: Theme.px(24) }
        width: Theme.px(1240); spacing: Theme.px(20)
        Field { id: many; multi: true; max: 10000; width: parent.width; height: Theme.px(430); hint: "Un tema por renglón: «artista - tema» o el link.\nDe cada búsqueda se toma el primer resultado." }
        Btn { text: "Agregar todos"; primary: true; onActivated: { const items = many.text.split("\n").map(x => x.trim()).filter(x => x); if (!items.length) { app.sfx("error"); return } app.call("POST", "/api/songs/batch", { items: items }, (r, e) => { if (!e) { many.text = ""; app.sfx("great"); app.toast("Buscando y agregando " + (r.accepted || 0) + (r.accepted === 1 ? " tema" : " temas") + (r.left_out ? " (quedaron afuera " + r.left_out + ")" : "")) } }) } }
    }

    // ---- en camino
    Rectangle {
        anchors { right: parent.right; rightMargin: Theme.px(64); top: parent.top; topMargin: Theme.px(10); bottom: foot.top }
        width: Theme.px(500); radius: Theme.px(26); color: Theme.panel
        T { id: pt; x: Theme.px(28); y: Theme.px(24); text: "Preparándose"; title: true; size: 32 }
        Btn { anchors { right: parent.right; rightMargin: Theme.px(20); verticalCenter: pt.verticalCenter } size: 19; icon: 0xE8FD; text: "Ver la cola (F4)"; visible: app.procView.busy; onActivated: ui.openProc() }
        T { visible: !p.prep.length; anchors { left: pt.left; top: pt.bottom; topMargin: Theme.px(14) } width: parent.width - Theme.px(56); wrapMode: Text.Wrap; size: 23; color: Theme.soft; text: "Nada por ahora. Cada tema nuevo se puede cantar a los pocos segundos: lo que falta se termina mientras cantás." }
        ListView {
            id: pl
            anchors { top: pt.bottom; topMargin: Theme.px(16); left: parent.left; right: parent.right; bottom: parent.bottom; margins: Theme.px(18) }
            clip: true; spacing: Theme.px(10); model: p.prep.length
            delegate: Focusable {
                id: pr
                required property int index
                readonly property var s: p.prep[index] || ({ title: "", stage: "", progress: 0, status: "", cover: "", sid: 0, ready: false, error: "" })
                width: pl.width; height: Theme.px(104)
                onActivated: if (s.ready) ui.sing(s.sid); else ui.songMenu(s.sid)
                Rectangle { anchors.fill: parent; radius: Theme.px(16); color: pr.focused ? "#40ffffff" : "transparent" }
                Cover { id: pc; x: Theme.px(10); anchors.verticalCenter: parent.verticalCenter; width: Theme.px(128); height: Theme.px(72); radius: Theme.px(10); source: pr.s.cover; label: pr.s.title; seed: pr.s.sid }
                Column { anchors { left: pc.right; leftMargin: Theme.px(14); right: parent.right; rightMargin: Theme.px(12); verticalCenter: parent.verticalCenter } spacing: Theme.px(4)
                    T { text: pr.s.title; title: true; size: 23; width: parent.width }
                    T { text: pr.s.status === "error" ? pr.s.error : pr.s.ready ? "¡Ya se puede cantar!" : pr.s.stage; size: 19; width: parent.width; color: pr.s.status === "error" ? Theme.bad : pr.s.ready ? Theme.green : Theme.soft }
                    Rectangle { visible: pr.s.status !== "error"; width: parent.width; height: Theme.px(7); radius: 4; color: Theme.raised; Rectangle { height: parent.height; radius: 4; width: parent.width * pr.s.progress; color: pr.s.ready ? Theme.green : Theme.accent; Behavior on width { NumberAnimation { duration: 400 } } } } }
                TapHandler { onTapped: pr.activate() }
            }
        }
    }
    Item { id: foot; anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: Theme.px(64) } height: Theme.px(74); Hints { items: [["ok", "Elegir"], ["x", "Escribir"], ["back", "Volver"]]; anchors.verticalCenter: parent.verticalCenter } }
}
