import QtQuick

// Elegir tema: géneros arriba, una grilla con muchos temas a la vista y el elegido a la derecha, grande.
Page {
    id: p
    hints: [["ok", "Cantar"], ["x", "Buscar"], ["y", "Opciones"], ["lt", "Página"], ["back", "Salir"]]
    property int sid: -1
    property var d: null // letra, récords y dificultad del elegido
    property string filter: app.songs.filterName
    readonly property bool rehearse: app.appMode === "ensayo"
    readonly property var filters: [["all", "Todas"], ["fav", "★ Favoritas"], ["duet", "Duetos"]].concat(rehearse ? [["chords", "🎸 Con acordes"], ["learn", "📖 En estudio"]] : []).concat(app.wipCount ? [["wip", "En camino (" + app.wipCount + ")"]] : [])
    readonly property var gcolors: ({ "Cumbia": "#ff8a3d", "Cuarteto": "#ff3df2", "Romántica": "#ff3d7f", "Pop latino": "#3dd6ff", "Rock nacional": "#b43dff",
        "Rock": "#9d7bff", "Pop": "#5dc8ff", "Tropical": "#ffd23d", "Ranchera": "#5dff9b", "Folklore": "#d9a45d", "Tango": "#e0e0e0", "Reggaetón": "#3dffb4", "Electrónica": "#4dffea", "Infantil": "#ffb3d9" })
    function gcolor(g) { return gcolors[g] || Theme.soft }

    function opened() {
        app.songs.show(["all", "fav", "chords", "learn", "duet", "wip"].indexOf(filter) >= 0 && (filter !== "chords" && filter !== "learn" || rehearse) && (filter !== "wip" || app.wipCount) ? filter : "all", q.text)
        const r = app.songs.rowOf(ui.lastSong); grid.jump(r >= 0 ? r : 0); Nav.focus(gridBox, true); pick()
        app.setIdle(true)
    }
    function closed() { app.previewStop(); app.setIdle(false) }
    // El pedacito suena solo si el mouse está encima del tema (o si se llegó a él moviéndose con el mando o las
    // flechas). Al abrir la app o la pantalla no suena nada, y apenas el mouse sale del tema se corta.
    property bool moved: false
    function pick() {
        const id = app.songs.idAt(grid.currentIndex)
        const want = moved
        moved = false
        if (id === sid) return
        sid = id
        d = null
        listen.stop(); app.previewStop()
        if (id > 0) { ui.lastSong = id; settle.restart(); if (want) listen.restart() }
    }
    function hush() { listen.stop(); app.previewStop() }
    property bool filled: false
    function refill() { // llegó el catálogo: se para en el último tema (o en el primero)
        if (!filled && grid.count) { filled = true; const r = app.songs.rowOf(ui.lastSong); grid.jump(r >= 0 ? r : 0); Nav.focus(gridBox, true) }
        pick()
    }
    Timer { id: settle; interval: 220; onTriggered: { const id = p.sid; app.songDetail(id, x => { if (p && p.sid === id) p.d = x }) } }
    Timer { id: listen; interval: 550; onTriggered: app.preview(p.sid) } // el pedacito suena si se queda un rato en el tema
    Connections { target: app.songs; function onCountChanged() { Qt.callLater(p.refill) } }
    Connections { target: app; function onSongReady(id) { if (id === p.sid) { p.d = null; settle.restart() } } }
    function letter(c) { if (/[\wñáéíóú]/i.test(c)) { Nav.focus(q, true); q.append(c) } }
    function setGenre(g) { app.songs.setGenre(g); grid.jump(0); Qt.callLater(p.pick) }
    function input(a) {
        if (a === "x") { if (Nav.pad) ui.keyboard(q); else Nav.focus(q); return true }
        if (a === "y") { ui.songMenu(sid); return true }
        if (a === "start") { p.go(); return true }
        if (a === "lt" || a === "rt") { grid.jump(grid.currentIndex + (a === "rt" ? 1 : -1) * grid.cols * 3); app.sfx("move"); return true }
        if (a === "back" && q.text) { q.text = ""; Nav.focus(gridBox, true); return true }
        if (a === "back" && app.songs.genreName) { setGenre(""); return true }
        return false
    }
    function go() {
        if (!cur) return
        if (cur.ready) { app.sfx("select"); ui.sing(sid) }
        else if (cur.status === "error") ui.songMenu(sid)
        else { app.sfx("error"); app.toast("Se está preparando: falta poco") }
    }
    readonly property var cur: grid.currentItem ? grid.currentItem.s : null

    // ---- fondo: la portada del tema elegido, apenas
    Item {
        anchors { fill: parent; topMargin: -Theme.px(112) }
        Image {
            id: bigA; anchors.fill: parent; fillMode: Image.PreserveAspectCrop; asynchronous: true; opacity: 0; sourceSize.width: 960
            property string want: p.cur ? p.cur.cover : ""
            onWantChanged: swap.restart()
            onStatusChanged: if (status === Image.Ready) fade.restart()
            Timer { id: swap; interval: 350; onTriggered: { bigA.opacity = 0; bigA.source = bigA.want } }
            NumberAnimation { id: fade; target: bigA; property: "opacity"; to: 0.3; duration: Theme.calm ? 0 : 600 }
        }
        Rectangle { anchors.fill: parent; gradient: Gradient { orientation: Gradient.Horizontal; GradientStop { position: 0; color: "#f20b0711" } GradientStop { position: 0.6; color: "#d00b0711" } GradientStop { position: 1; color: "#700b0711" } } }
    }

    // ---- géneros
    ListView {
        id: genres
        anchors { left: parent.left; right: q.left; top: parent.top; leftMargin: Theme.px(64); rightMargin: Theme.px(24) }
        height: Theme.px(60)
        orientation: ListView.Horizontal; spacing: Theme.px(10); clip: true
        model: app.songs.genres
        boundsBehavior: Flickable.StopAtBounds
        delegate: Btn {
            required property var modelData
            required property int index
            size: 23
            text: modelData.t + "  " + modelData.n
            on: app.songs.genreName === modelData.v
            tint: modelData.v ? p.gcolor(modelData.v) : Theme.accent
            onActivated: p.setGenre(modelData.v)
            onFocusedChanged: if (focused) genres.positionViewAtIndex(index, ListView.Contain)
        }
        WheelHandler { orientation: Qt.Vertical; onWheel: e => genres.flick(e.angleDelta.y * 8 * Theme.u, 0) }
    }
    Field {
        id: q
        anchors { right: parent.right; rightMargin: Theme.px(64); verticalCenter: genres.verticalCenter }
        width: Theme.px(400); height: Theme.px(58); size: 23
        hint: "Buscar tema, artista o género"; icon: 0xE721
        onTextChanged: { app.songs.show(p.filter, text); grid.jump(0); Qt.callLater(p.pick) }
        onAccepted: Nav.focus(gridBox)
    }
    // ---- filtros
    Row {
        id: chips
        anchors { left: parent.left; leftMargin: Theme.px(64); top: genres.bottom; topMargin: Theme.px(12) }
        spacing: Theme.px(10)
        Repeater {
            model: p.filters
            Btn { required property var modelData; size: 19; text: modelData[1]; on: p.filter === modelData[0]; onActivated: { app.songs.show(modelData[0], q.text); grid.jump(0); p.pick() } }
        }
        Item { width: Theme.px(14); height: 1 }
        Btn { visible: app.songs.artists.length > 13; size: 19; icon: 0xE77B; on: app.songs.artistName !== ""; text: (app.songs.artists.find(x => x.v === app.songs.artistName) || { t: "Artista" }).t
            onActivated: ui.dialog("Elegir", { heading: "¿Qué artista?", options: app.songs.artists, value: app.songs.artistName, reply: v => { if (v !== undefined) { app.songs.setArtist(v); grid.jump(0); Qt.callLater(p.pick) } } }) }
        Spin { visible: app.songs.artists.length <= 13; width: Theme.px(330); height: Theme.px(46); size: 19; value: app.songs.artistName; options: app.songs.artists; onPicked: v => { app.songs.setArtist(v); grid.jump(0); Qt.callLater(p.pick) } }
        Spin { width: Theme.px(250); height: Theme.px(46); size: 19; value: app.songs.orderName; options: app.songs.sorts; onPicked: v => { app.songs.setOrder(v); grid.jump(0); Qt.callLater(p.pick) } }
    }
    T { anchors { right: side.right; verticalCenter: chips.verticalCenter } text: grid.count + (grid.count === 1 ? " tema" : " temas"); size: 21; color: Theme.soft }

    // ---- sin temas
    Column {
        visible: app.songs.count === 0 && app.online
        anchors { left: parent.left; leftMargin: Theme.px(64); verticalCenter: parent.verticalCenter }
        spacing: Theme.px(26)
        T { title: true; size: 84; text: app.songTotal ? "No hay temas así" : "Tu escenario está vacío" }
        T { size: 30; color: Theme.soft; text: app.songTotal ? "Probá con otra búsqueda, otro género o cambiá el filtro." : "Buscá el primero en YouTube: en unos 20 segundos ya se puede cantar." }
        Btn { text: app.songTotal ? "Buscarlo en YouTube" : "Agregar un tema"; primary: true; icon: 0xE710; onActivated: ui.go("Add", { query: q.text }) }
    }

    // ---- la grilla
    Focusable {
        id: gridBox
        preferred: true
        hoverFocus: false
        enabled: grid.count > 0
        anchors { left: parent.left; right: side.left; top: chips.bottom; bottom: foot.top; leftMargin: Theme.px(48); rightMargin: Theme.px(24); topMargin: Theme.px(16) }
        arrow: dir => {
            const i = grid.currentIndex, c = grid.cols
            let n = i
            if (dir === "left") { if (i % c === 0) return false; n = i - 1 }
            else if (dir === "right") { if (i % c === c - 1 || i === grid.count - 1) return false; n = i + 1 }
            else if (dir === "up") { if (i < c) return false; n = i - c }
            else if (dir === "down") { n = Math.min(grid.count - 1, i + c); if (Math.floor(n / c) === Math.floor(i / c)) return true }
            p.moved = true; grid.currentIndex = n; app.sfx("move")
            return true
        }
        onActivated: p.go()
        GridView {
            id: grid
            anchors.fill: parent
            readonly property int cols: Math.max(3, Math.floor(width / Theme.px(212)))
            cellWidth: Math.floor(width / cols); cellHeight: Math.round(cellWidth * 0.5625 + Theme.px(78))
            model: app.songs
            clip: true
            cacheBuffer: Theme.px(800)
            highlightRangeMode: GridView.ApplyRange
            preferredHighlightBegin: Theme.px(10); preferredHighlightEnd: height - Theme.px(10)
            highlightMoveDuration: Theme.calm ? 0 : 200
            boundsBehavior: Flickable.StopAtBounds
            function jump(i) { if (count) { currentIndex = Math.max(0, Math.min(count - 1, i)); positionViewAtIndex(currentIndex, GridView.Contain) } }
            onCurrentIndexChanged: p.pick()
            delegate: Item {
                id: card
                required property var model
                required property int index
                readonly property var s: model
                readonly property bool sel: GridView.isCurrentItem
                width: grid.cellWidth; height: grid.cellHeight
                Item {
                    anchors { fill: parent; margins: Theme.px(9) }
                    scale: card.sel ? 1.04 : hov.hovered ? 1.02 : 1
                    Behavior on scale { NumberAnimation { duration: Theme.fast; easing.type: Easing.OutCubic } }
                    Cover {
                        id: cv
                        width: parent.width; height: width * 0.5625
                        source: card.s.cover; label: card.s.title; seed: card.s.sid
                        opacity: card.s.ready ? 1 : 0.45
                        radius: Theme.px(14)
                        Rectangle { anchors { fill: parent; margins: -Theme.px(5) } radius: Theme.px(18); color: "transparent"; border.width: Theme.px(5); border.color: "white"; visible: card.sel && gridBox.focused }
                        Rectangle { visible: card.s.genre !== "" && !p.rehearse; anchors { left: parent.left; top: parent.top; margins: Theme.px(8) } height: Theme.px(28); width: gt.implicitWidth + Theme.px(18); radius: height / 2; color: "#d90b0711"
                            T { id: gt; anchors.centerIn: parent; text: card.s.genre; size: 15; color: p.gcolor(card.s.genre) } }
                        Rectangle { visible: p.rehearse && (card.s.chords === "web" || card.s.chords === "audio"); anchors { left: parent.left; top: parent.top; margins: Theme.px(8) } height: Theme.px(30); width: height * 1.3; radius: height / 2; color: "#d90b0711"; T { anchors.centerIn: parent; text: "🎸"; size: 16 } }
                        Rectangle { visible: card.s.favorite; anchors { right: parent.right; top: parent.top; margins: Theme.px(8) } height: Theme.px(30); width: height; radius: height / 2; color: "#d90b0711"; T { anchors.centerIn: parent; text: "★"; size: 18; color: Theme.gold } }
                        Rectangle { visible: card.s.best > 0 && card.s.ready; anchors { right: parent.right; bottom: parent.bottom; margins: Theme.px(8) } height: Theme.px(28); width: bs.implicitWidth + Theme.px(18); radius: height / 2; color: "#d90b0711"; T { id: bs; anchors.centerIn: parent; text: "🏆 " + card.s.best.toLocaleString(Qt.locale("es_AR"), "f", 0); title: true; size: 15; color: Theme.gold } }
                        Rectangle { visible: !card.s.ready && card.s.status !== "error" || card.s.refining; anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Theme.px(10) } height: Theme.px(7); radius: 4; color: "#80000000"; Rectangle { height: parent.height; radius: 4; width: parent.width * card.s.progress; color: card.s.ready ? Theme.green : Theme.accent; Behavior on width { NumberAnimation { duration: 400 } } } }
                    }
                    T { id: cap; anchors { left: parent.left; right: parent.right; top: cv.bottom; topMargin: Theme.px(8) } text: card.s.title; title: true; size: 21; color: card.sel ? Theme.text : "#e6ddf0" }
                    T { anchors { left: parent.left; right: parent.right; top: cap.bottom; topMargin: Theme.px(1) } text: card.s.status === "error" ? "No se pudo preparar" : card.s.ready ? card.s.artist : card.s.stage; size: 18; color: card.s.status === "error" ? Theme.bad : card.s.ready ? Theme.soft : Theme.accent }
                }
                HoverHandler { id: hov; cursorShape: Qt.PointingHandCursor; onHoveredChanged: { if (hovered) hoverPick.restart(); else { hoverPick.stop(); if (card.sel) p.hush() } } }
                Timer { id: hoverPick; interval: 160; onTriggered: if (hov.hovered) { if (!card.sel) { Nav.pad = false; Nav.focus(gridBox, true); p.moved = true; grid.currentIndex = card.index } else listen.restart() } }
                TapHandler { onTapped: { Nav.pad = false; Nav.focus(gridBox, true); if (card.sel) p.go(); else { p.moved = true; grid.currentIndex = card.index; app.sfx("move") } } }
                TapHandler { acceptedButtons: Qt.RightButton; onTapped: { grid.currentIndex = card.index; ui.songMenu(card.s.sid) } }
            }
        }
        Rectangle { // barrita de cuánto falta de la lista
            visible: grid.contentHeight > grid.height
            anchors { right: parent.right; rightMargin: -Theme.px(14) }
            y: grid.visibleArea.yPosition * parent.height; width: Theme.px(6); radius: 3; color: Theme.line
            height: Math.max(Theme.px(40), grid.visibleArea.heightRatio * parent.height)
        }
    }

    // ---- el elegido
    Rectangle {
        id: side
        anchors { right: parent.right; rightMargin: Theme.px(64); top: chips.bottom; topMargin: Theme.px(16); bottom: foot.top }
        width: Theme.px(470); radius: Theme.px(28); color: Theme.panel
        visible: !!p.cur
        Column {
            anchors { fill: parent; margins: Theme.px(24) }
            spacing: Theme.px(12)
            Cover { width: parent.width; height: width * 0.5625; source: p.cur ? p.cur.cover : ""; label: p.cur ? p.cur.title : ""; seed: p.cur ? p.cur.sid : 0; radius: Theme.px(18) }
            Item { width: 1; height: Theme.px(4) }
            T { width: parent.width; text: p.cur ? p.cur.artist : ""; title: true; size: 27; color: Theme.gold }
            T { width: parent.width; text: p.cur ? p.cur.title : ""; title: true; size: 50; wrapMode: Text.Wrap; maximumLineCount: 3; lineHeight: 0.92; fontSizeMode: Text.Fit; minimumPixelSize: Theme.px(30); height: Math.min(implicitHeight, Theme.px(150)) }
            Flow {
                width: parent.width; spacing: Theme.px(10)
                component Pill: Rectangle { property alias text: pt.text; property color ink: Theme.text; height: Theme.px(38); width: pt.implicitWidth + Theme.px(26); radius: height / 2; color: Theme.raised; T { id: pt; anchors.centerIn: parent; size: 19; color: parent.ink } }
                Pill { visible: !!p.cur && p.cur.genre !== ""; text: p.cur ? p.cur.genre : ""; ink: p.gcolor(p.cur ? p.cur.genre : "") }
                Pill { visible: !!p.cur && p.cur.duration !== "0:00"; text: p.cur ? "⏱ " + p.cur.duration : "" }
                Pill { visible: !!p.cur && p.cur.duet; text: "💞 Dueto" }
                Pill { visible: !!p.cur && p.cur.favorite; text: "★ Favorita"; ink: Theme.gold }
                Pill { visible: !!p.cur && p.cur.key !== 0; text: p.cur ? "Tono " + (p.cur.key > 0 ? "+" : "") + p.cur.key : "" }
                Pill { visible: p.rehearse && !!p.cur && p.cur.state !== ""; text: p.cur ? ({ aprendiendo: "📖 Aprendiendo", casi: "👌 Casi lista", lista: "✅ Lista para tocar" })[p.cur.state] || "" : ""; ink: Theme.green }
                Pill { visible: p.rehearse && !!p.cur && p.cur.practice !== ""; text: p.cur ? p.cur.practice : "" }
                Pill { visible: p.rehearse && !!p.cur && p.cur.songKey !== ""; text: p.cur ? "En " + p.cur.songKey + (p.cur.bpm ? " · " + p.cur.bpm + " bpm" : "") : "" }
                Pill { visible: p.rehearse && !!p.cur && (p.cur.chords === "web" || p.cur.chords === "audio"); text: p.cur && p.cur.chords === "web" ? "🎸 Cifrado" : "🎸 Acordes"; ink: Theme.cyan }
            }
            Row { visible: !!p.d && p.d.difficulty > 0; spacing: Theme.px(5)
                T { text: "Dificultad "; size: 21; color: Theme.soft }
                Repeater { model: 5; Rectangle { required property int index; width: Theme.px(22); height: Theme.px(11); radius: 4; anchors.verticalCenter: parent.verticalCenter; color: p.d && index < p.d.difficulty ? Theme.gold : Theme.line } } }
            T {
                width: parent.width; size: 21; wrapMode: Text.Wrap; maximumLineCount: 3
                color: p.cur && p.cur.status === "error" ? Theme.bad : Theme.soft
                text: !p.cur ? "" : p.cur.status === "error" ? p.cur.error : !p.cur.ready ? p.cur.stage + " · " + Math.round(p.cur.progress * 100) + " %"
                    : p.d && p.d.scores.length ? "🏆 Récord: " + (p.d.scores[0].name || "Invitado") + " con " + p.d.scores[0].score.toLocaleString(Qt.locale("es_AR"), "f", 0) : p.d ? "Todavía no la cantó nadie" : " "
            }
        }
        Column {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Theme.px(24) }
            spacing: Theme.px(12)
            Btn { width: parent.width; size: 30; primary: true; icon: p.cur && p.cur.status === "error" ? 0xE72C : 0xE768; enabled: !!p.cur && (p.cur.ready || p.cur.status === "error")
                text: !p.cur ? "" : p.cur.status === "error" ? "Ver qué pasó" : p.cur.ready ? (p.rehearse ? "Cantar o tocar" : "¡A cantar!") : "Preparándose…"; onActivated: p.go() }
            Row { width: parent.width; spacing: Theme.px(12)
                Btn { width: (parent.width - Theme.px(24)) / 3; size: 20; icon: 0xE710; text: "Cola"; enabled: !!p.cur && p.cur.status !== "error"
                    onActivated: { const id = p.sid; ui.dialog("PickPlayer", { heading: "¿Quién la canta?", reply: r => { if (r !== undefined) { app.send({ type: "enqueue", song_id: id, players: r ? [r] : [], mode: "solo" }); app.toast("Anotado en la cola") } } }) } }
                Btn { width: (parent.width - Theme.px(24)) / 3; size: 20; icon: p.cur && p.cur.favorite ? 0xE735 : 0xE734; text: "Favorita"; on: !!p.cur && p.cur.favorite
                    onActivated: if (p.cur) app.call("POST", "/api/songs/" + p.sid + "/favorite", { on: !p.cur.favorite }, () => {}) }
                Btn { width: (parent.width - Theme.px(24)) / 3; size: 20; icon: 0xE712; text: "Más"; onActivated: ui.songMenu(p.sid) }
            }
        }
    }
    Item { id: foot; anchors { left: parent.left; right: parent.right; bottom: parent.bottom; leftMargin: Theme.px(64) } height: Theme.px(70); Hints { items: p.hints; anchors.verticalCenter: parent.verticalCenter } }
}
