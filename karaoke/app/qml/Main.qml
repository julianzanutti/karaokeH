import QtQuick
import QtQuick.Window

Window {
    id: ui
    width: 1440; height: 810
    minimumWidth: 960; minimumHeight: 540
    color: Theme.ink
    title: "KaraokeH"
    property bool full: app.prefsMap.fullscreen && !windowed
    visibility: full ? Window.FullScreen : Window.Maximized

    Binding { target: Theme; property: "u"; value: Math.min(ui.width / 1920, ui.height / 1080) }
    Binding { target: Theme; property: "lite"; value: !!app.prefsMap.lite_mode }
    Binding { target: Theme; property: "calm"; value: app.prefsMap.animations === "reduced" }

    readonly property var tabs: [["Songs", "Temas"], ["Add", "Agregar"], ["Queue", "Cola"], ...(app.appMode === "ensayo" ? [["Listas", "Listas"]] : []), ["Ranking", "Ranking"], ["Players", "Jugadores"], ["Settings", "Ajustes"]]
    property string page: "Songs"
    property var history: []
    property int lastSong: -1
    property color tint: Theme.accent
    readonly property bool onStage: app.stageObj.active
    readonly property bool top: tabs.some(t => t[0] === page)

    onOnStageChanged: if (onStage) for (const d of [...layer.children]) if (d.done) d.done(undefined) // empieza un tema: nada tapando la letra

    // ---------------------------------------------------------------- ir de una pantalla a otra
    function go(name, params, replace) {
        const it = loader.item
        if (it && it.dirty) { ask("¿Salir sin guardar?", "Los cambios de la letra se pierden.", "Salir", true, () => { it.dirty = false; go(name, params, replace) }); return }
        if (loader.item && loader.item.closed) loader.item.closed()
        if (!replace && loader.item && page !== name && !tabs.some(t => t[0] === name)) history = history.concat([[page, loader.item.params]])
        else if (tabs.some(t => t[0] === name)) history = []
        page = name
        loader.setSource(name + ".qml", { params: params || {} })
    }
    function back() {
        if (history.length) {
            const h = history[history.length - 1]
            history = history.slice(0, -1)
            app.sfx("back")
            if (loader.item.closed) loader.item.closed()
            page = h[0]
            loader.setSource(h[0] + ".qml", { params: h[1] || {} })
        } else if (page !== "Songs" && page !== "Inicio") { app.sfx("back"); go("Songs") }
        else dialog("Confirm", { heading: "¿Salir de KaraokeH?", text: "La cola y el ranking de esta noche quedan guardados.", yes: "Salir", reply: v => { if (v) ui.close() } })
    }
    function shift(d) {
        const i = tabs.findIndex(t => t[0] === page)
        if (i < 0) return
        app.sfx("open")
        go(tabs[(i + d + tabs.length) % tabs.length][0])
    }
    function dialog(file, props) {
        const c = Qt.createComponent(file + ".qml")
        if (c.status === Component.Error) { console.warn(c.errorString()); return null }
        return c.createObject(layer, props || {})
    }
    function keyboard(field) { dialog("Osk", { field: field }) }
    function ask(heading, text, yes, danger, fn) { dialog("Confirm", { heading: heading, text: text, yes: yes, danger: danger, reply: v => { if (v) fn() } }) }
    function songMenu(sid) { if (sid > 0) dialog("SongMenu", { sid: sid }) }
    property var procBox: null
    function openProc() { if (!procBox) { procBox = dialog("ProcQueue"); if (procBox) procBox.Component.destruction.connect(() => ui.procBox = null) } }
    function sing(sid) {
        const s = app.songInfo(sid) // no importa si el filtro puesto en Temas lo esconde
        if (s && s.ready) go("Lobby", { sid: sid })
        else app.toast("Todavía se está preparando")
    }

    // ---------------------------------------------------------------- teclado y mando: todo pasa por acá
    function act(a) {
        const s = Nav.scope()
        // el aviso "Le toca a..." responde solo si no hay un cuadro abierto encima (si no, Atrás cierra el cuadro)
        if (upNext.visible && s === loader.item && (a === "back" || a === "start")) { if (a === "back") app.waitUpNext(); else app.playUpNext(); return }
        if (s && s.input && s.input(a)) return
        if (a === "up" || a === "down" || a === "left" || a === "right") Nav.move(a)
        else if (a === "ok") Nav.ok()
        else if (a === "back") back()
        else if ((a === "lb" || a === "rb") && top && s === loader.item) shift(a === "rb" ? 1 : -1)
    }
    Connections {
        target: app
        function onAction(a) {
            if (ui.visibility === Window.Minimized || Qt.application.state !== Qt.ApplicationActive && !ui.onStage) return // el mando se está usando en otra cosa
            Nav.pad = true; if (Nav.keys) Nav.keys.forceActiveFocus(); ui.act(a) }
        function onToasted(t) { toasts.add(t) }
    }
    readonly property var keymap: ({ [Qt.Key_Up]: "up", [Qt.Key_Down]: "down", [Qt.Key_Left]: "left", [Qt.Key_Right]: "right",
        [Qt.Key_Return]: "ok", [Qt.Key_Enter]: "ok", [Qt.Key_Escape]: "back", [Qt.Key_Backspace]: "back", [Qt.Key_PageUp]: "lb", [Qt.Key_PageDown]: "rb",
        [Qt.Key_Home]: "lt", [Qt.Key_End]: "rt", [Qt.Key_Space]: "start", [Qt.Key_F2]: "y", [Qt.Key_F3]: "x" })
    Item {
        id: keys
        focus: true
        anchors.fill: parent
        Component.onCompleted: Nav.keys = keys
        Keys.onPressed: e => {
            Nav.pad = false
            e.accepted = true
            if (e.key === Qt.Key_F11) { app.setPref("fullscreen", !app.prefsMap.fullscreen); return }
            if (e.key === Qt.Key_F4 && !ui.onStage) { ui.openProc(); return }
            const a = ui.keymap[e.key]
            if (a) { if (!e.isAutoRepeat || a !== "ok") ui.act(a); return }
            const s = Nav.scope()
            if (s && s.letter && e.text && !(e.modifiers & (Qt.ControlModifier | Qt.AltModifier))) s.letter(e.text)
        }

        Backdrop {
            id: bg
            anchors.fill: parent
            running: app.prefsMap.bg_animated && !Theme.lite && !ui.onStage && ui.active
            visible: !ui.onStage
            tintA: ui.tint
            tintB: Qt.hsva((ui.tint.hsvHue + 0.72) % 1, 0.7, 0.9, 1)
        }
        Loader {
            id: loader
            anchors { fill: parent; topMargin: bar.visible ? bar.height : 0 }
            visible: !ui.onStage
            opacity: 0
            onLoaded: {
                Nav.scopes = [item].concat(Nav.scopes.filter(x => x && x !== item && x.parent === layer))
                Nav.current = null
                item.opened()
                fadeIn.restart()
                Qt.callLater(Nav.ensure)
            }
            NumberAnimation { id: fadeIn; target: loader; property: "opacity"; from: 0; to: 1; duration: Theme.mid }
        }

        // ------------------------------------------------------------ barra de arriba
        Item {
            id: bar
            visible: !ui.onStage && ui.page !== "Inicio"
            anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: Theme.px(64); rightMargin: Theme.px(64) }
            height: Theme.px(112)
            // las pestañas van al centro, pero se corren si la píldora de la cola (o los celulares) no les dejan lugar;
            // si ni así entran, la píldora de la cola queda en corto (ícono y número)
            readonly property real procFull: procPill.visible ? pqFull.implicitWidth + Theme.px(22 + 10 + 40) + rightRow.spacing : 0
            readonly property bool tight: width - leftRow.width - (celBox.width + clock.width + rightRow.spacing + procFull) - Theme.px(48) < tabRow.width
            Row {
                id: leftRow
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.px(14)
                T { text: "Karaoke"; title: true; size: 38; anchors.verticalCenter: parent.verticalCenter }
                Rectangle { width: h.width + Theme.px(20); height: Theme.px(48); radius: Theme.px(10); color: Theme.accent; rotation: -6; anchors.verticalCenter: parent.verticalCenter; T { id: h; anchors.centerIn: parent; text: "H"; title: true; size: 38 } }
                Rectangle { // modo: karaoke o ensayo (toca para cambiar)
                    readonly property bool ens: app.appMode === "ensayo"
                    width: mo.implicitWidth + Theme.px(40); height: Theme.px(50); anchors.verticalCenter: parent.verticalCenter; radius: height / 2
                    color: mh.hovered ? Theme.text : ens ? "#2a9fd0" : Qt.alpha(Theme.accent, 0.85)
                    T { id: mo; anchors.centerIn: parent; text: (parent.ens ? "🎸 Ensayo" : "🎤 Karaoke") + "  ⇄"; title: true; size: 21; color: mh.hovered ? Theme.ink : "white" }
                    HoverHandler { id: mh; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: { app.sfx("open"); ui.go("Inicio") } }
                }
                Rectangle {
                    visible: app.newsObj.found; anchors.verticalCenter: parent.verticalCenter
                    width: nue.implicitWidth + Theme.px(32); height: Theme.px(46); radius: height / 2; color: nh.hovered ? Theme.text : Theme.accent
                    T { id: nue; anchors.centerIn: parent; text: "Actualizar"; size: 21; color: nh.hovered ? Theme.ink : "white" }
                    HoverHandler { id: nh; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: app.newsObj.press() }
                }
            }
            Row {
                id: tabRow
                anchors.centerIn: parent
                anchors.horizontalCenterOffset: {
                    const c = bar.width / 2, w = tabRow.width / 2
                    const hi = rightRow.x - Theme.px(24) - w, lo = leftRow.width + Theme.px(24) + w
                    return Math.max(lo, Math.min(c + Theme.px(70), hi)) - c
                }
                spacing: Theme.px(2)
                PadKey { action: "lb"; size: 20; anchors.verticalCenter: parent.verticalCenter; opacity: ui.top ? 1 : 0.2 }
                Item { width: Theme.px(10); height: 1 }
                Repeater {
                    model: ui.tabs
                    Item {
                        required property var modelData
                        readonly property bool on: ui.page === modelData[0] || (!ui.top && modelData[0] === "Songs")
                        readonly property int badge: modelData[0] === "Queue" ? app.roomMap.queue.length : modelData[0] === "Add" ? app.wipCount : 0
                        width: lbl.implicitWidth + Theme.px(badge > 0 ? 62 : 34); height: Theme.px(60)
                        Rectangle { anchors { bottom: parent.bottom; horizontalCenter: parent.horizontalCenter } width: parent.on ? lbl.implicitWidth : 0; height: Theme.px(5); radius: 3; color: Theme.accent; Behavior on width { NumberAnimation { duration: Theme.mid; easing.type: Easing.OutCubic } } }
                        T { id: lbl; anchors { horizontalCenter: parent.horizontalCenter; horizontalCenterOffset: parent.badge > 0 ? -Theme.px(14) : 0; verticalCenter: parent.verticalCenter } text: modelData[1]; title: true; size: 26; color: parent.on || hh.hovered ? Theme.text : Theme.soft }
                        Rectangle { visible: parent.badge > 0; anchors { left: lbl.right; leftMargin: Theme.px(2); top: lbl.top; topMargin: -Theme.px(6) } width: Math.max(height, bt.implicitWidth + Theme.px(12)); height: Theme.px(28); radius: height / 2; color: Theme.gold; T { id: bt; anchors.centerIn: parent; text: parent.parent.badge; title: true; size: 19; color: Theme.ink } }
                        HoverHandler { id: hh; cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: { app.sfx("open"); ui.go(modelData[0]) } }
                    }
                }
                Item { width: Theme.px(10); height: 1 }
                PadKey { action: "rb"; size: 20; anchors.verticalCenter: parent.verticalCenter; opacity: ui.top ? 1 : 0.2 }
            }
            Row {
                id: rightRow
                anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                spacing: Theme.px(20)
                Rectangle { // la cola de preparación: se ve desde todas las pantallas y se abre con un toque (o F4)
                    id: procPill
                    readonly property var pv: app.procView
                    readonly property string full: pv.holdAll ? "Cola en pausa" : pv.count ? "Preparando " + pv.count : pv.errors.length + (pv.errors.length === 1 ? " con error" : " con errores")
                    T { id: pqFull; visible: false; size: 23; text: parent.full }
                    visible: pv.busy
                    width: pq.implicitWidth + Theme.px(40); height: Theme.px(54); radius: height / 2; clip: true
                    color: qh.hovered ? Theme.text : pv.errors.length && !pv.count ? Qt.alpha(Theme.bad, 0.5) : Theme.raised
                    Rectangle { visible: !!parent.pv.current && !qh.hovered; height: parent.height; radius: parent.radius; color: Qt.alpha(Theme.accent, 0.45)
                        width: parent.width * (parent.pv.current ? parent.pv.current.progress : 0); Behavior on width { NumberAnimation { duration: 400 } } }
                    Row { id: pq; anchors.centerIn: parent; spacing: Theme.px(10)
                        Icon { code: parent.parent.pv.holdAll ? 0xE769 : 0xE896; size: 22; color: qh.hovered ? Theme.ink : Theme.text; anchors.verticalCenter: parent.verticalCenter }
                        T { size: 23; color: qh.hovered ? Theme.ink : Theme.text; anchors.verticalCenter: parent.verticalCenter
                            readonly property var pv: parent.parent.pv
                            text: !bar.tight ? parent.parent.full : pv.holdAll ? "Pausa" : pv.count ? "" + pv.count : "" + pv.errors.length } }
                    HoverHandler { id: qh; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: ui.openProc() }
                }
                Rectangle {
                    id: celBox
                    width: cel.implicitWidth + Theme.px(40); height: Theme.px(54); radius: height / 2; color: ch.hovered ? Theme.text : Theme.raised
                    Row { id: cel; anchors.centerIn: parent; spacing: Theme.px(10)
                        Icon { code: 0xE8EA; size: 22; color: ch.hovered ? Theme.ink : Theme.text; anchors.verticalCenter: parent.verticalCenter }
                        T { text: app.roomMap.phones.length ? app.roomMap.phones.join(", ") : "Celulares"; size: 23; color: ch.hovered ? Theme.ink : Theme.text; width: Math.min(implicitWidth, Theme.px(260)); anchors.verticalCenter: parent.verticalCenter } }
                    HoverHandler { id: ch; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: ui.dialog("Phones") }
                }
                T { id: clock; title: true; size: 28; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter
                    function tick() { text = new Date().toLocaleTimeString(Qt.locale("es_AR"), "HH:mm") }
                    Component.onCompleted: tick(); Timer { interval: 5000; running: true; repeat: true; onTriggered: clock.tick() } }
            }
        }

        StageView { id: stageView; anchors.fill: parent; visible: ui.onStage }
        Item { id: layer; anchors.fill: parent; onChildrenChanged: app.setDialogs(children.length > 0) } // ventanas

        // ------------------------------------------------------------ avisos
        Column {
            id: toasts
            anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: Theme.px(110) }
            spacing: Theme.px(12)
            property var waiting: [] // con cinco en pantalla, los demás esperan su lugar
            function add(t) { if (children.length > 4) { if (waiting.length < 20) waiting.push(t); return } toastC.createObject(toasts, { text: t }) }
            function more() { while (waiting.length && children.length <= 4) toastC.createObject(toasts, { text: waiting.shift() }) }
            Component {
                id: toastC
                Rectangle {
                    id: to
                    property string text
                    anchors.horizontalCenter: parent ? parent.horizontalCenter : undefined
                    width: Math.min(tt.implicitWidth + Theme.px(64), Theme.px(1300)); height: tt.implicitHeight + Theme.px(34); radius: Theme.px(24); color: "#f2ffffff"
                    T { id: tt; anchors.centerIn: parent; width: Math.min(implicitWidth, Theme.px(1230)); text: to.text; size: 26; color: Theme.ink; wrapMode: Text.Wrap }
                    SequentialAnimation on opacity { NumberAnimation { from: 0; to: 1; duration: 160 } PauseAnimation { duration: 2600 + to.text.length * 25 } NumberAnimation { to: 0; duration: 260 } ScriptAction { script: to.destroy() } }
                    Component.onDestruction: Qt.callLater(toasts.more)
                }
            }
        }

        // ------------------------------------------------------------ mientras arranca el cerebro
        Rectangle {
            anchors.fill: parent; color: Theme.ink; visible: opacity > 0; opacity: app.online ? 0 : 1
            Behavior on opacity { NumberAnimation { duration: 400 } }
            MouseArea { anchors.fill: parent; enabled: parent.visible; hoverEnabled: true }
            Column {
                anchors.centerIn: parent; spacing: Theme.px(34)
                Row { anchors.horizontalCenter: parent.horizontalCenter; spacing: Theme.px(22)
                    T { text: "Karaoke"; title: true; size: 110 }
                    Rectangle { width: Theme.px(120); height: Theme.px(128); radius: Theme.px(22); color: Theme.accent; rotation: -6; T { anchors.centerIn: parent; text: "H"; title: true; size: 110 } } }
                Rectangle { anchors.horizontalCenter: parent.horizontalCenter; width: Theme.px(420); height: Theme.px(8); radius: 4; color: Theme.raised; clip: true
                    Rectangle { width: parent.width * 0.35; height: parent.height; radius: 4; color: Theme.accent; SequentialAnimation on x { loops: Animation.Infinite; running: !app.online; NumberAnimation { from: -Theme.px(150); to: Theme.px(420); duration: 1100; easing.type: Easing.InOutQuad } } } }
                T { anchors.horizontalCenter: parent.horizontalCenter; text: app.songTotal ? "Reconectando…" : "Preparando la noche…"; size: 28; color: Theme.soft }
            }
        }
    }
    // ---- la cola avanza sola: "le toca a ..." con unos segundos para cancelar
    Rectangle {
        id: upNext
        property var info: null
        property real secs: 0
        visible: !!info && !ui.onStage
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: Theme.px(40) }
        width: Theme.px(1100); height: Theme.px(170); radius: Theme.px(34); color: "#f51d1429"; border.width: Theme.px(3); border.color: Theme.accent
        Connections { target: app; function onUpNext(v) { upNext.info = v; if (v) { upNext.secs = v.seconds; app.sfx("open") } } }
        Timer { running: upNext.visible; interval: 1000; repeat: true; onTriggered: upNext.secs = Math.max(0, upNext.secs - 1) }
        Cover { id: unc; anchors { left: parent.left; leftMargin: Theme.px(24); verticalCenter: parent.verticalCenter } width: Theme.px(216); height: Theme.px(122); source: upNext.info ? upNext.info.cover : ""; label: upNext.info ? upNext.info.title : "" }
        Column { anchors { left: unc.right; leftMargin: Theme.px(28); right: unBtns.left; rightMargin: Theme.px(20); verticalCenter: parent.verticalCenter } spacing: Theme.px(4)
            T { text: "Le toca a " + (upNext.info ? upNext.info.who : ""); size: 26; color: Theme.gold; width: parent.width }
            T { text: upNext.info ? upNext.info.title : ""; title: true; size: 44; width: parent.width }
            T { text: "Empieza en " + upNext.secs + " s"; size: 24; color: Theme.soft } }
        Row { id: unBtns; anchors { right: parent.right; rightMargin: Theme.px(28); verticalCenter: parent.verticalCenter } spacing: Theme.px(14)
            Btn { text: "Ya"; primary: true; size: 26; navigable: false; onActivated: app.playUpNext() }
            Btn { text: "Esperar"; size: 26; navigable: false; onActivated: app.waitUpNext() } }
    }
    DropArea {
        anchors.fill: parent
        onEntered: d => d.accepted = d.hasUrls && !ui.onStage
        onDropped: d => { app.importFiles(d.urls); ui.go("Add") }
        Rectangle { anchors.fill: parent; visible: parent.containsDrag; color: "#cc0b0711"; border.width: Theme.px(8); border.color: Theme.accent; T { anchors.centerIn: parent; text: "Soltá los temas acá"; title: true; size: 64 } }
    }
    property bool notesWaiting: false // las novedades se muestran recién cuando la app terminó de arrancar
    function showNotes() { if (!app.online) { notesWaiting = true; return } notesWaiting = false; dialog("Novedades") }
    Connections { target: app; function onOnlineChanged() { if (ui.notesWaiting && app.online) Qt.callLater(ui.showNotes) } }
    Connections {
        target: app.newsObj
        function onShowNotes() { ui.showNotes() }
        function onAsk(heading, text) { ui.ask(heading, text, "Actualizar", false, () => app.newsObj.install()) }
        function onQuit() { ui.close() }
    }
    Connections {
        target: app.stageObj
        function onFinished(data) {
            if ((data.setup.instrument || "voz") !== "voz" && ui.page === "Lobby" && !app.roomMap.queue.length) { Qt.callLater(Nav.ensure); return } // ensayando: se queda para tocarlo otra vez
            if (data.results.length && app.prefsMap.results_screen) ui.go("Results", data, true)
            else if (app.roomMap.queue.length) app.nextInQueue()
            else if (ui.page === "Lobby" || ui.page === "Results") ui.go("Songs")
            Qt.callLater(Nav.ensure)
        }
        function onClosed() { if (ui.page === "Results") ui.go("Songs"); Qt.callLater(Nav.ensure) }
    }
    Component.onCompleted: { go(firstPage || "Inicio"); requestActivate() }
}
