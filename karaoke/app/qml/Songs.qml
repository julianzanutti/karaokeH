import QtQuick

// Elegir tema: el elegido a pantalla completa y los demás en una cinta de portadas.
Page {
    id: p
    hints: [["ok", "Elegir"], ["x", "Buscar"], ["y", "Opciones"], ["lt", "Saltar"], ["back", "Salir"]]
    property int sid: -1
    property var d: null // letra, récords y dificultad del elegido
    property string filter: app.songs.filterName
    readonly property var filters: [["all", "Todas"], ["fav", "Favoritas"], ["chords", "Con acordes"], ["duet", "Duetos"], ["wip", "En camino"]]

    function opened() { app.songs.show(["all", "fav", "chords", "duet", "wip"].indexOf(filter) >= 0 ? filter : "all", q.text); const r = app.songs.rowOf(ui.lastSong); rail.jump(r >= 0 ? r : 0); Nav.focus(railBox, true); pick() }
    function closed() { app.previewStop() }
    function pick() {
        const id = app.songs.idAt(rail.currentIndex)
        if (id === sid) return
        sid = id
        d = null
        app.previewStop()
        if (id > 0) { ui.lastSong = id; settle.restart() }
    }
    property bool filled: false
    function refill() { // llegó el catálogo: se para en el último tema (o en el primero)
        if (!filled && rail.count) { filled = true; const r = app.songs.rowOf(ui.lastSong); rail.jump(r >= 0 ? r : 0); Nav.focus(railBox, true) }
        pick()
    }
    Timer { id: settle; interval: 260; onTriggered: { const id = p.sid; app.songDetail(id, x => { if (p && p.sid === id) p.d = x }); app.preview(id) } }
    Connections { target: app.songs; function onCountChanged() { Qt.callLater(p.refill) } }
    Connections { target: app; function onSongReady(id) { if (id === p.sid) { p.d = null; settle.restart() } } }
    function letter(c) { if (/[\wñáéíóú]/i.test(c)) { Nav.focus(q, true); q.text += c } }
    function input(a) {
        if (a === "x") { if (Nav.pad) ui.keyboard(q); else Nav.focus(q); return true }
        if (a === "y") { ui.songMenu(sid); return true }
        if (a === "start") { if (cur && cur.ready) ui.sing(sid); return true }
        if (a === "lt" || a === "rt") { rail.jump(rail.currentIndex + (a === "rt" ? 6 : -6)); app.sfx("move"); return true }
        if (a === "back" && q.text) { q.text = ""; Nav.focus(railBox, true); return true }
        return false
    }
    readonly property var cur: rail.currentItem ? rail.currentItem.s : null

    // ---- fondo: la portada del tema elegido
    Item {
        anchors { fill: parent; topMargin: -Theme.px(112) }
        Image {
            id: bigA; anchors.fill: parent; fillMode: Image.PreserveAspectCrop; asynchronous: true; opacity: 0; sourceSize.width: 1280
            property string want: p.cur ? p.cur.cover : ""
            onWantChanged: swap.restart()
            onStatusChanged: if (status === Image.Ready) fade.restart()
            Timer { id: swap; interval: 180; onTriggered: { bigA.opacity = 0; bigA.source = bigA.want } }
            NumberAnimation { id: fade; target: bigA; property: "opacity"; to: 0.62; duration: Theme.calm ? 0 : 500 }
        }
        Rectangle { anchors.fill: parent; gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: "#f50b0711" } GradientStop { position: 0.45; color: "#a80b0711" } GradientStop { position: 1; color: "#300b0711" } } }
        Rectangle { anchors.fill: parent; gradient: Gradient { GradientStop { position: 0; color: "#b00b0711" } GradientStop { position: 0.25; color: "#000b0711" } GradientStop { position: 0.5; color: "#500b0711" } GradientStop { position: 0.8; color: "#f50b0711" } } }
    }

    // ---- el tema
    Column {
        id: hero
        visible: !!p.cur
        anchors { left: parent.left; leftMargin: Theme.px(64); bottom: chips.top; bottomMargin: Theme.px(34) }
        width: Theme.px(1180)
        spacing: Theme.px(10)
        T { text: p.cur ? p.cur.artist : ""; title: true; size: 34; color: Theme.gold; width: parent.width }
        T {
            width: parent.width; text: p.cur ? p.cur.title : ""; title: true; size: 112; fontSizeMode: Text.Fit; minimumPixelSize: Theme.px(56)
            height: Theme.px(text.length > 22 ? 220 : 130); wrapMode: Text.Wrap; maximumLineCount: 2; verticalAlignment: Text.AlignBottom; lineHeight: 0.9
        }
        Item { width: 1; height: Theme.px(6) }
        Row {
            spacing: Theme.px(28)
            T { text: p.cur ? p.cur.duration : ""; size: 26; color: Theme.soft }
            Row { visible: !!p.d && p.d.difficulty > 0; spacing: Theme.px(5); anchors.verticalCenter: parent.verticalCenter
                T { text: "Dificultad "; size: 26; color: Theme.soft }
                Repeater { model: 5; Rectangle { required property int index; width: Theme.px(22); height: Theme.px(12); radius: 4; anchors.verticalCenter: parent.verticalCenter; color: p.d && index < p.d.difficulty ? Theme.gold : Theme.line } } }
            T { visible: !!p.cur && p.cur.language !== ""; text: p.cur ? p.cur.language : ""; size: 26; color: Theme.soft }
            T { visible: !!p.cur && p.cur.duet; text: "Con partes de dueto"; size: 26; color: Theme.soft }
            T { visible: !!p.cur && p.cur.songKey !== ""; text: p.cur ? "En " + p.cur.songKey + (p.cur.bpm ? " · " + p.cur.bpm + " bpm" : "") : ""; size: 26; color: Theme.soft }
            T { visible: !!p.cur && (p.cur.chords === "web" || p.cur.chords === "audio"); text: p.cur && p.cur.chords === "web" ? "🎸 Cifrado" : "🎸 Acordes"; size: 26; color: Theme.cyan }
            T { visible: !!p.cur && p.cur.key !== 0; text: p.cur ? "Tono " + (p.cur.key > 0 ? "+" : "") + p.cur.key : ""; size: 26; color: Theme.soft }
            T { visible: !!p.cur && p.cur.favorite; text: "★ Favorita"; size: 26; color: Theme.gold }
        }
        T {
            width: parent.width; size: 26
            visible: text !== ""
            color: p.cur && p.cur.status === "error" ? Theme.bad : Theme.text
            text: !p.cur ? "" : p.cur.status === "error" ? p.cur.error : !p.cur.ready ? p.cur.stage + " · " + Math.round(p.cur.progress * 100) + " %"
                : p.d && p.d.scores.length ? "Récord: " + (p.d.scores[0].name || "Invitado") + " con " + p.d.scores[0].score.toLocaleString(Qt.locale("es_AR"), "f", 0) : p.d ? "Todavía no la cantó nadie" : " "
        }
    }
    // ---- sin temas
    Column {
        visible: app.songs.count === 0 && app.online
        anchors { left: parent.left; leftMargin: Theme.px(64); verticalCenter: parent.verticalCenter }
        spacing: Theme.px(26)
        T { title: true; size: 84; text: app.songTotal ? "No hay temas así" : "Tu escenario está vacío" }
        T { size: 30; color: Theme.soft; text: app.songTotal ? "Probá con otra búsqueda, otro artista o cambiá el filtro." : "Buscá el primero en YouTube: en unos 20 segundos ya se puede cantar." }
        Btn { text: app.songTotal ? "Buscarlo en YouTube" : "Agregar un tema"; primary: true; icon: 0xE710; onActivated: ui.go("Add", { query: q.text }) }
    }

    // ---- filtros y búsqueda
    Row {
        id: chips
        anchors { left: parent.left; leftMargin: Theme.px(64); bottom: railBox.top; bottomMargin: Theme.px(14) }
        spacing: Theme.px(12)
        Repeater {
            model: p.filters
            Btn { required property var modelData; size: 22; text: modelData[1]; on: p.filter === modelData[0]; onActivated: { app.songs.show(modelData[0], q.text); rail.jump(0); p.pick() } }
        }
        Spin { width: Theme.px(290); size: 21; value: app.songs.artistName; options: app.songs.artists; onPicked: v => { app.songs.setArtist(v); rail.jump(0); Qt.callLater(p.pick) } }
        Spin { width: Theme.px(230); size: 21; value: app.songs.orderName; options: app.songs.sorts; onPicked: v => { app.songs.setOrder(v); rail.jump(0); Qt.callLater(p.pick) } }
    }
    Field {
        id: q
        anchors { right: parent.right; rightMargin: Theme.px(64); verticalCenter: chips.verticalCenter }
        width: Theme.px(340); height: Theme.px(56); size: 23
        hint: "Buscar en mis temas"; icon: 0xE721
        onTextChanged: { app.songs.show(p.filter, text); rail.jump(0); Qt.callLater(p.pick) }
        onAccepted: Nav.focus(railBox)
    }

    // ---- la cinta
    Focusable {
        id: railBox
        preferred: true
        hoverFocus: false
        enabled: rail.count > 0
        anchors { left: parent.left; right: parent.right; bottom: foot.top }
        height: Theme.px(330)
        arrow: d => {
            if (d !== "left" && d !== "right") return false
            const n = rail.currentIndex + (d === "right" ? 1 : -1)
            if (n >= 0 && n < rail.count) { rail.currentIndex = n; app.sfx("move") }
            return true
        }
        onActivated: if (p.cur) { if (p.cur.ready) { app.sfx("select"); ui.sing(p.sid) } else if (p.cur.status === "error") ui.songMenu(p.sid); else { app.sfx("error"); app.toast("Se está preparando: falta poco") } }
        ListView {
            id: rail
            anchors { fill: parent; topMargin: Theme.px(30); bottomMargin: Theme.px(10) }
            orientation: ListView.Horizontal
            spacing: Theme.px(22)
            model: app.songs
            cacheBuffer: Theme.px(1200)
            preferredHighlightBegin: Theme.px(64)
            preferredHighlightEnd: Theme.px(64 + 420)
            highlightRangeMode: ListView.ApplyRange
            highlightMoveDuration: Theme.calm ? 0 : 220
            header: Item { width: Theme.px(64) }
            footer: Item { width: Theme.px(64) }
            function jump(i) { if (count) { currentIndex = Math.max(0, Math.min(count - 1, i)); positionViewAtIndex(currentIndex, ListView.Contain) } }
            onCurrentIndexChanged: p.pick()
            WheelHandler { orientation: Qt.Vertical; onWheel: e => rail.flick(e.angleDelta.y * 12 * Theme.u, 0) }
            delegate: Item {
                id: card
                required property var model
                required property int index
                readonly property var s: model
                readonly property bool sel: ListView.isCurrentItem
                width: Theme.px(sel ? 404 : 300); height: rail.height
                Behavior on width { NumberAnimation { duration: Theme.calm ? 0 : 200; easing.type: Easing.OutCubic } }
                Cover {
                    id: cv
                    anchors { left: parent.left; right: parent.right; bottom: cap.top; bottomMargin: Theme.px(12) }
                    height: width * 0.5625
                    source: card.s.cover; label: card.s.title; seed: card.s.sid
                    opacity: card.s.ready ? 1 : 0.5
                    Rectangle { anchors { fill: parent; margins: -Theme.px(5) } radius: Theme.px(20); color: "transparent"; border.width: Theme.px(5); border.color: "white"; visible: card.sel && railBox.focused }
                    Rectangle { visible: card.s.chords === "web" || card.s.chords === "audio"; anchors { left: parent.left; top: parent.top; margins: Theme.px(10) } height: Theme.px(34); width: height * 1.3; radius: height / 2; color: "#d90b0711"; T { anchors.centerIn: parent; text: "🎸"; size: 19 } }
                    Rectangle { visible: card.s.best > 0 && card.s.ready; anchors { right: parent.right; top: parent.top; margins: Theme.px(10) } height: Theme.px(34); width: bs.implicitWidth + Theme.px(22); radius: height / 2; color: "#d90b0711"; T { id: bs; anchors.centerIn: parent; text: card.s.best.toLocaleString(Qt.locale("es_AR"), "f", 0); title: true; size: 20; color: Theme.gold } }
                    Rectangle { visible: !card.s.ready && card.s.status !== "error" || card.s.refining; anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Theme.px(12) } height: Theme.px(8); radius: 4; color: "#80000000"; Rectangle { height: parent.height; radius: 4; width: parent.width * card.s.progress; color: card.s.ready ? Theme.green : Theme.accent; Behavior on width { NumberAnimation { duration: 400 } } } }
                }
                T { id: cap; anchors { left: parent.left; right: parent.right; bottom: sub.top } text: card.s.title; title: true; size: card.sel ? 27 : 23; color: card.sel ? Theme.text : Theme.soft }
                T { id: sub; anchors { left: parent.left; right: parent.right; bottom: parent.bottom } text: card.s.ready ? card.s.artist : card.s.stage; size: 20; color: card.s.status === "error" ? Theme.bad : card.s.ready ? Theme.soft : Theme.accent }
                HoverHandler { cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: { Nav.pad = false; Nav.focus(railBox, true); if (card.sel) railBox.activate(); else { rail.currentIndex = card.index; app.sfx("move") } } }
                TapHandler { acceptedButtons: Qt.RightButton; onTapped: { rail.currentIndex = card.index; ui.songMenu(card.s.sid) } }
            }
        }
    }
    Item { id: foot; anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: Theme.px(64) } height: Theme.px(74); Hints { items: p.hints; anchors.verticalCenter: parent.verticalCenter } }
}
