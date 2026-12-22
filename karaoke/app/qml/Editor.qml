import QtQuick

Page {
    id: p
    readonly property int sid: params.sid
    property var s: app.songInfo(sid)
    property var raw: app.songRaw(sid)
    property string tab: "letra"
    property var lines: []
    property string was: "[]" // la letra como estaba al abrir: si cambió mientras tanto, el cerebro no la pisa
    property int rev: 0 // cambia con cada edición: refresca los renglones
    property bool dirty: false
    property bool words: false // cambió la letra (y no solo los nombres de las partes)
    property real from: -1 // desde dónde se está escuchando
    property real pos: -1
    readonly property var names: (raw.options || {}).part_names || ["Voz 1", "Voz 2"]
    function opened() { load() }
    function load() { app.songDetail(sid, d => { if (!p) return; p.was = JSON.stringify(d.lines); p.lines = JSON.parse(p.was); p.dirty = p.words = false; p.rev++ }) }
    function closed() { app.previewStop() }
    function refresh() { s = app.songInfo(sid); raw = app.songRaw(sid) }
    Connections { target: app; function onBusyChanged() { if (p && app.songs.rowOf(p.sid) >= -1) p.refresh() } }
    function input(a) {
        if (a === "back" && dirty) { ui.ask("¿Salir sin guardar?", "Los cambios de la letra se pierden.", "Salir", true, () => { p.dirty = false; ui.back() }); return true }
        if (a === "start" && dirty) { save(); return true }
        return false
    }
    function touch() { dirty = words = true; rev++ }
    function drop(i) { // al borrar, la lista se arma de nuevo: vuelve a donde estaba
        const y = lv.contentY, a = lines.slice()
        a.splice(i, 1); lines = a; touch()
        Qt.callLater(() => { lv.forceLayout(); lv.contentY = Math.max(0, Math.min(y, lv.contentHeight - lv.height)); const it = lv.itemAtIndex(Math.min(i, p.lines.length - 1)); if (it) Nav.focus(it.bin, true) })
    }
    function shift(i, d) {
        const r = v => Math.max(0, Math.round((v + d) * 1000) / 1000), l = lines[i]
        l.start = r(l.start); l.end = Math.max(l.start, r(l.end))
        for (const w of l.words) { w.start = r(w.start); w.end = Math.max(w.start, r(w.end)) }
    }
    function rename() { if ((pa.text.trim() || "Voz 1") !== names[0] || (pb.text.trim() || "Voz 2") !== names[1]) dirty = true }
    function save() {
        const two = [pa.text.trim() || "Voz 1", pb.text.trim() || "Voz 2"]
        if (two[0] !== names[0] || two[1] !== names[1]) patch({ options: { part_names: two } })
        if (!words) { dirty = false; app.sfx("great"); app.toast("Guardado"); return }
        for (const l of lines) { // mismas palabras: mismos tiempos; si cambió la cantidad, se reparten según su largo
            const ws = l.text.split(/\s+/).filter(x => x)
            if (ws.length === l.words.length) ws.forEach((w, k) => l.words[k].w = w)
            else { const tot = ws.reduce((n, w) => n + w.length + 1, 0) || 1, span = Math.max(0.2, l.end - l.start); let t = l.start; l.words = ws.map(w => { const d = span * (w.length + 1) / tot, o = { w: w, start: t, end: t + d * 0.92 }; t += d; return o }) }
        }
        app.call("PUT", "/api/songs/" + sid + "/lyrics", { lines: lines, was: JSON.parse(was) }, (r, e) => { if (!p || e) return; app.sfx("great"); app.toast("Letra guardada"); app.forget(sid); p.load() })
    }
    function patch(b) { app.call("PATCH", "/api/songs/" + sid, b, () => { if (p) p.refresh() }) }
    function redo(body) { ui.ask("¿Rehacer la letra?", "La letra actual (y las partes del dueto) se reemplazan.", "Rehacer", true, () => app.call("POST", "/api/songs/" + p.sid + "/lyrics", body, (r, e) => { if (!e) app.toast("Rehaciendo la letra: te aviso cuando esté") })) }
    function listen(t) { if (from >= 0 && Math.abs(from - t) < 0.01 && pos >= 0) { app.previewStop(); from = -1; return } from = t; app.listenFrom(sid, t) }
    Timer { interval: 60; repeat: true; running: p.from >= 0; onTriggered: { const q = app.listenPos(); p.pos = q < 0 ? -1 : p.from + q } }
    function mmss(t) { return Math.floor(t / 60) + ":" + String(Math.floor(t % 60)).padStart(2, "0") + "." + Math.floor(t * 10 % 10) }

    Row {
        id: head
        anchors { left: parent.left; leftMargin: Theme.px(64); right: parent.right; rightMargin: Theme.px(64); top: parent.top }
        height: Theme.px(110); spacing: Theme.px(26)
        Cover { width: Theme.px(178); height: Theme.px(100); source: p.s.cover; label: p.s.title; seed: p.sid }
        Column { width: Theme.px(900); anchors.verticalCenter: parent.verticalCenter; T { text: p.s.title; title: true; size: 46; width: parent.width } T { text: p.s.artist + " · " + p.s.duration; size: 24; color: Theme.soft; width: parent.width } }
    }
    Row { anchors { right: head.right; verticalCenter: head.verticalCenter } spacing: Theme.px(14)
        Btn { visible: p.dirty; text: "Guardar"; icon: 0xE74E; primary: true; onActivated: p.save() }
        Btn { visible: p.s.ready && !p.dirty; text: "Cantarla"; icon: 0xE720; onActivated: ui.sing(p.sid) } }
    Row {
        id: tabs
        anchors { left: head.left; top: head.bottom; topMargin: Theme.px(20) }
        spacing: Theme.px(12)
        Repeater { model: [["letra", "Letra y tiempos"], ["partes", "Partes del dueto"], ["sonido", "Tono y sonido"], ["datos", "Datos"]]; Btn { required property var modelData; required property int index; preferred: index === 0; text: modelData[1]; on: p.tab === modelData[0]; onActivated: p.tab = modelData[0] } }
    }

    // ---------------------------------------------------------------- letra y partes
    Column {
        id: tools
        visible: p.tab === "letra" || p.tab === "partes"
        anchors { left: head.left; right: head.right; top: tabs.bottom; topMargin: Theme.px(20) }
        Row { visible: p.tab === "letra"; spacing: Theme.px(14)
            T { text: "Toda la letra"; size: 25; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter }
            Btn { size: 23; text: "0,1 s antes"; onActivated: { for (let i = 0; i < p.lines.length; i++) p.shift(i, -0.1); p.touch() } }
            Btn { size: 23; text: "0,1 s después"; onActivated: { for (let i = 0; i < p.lines.length; i++) p.shift(i, 0.1); p.touch() } } }
        Row { visible: p.tab === "partes"; spacing: Theme.px(12)
            Repeater { model: [["stanza", "Por estrofas"], ["register", "Grave / aguda"], ["line", "Línea por línea"], ["chorus", "Estribillo juntos"], ["clear", "Sin partes"]]
                Btn { required property var modelData; size: 23; text: modelData[1]; onActivated: { const ps = modelData[0] === "clear" ? null : app.autoParts(p.lines, modelData[0], p.sid); p.lines.forEach((l, i) => { if (ps) l.part = ps[i]; else delete l.part }); p.touch() } } }
            Field { id: pa; width: Theme.px(210); height: Theme.px(54); size: 23; max: 20; Component.onCompleted: text = p.names[0]; onTextChanged: p.rename() } Field { id: pb; width: Theme.px(210); height: Theme.px(54); size: 23; max: 20; Component.onCompleted: text = p.names[1]; onTextChanged: p.rename() } }
    }
    ListView {
        id: lv
        visible: tools.visible
        anchors { left: head.left; right: head.right; top: tools.bottom; topMargin: Theme.px(16); bottom: parent.bottom; bottomMargin: Theme.px(16) }
        clip: true; spacing: Theme.px(8); cacheBuffer: Theme.px(1500); model: p.lines.length
        delegate: Rectangle {
            id: ln
            readonly property Item bin: del
            required property int index
            readonly property var l: { p.rev; return p.lines[index] || { text: "", start: 0, end: 0 } }
            readonly property string part: { p.rev; return l.part || "" }
            readonly property real st: { p.rev; return l.start }
            readonly property bool here: p.pos >= 0 && p.pos >= st - 0.05 && p.pos <= l.end + 0.1
            width: lv.width; height: Theme.px(76); radius: Theme.px(16); color: here ? "#66ff3d7f" : Theme.panel
            Row {
                anchors { fill: parent; leftMargin: Theme.px(12) }
                spacing: Theme.px(10)
                Btn { icon: 0xE768; size: 21; anchors.verticalCenter: parent.verticalCenter; onActivated: p.listen(Math.max(0, ln.st - 0.6)) }
                Btn { visible: p.tab === "letra"; text: "−"; size: 21; anchors.verticalCenter: parent.verticalCenter; onActivated: { p.shift(ln.index, -0.1); p.touch() } }
                T { text: p.mmss(ln.st); title: true; size: 24; width: Theme.px(92); horizontalAlignment: Text.AlignHCenter; anchors.verticalCenter: parent.verticalCenter }
                Btn { visible: p.tab === "letra"; text: "+"; size: 21; anchors.verticalCenter: parent.verticalCenter; onActivated: { p.shift(ln.index, 0.1); p.touch() } }
            }
            Field { visible: p.tab === "letra"; anchors { left: parent.left; leftMargin: Theme.px(330); right: del.left; rightMargin: Theme.px(12); verticalCenter: parent.verticalCenter } height: Theme.px(58); size: 26
                Component.onCompleted: text = ln.l.text
                onTextChanged: if (p.lines[ln.index] && text !== p.lines[ln.index].text) { p.lines[ln.index].text = text; p.dirty = p.words = true } }
            Btn { id: del; visible: p.tab === "letra"; icon: 0xE74D; size: 21; anchors { right: parent.right; rightMargin: Theme.px(12); verticalCenter: parent.verticalCenter } onActivated: p.drop(ln.index) }
            T { visible: p.tab === "partes"; anchors { left: parent.left; leftMargin: Theme.px(210); right: pb2.left; rightMargin: Theme.px(16); verticalCenter: parent.verticalCenter } text: ln.l.text; size: 28 }
            Btn { id: pb2; visible: p.tab === "partes"; width: Theme.px(240); size: 23; anchors { right: parent.right; rightMargin: Theme.px(12); verticalCenter: parent.verticalCenter } primary: ln.part !== ""; tint: ln.part === "a" ? "#ff3d7f" : ln.part === "b" ? "#1c9cc4" : "#c98a00"; text: ln.part === "a" ? p.names[0] : ln.part === "b" ? p.names[1] : ln.part === "ab" ? "Juntos" : "—"
                onActivated: { p.lines[ln.index].part = ({ a: "b", b: "ab", ab: "a" })[ln.part] || "a"; p.touch() } }
        }
    }

    // ---------------------------------------------------------------- sonido
    Column {
        visible: p.tab === "sonido"
        anchors { left: head.left; top: tabs.bottom; topMargin: Theme.px(30) }
        width: Theme.px(1200); spacing: Theme.px(14)
        readonly property var o: p.raw.options || {}
        component Row_: Item { property string label; property string note; default property alias c: h.data; width: parent.width; height: Theme.px(76)
            Column { anchors.verticalCenter: parent.verticalCenter; T { text: label; title: true; size: 28 } T { text: note; size: 20; color: Theme.soft; visible: note !== "" } }
            Row { id: h; anchors { right: parent.right; verticalCenter: parent.verticalCenter } spacing: Theme.px(10) } }
        Row_ { label: "Tono"; note: "Para que le quede cómodo a tu voz"; Spin { value: parent.parent.parent.o.key || 0; options: { const a = []; for (let k = -6; k <= 6; k++) a.push({ v: k, t: k === 0 ? "Original" : (k > 0 ? "+" : "") + k }); return a } onPicked: v => p.patch({ options: { key: v } }) } }
        Row_ { label: "Velocidad"; Spin { value: parent.parent.parent.o.tempo || 1; options: { const a = []; for (let t = 70; t <= 130; t += 5) a.push({ v: t / 100, t: t === 100 ? "Normal" : t + " %" }); return a } onPicked: v => p.patch({ options: { tempo: v } }) } }
        Repeater { model: [["start", "Empezar en", "Para saltear una intro larga"], ["end", "Terminar en", "Para cortar un final largo"]]
            Row_ { id: tr; required property var modelData; label: modelData[1]; note: modelData[2]; readonly property real v: (p.raw.options || {})[modelData[0]] || 0
                function bump(d) { const dur = p.raw.duration || 9999; let x = Math.max(0, Math.min(dur, (v || (modelData[0] === "end" ? dur : 0)) + d)); if (modelData[0] === "end" && x >= dur - 0.5) x = 0; const o = {}; o[modelData[0]] = x; p.patch({ options: o }) }
                Btn { text: "−5 s"; size: 22; onActivated: tr.bump(-5) } Btn { text: "−1 s"; size: 22; onActivated: tr.bump(-1) }
                T { width: Theme.px(110); horizontalAlignment: Text.AlignHCenter; anchors.verticalCenter: parent.verticalCenter; title: true; size: 28; text: tr.modelData[0] === "end" && !tr.v ? "final" : p.mmss(tr.v).split(".")[0] }
                Btn { text: "+1 s"; size: 22; onActivated: tr.bump(1) } Btn { text: "+5 s"; size: 22; onActivated: tr.bump(5) }
                Btn { icon: 0xE768; size: 22; onActivated: p.listen(tr.modelData[0] === "start" ? tr.v : Math.max(0, (tr.v || p.raw.duration) - 5)) } } }
        Row_ { label: "Mezcla"; Spin { value: parent.parent.parent.o.preset || "karaoke"; options: app.presets; onPicked: v => p.patch({ options: { preset: v } }) } }
        Row_ { label: "Voz guía"; Slide { value: parent.parent.parent.o.guide === undefined ? app.prefsMap.guide_default : parent.parent.parent.o.guide; onChanged: v => p.patch({ options: { guide: v } }) } }
        Row_ { label: "Video de fondo"; Toggle { on: parent.parent.parent.o.video !== false; onToggled: v => p.patch({ options: { video: v } }) } }
        Btn { text: "Volver a lo original"; onActivated: p.patch({ options: { key: null, tempo: null, start: null, end: null, preset: null, guide: null, video: null } }) }
    }

    // ---------------------------------------------------------------- datos
    Column {
        visible: p.tab === "datos"
        anchors { left: head.left; top: tabs.bottom; topMargin: Theme.px(30) }
        width: Theme.px(1200); spacing: Theme.px(20)
        Row { spacing: Theme.px(16); Field { id: fa; width: Theme.px(490); hint: "Artista"; Component.onCompleted: text = p.raw.artist || "" } Field { id: ft; width: Theme.px(490); hint: "Tema"; Component.onCompleted: text = p.raw.track || "" }
            Btn { text: "Guardar"; height: Theme.px(68); onActivated: { p.patch({ artist: fa.text, track: ft.text }); app.toast("Datos guardados") } } }
        T { text: "¿La letra no es la correcta?"; title: true; size: 34 }
        Row { spacing: Theme.px(14); Btn { text: "Buscarla con esos datos"; icon: 0xE721; onActivated: p.redo({ artist: fa.text, track: ft.text }) } Btn { text: "Que la escriba la IA"; icon: 0xE720; onActivated: p.redo({ transcribe_only: true }) } }
        Field { id: paste; multi: true; max: 20000; width: parent.width; height: Theme.px(190); hint: "…o pegá acá la letra (texto común, o LRC con tiempos)" }
        Row { spacing: Theme.px(14)
            Btn { text: "Usar esta letra"; enabled: paste.text.trim() !== ""; onActivated: p.redo({ text: paste.text }) }
            Btn { text: "Separar coros"; onActivated: app.call("POST", "/api/songs/" + p.sid + "/backing", {}, (r, e) => { if (!e) app.toast("Separando los coros") }) }
            Btn { text: "Borrar el tema"; danger: true; icon: 0xE74D; onActivated: ui.ask("¿Borrar «" + p.s.title + "»?", "Se borran el video, las pistas y la letra. No se puede deshacer.", "Borrar para siempre", true, () => { const id = p.sid; p.dirty = false; ui.go("Songs"); app.call("DELETE", "/api/songs/" + id, {}, (r, e) => { if (!e) app.toast("Tema borrado") }) }) } }
    }
}
