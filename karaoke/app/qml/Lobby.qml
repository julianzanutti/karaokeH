import QtQuick

// Preparar el tema: cómo se juega, quiénes cantan y cómo suena. Las pistas se cargan mientras tanto.
Page {
    id: p
    readonly property var lb: app.lobbyObj
    readonly property var o: lb.options
    readonly property var song: lb.songInfo
    hints: [["ok", "Elegir"], ["lr", "Cambiar"], ["start", "¡A cantar!"], ["back", "Volver"]]
    function opened() { lb.open(params.sid); ui.lastSong = params.sid; Nav.focus(goBtn, true) }
    function closed() { lb.close() }
    function sing() { if (lb.isReady) { app.sfx("select"); lb.sing() } else { app.sfx("error"); app.toast(lb.message || "Se están cargando las pistas") } }
    function input(a) { if (a === "start") { sing(); return true } return false }
    readonly property var colors: ({ solo: "#ff3d7f", duo: "#b43dff", versus: "#ff6a3d", relay: "#3dd6ff" })
    Binding { target: ui; property: "tint"; value: p.colors[app.modeName] }

    Row {
        id: head
        anchors { left: parent.left; right: parent.right; top: parent.top; leftMargin: Theme.px(64); rightMargin: Theme.px(64) }
        height: Theme.px(150); spacing: Theme.px(30)
        Cover { width: Theme.px(250); height: Theme.px(141); source: p.song.cover || ""; label: p.song.title || ""; seed: p.song.sid || 0 }
        Column { anchors.verticalCenter: parent.verticalCenter; width: Theme.px(1000)
            T { text: p.song.artist || ""; title: true; size: 28; color: Theme.gold; width: parent.width }
            T { text: p.song.title || ""; title: true; size: 62; width: parent.width } }
    }
    Row {
        id: modes
        anchors { left: parent.left; top: head.bottom; leftMargin: Theme.px(64); topMargin: Theme.px(26) }
        spacing: Theme.px(16)
        Repeater {
            model: app.modes
            Focusable {
                id: md
                required property var modelData
                readonly property bool on: app.modeName === modelData.id
                width: Theme.px(436); height: Theme.px(118)
                onActivated: { app.sfx("toggle"); p.lb.setMode(modelData.id) }
                Rectangle { anchors.fill: parent; radius: Theme.px(22); color: md.on ? p.colors[md.modelData.id] : Theme.raised; opacity: md.on || md.focused ? 1 : 0.75; border.width: md.focused ? Theme.px(5) : 0; border.color: "white"; Behavior on color { ColorAnimation { duration: Theme.fast } } }
                Column { anchors { left: parent.left; leftMargin: Theme.px(26); right: parent.right; rightMargin: Theme.px(16); verticalCenter: parent.verticalCenter }
                    T { text: md.modelData.label; title: true; size: 34; width: parent.width }
                    T { text: md.modelData.desc; size: 20; width: parent.width; color: md.on ? "white" : Theme.soft } }
                TapHandler { onTapped: { Nav.focus(md, true); md.activate() } }
            }
        }
    }

    Row {
        id: slots
        anchors { left: modes.left; top: modes.bottom; topMargin: Theme.px(26) }
        spacing: Theme.px(16)
        readonly property int n: p.lb.slotList.length
        readonly property real w: n > 3 ? 327 : 436
        Repeater {
            id: rep
            model: p.lb.slotList.length
            Rectangle {
                id: sl
                required property int index
                readonly property var s: p.lb.slotList[index] || ({ name: "", avatar: "", color: "#fff", sources: [], kind: "none", part: "" })
                property real level: 0
                property string note: ""
                width: Theme.px(slots.w); height: Theme.px(430); radius: Theme.px(26); color: Theme.panel
                Rectangle { width: parent.width - Theme.px(52); x: Theme.px(26); height: Theme.px(6); radius: 3; color: sl.s.color }
                Column {
                    anchors { fill: parent; margins: Theme.px(20); topMargin: Theme.px(26) }
                    spacing: Theme.px(12)
                    Focusable {
                        id: who
                        width: parent.width; height: Theme.px(138)
                        onActivated: { const k = sl.index; ui.dialog("PickPlayer", { heading: "¿Quién canta?", reply: r => { if (r !== undefined) p.lb.setPlayer(k, r) } }) }
                        Rectangle { anchors.fill: parent; radius: Theme.px(18); color: who.focused ? Theme.text : "transparent" }
                        Row { anchors.centerIn: parent; spacing: Theme.px(16)
                            T { text: sl.s.avatar; size: 70; anchors.verticalCenter: parent.verticalCenter; color: who.focused ? Theme.ink : Theme.text }
                            T { text: sl.s.name; title: true; size: 36; color: who.focused ? Theme.ink : sl.s.color; width: Math.min(implicitWidth, who.width - Theme.px(130)); anchors.verticalCenter: parent.verticalCenter } }
                        TapHandler { onTapped: { Nav.focus(who, true); who.activate() } }
                    }
                    Spin { width: parent.width; size: 21; visible: !p.lb.nomic; options: sl.s.sources; value: sl.s.source; onPicked: v => p.lb.setSlot(sl.index, "source", v) }
                    Spin { width: parent.width; size: 21; visible: sl.s.kind !== "none"; value: sl.s.difficulty; options: [{ v: "facil", t: "Fácil" }, { v: "normal", t: "Normal" }, { v: "dificil", t: "Difícil" }, { v: "experto", t: "Experto" }]; onPicked: v => p.lb.setSlot(sl.index, "difficulty", v) }
                    Rectangle { visible: sl.s.kind !== "none"; width: parent.width; height: Theme.px(14); radius: 7; color: Theme.raised; Rectangle { height: parent.height; radius: 7; color: sl.s.color; width: Math.max(height, parent.width * sl.level) } }
                    Item { width: parent.width; height: Theme.px(30)
                        T { text: sl.s.kind === "none" ? "Canta con su voz" : sl.note ? "Se escucha: " + sl.note : "Cantá para probarlo"; size: 20; color: Theme.soft; width: parent.width * (sl.s.part ? 0.55 : 1) }
                        T { anchors.right: parent.right; text: sl.s.part; size: 20; color: Theme.gold } }
                }
                Btn { visible: !!sl.s.canRemove; anchors { right: parent.right; top: parent.top; margins: Theme.px(8) } icon: 0xE711; size: 17; onActivated: p.lb.removeSlot(sl.index) }
            }
        }
        Connections { target: p.lb; function onLevels(l) { for (let i = 0; i < rep.count && i < l.length; i++) { const it = rep.itemAt(i); if (it) { it.level = l[i].level; if (l[i].note) it.note = l[i].note } } } }
    }
    // ---- cómo suena
    Rectangle {
        id: opts
        anchors { right: parent.right; rightMargin: Theme.px(64); top: slots.top }
        width: Theme.px(Math.min(888, 1792 - slots.n * (slots.w + 16))); height: Theme.px(430); radius: Theme.px(26); color: Theme.panel
        Flickable {
            anchors { fill: parent; margins: Theme.px(18) }
            contentHeight: oc.implicitHeight; clip: true
            Column {
                id: oc
                width: parent.width; spacing: Theme.px(10)
                component Opt: Item { property string label; property Item ctl: null; default property alias c: hold.data; width: oc.width; height: Theme.px(54)
                    T { text: parent.label; size: 22; color: Theme.soft; anchors.verticalCenter: parent.verticalCenter; width: Theme.px(128) }
                    Item { id: hold; anchors { left: parent.left; leftMargin: Theme.px(132); right: parent.right } height: parent.height } }
                Opt { label: "Tono"; Spin { width: parent.width; height: parent.height; size: 22; value: p.o.key; options: { const a = []; for (let k = -6; k <= 6; k++) a.push({ v: k, t: k === 0 ? "Original" : (k > 0 ? "+" + k + " más agudo" : k + " más grave") }); return a } onPicked: v => p.lb.setOption("key", v) } }
                Opt { label: "Velocidad"; Spin { width: parent.width; height: parent.height; size: 22; value: p.o.tempo; options: { const a = []; for (let t = 70; t <= 130; t += 5) a.push({ v: t / 100, t: t === 100 ? "Normal" : t + " %" }); return a } onPicked: v => p.lb.setOption("tempo", v) } }
                Opt { label: "Mezcla"; Spin { width: parent.width; height: parent.height; size: 22; value: p.o.preset; options: app.presets.filter(x => x.v !== "con_coros" || p.lb.hasBacking); onPicked: v => p.lb.setOption("preset", v) } }
                Opt { label: "Voz guía"; Slide { width: parent.width; height: parent.height; value: p.o.guide || 0; onChanged: v => p.lb.setOption("guide", v) } }
                Opt { label: "Empezar"; Spin { width: parent.width; height: parent.height; size: 22; value: p.o.start; options: p.lb.startChoices; onPicked: v => p.lb.setOption("start", v) } }
                Opt { label: "Afinador"; visible: !p.lb.nomic; height: visible ? Theme.px(54) : 0; Spin { width: parent.width; height: parent.height; size: 22; value: app.prefsMap.autotune; options: [{ v: "off", t: "Apagado" }, { v: "soft", t: "Suave" }, { v: "hard", t: "Robot" }]; onPicked: v => app.setPref("autotune", v) } }
                Opt { label: "Partes"; visible: app.modeName === "duo"; height: visible ? Theme.px(54) : 0; Spin { width: parent.width; height: parent.height; size: 22; value: p.o.split; options: [{ v: "auto", t: p.lb.hasDuet ? "Las guardadas" : "Por estrofas" }, { v: "stanza", t: "Estrofas" }, { v: "register", t: "Grave / aguda" }, { v: "line", t: "Línea por línea" }]; onPicked: v => p.lb.setOption("split", v) } }
                Opt { label: "Turnos"; visible: app.modeName === "relay"; height: visible ? Theme.px(54) : 0; Spin { width: parent.width; height: parent.height; size: 22; value: p.o.relay; options: [{ v: "stanza", t: "Cada estrofa" }, { v: "pair", t: "Cada 2 líneas" }, { v: "line", t: "Cada línea" }]; onPicked: v => p.lb.setOption("relay", v) } }
                Opt { label: "Micrófono"; Toggle { height: parent.height; on: !p.lb.nomic; onToggled: v => p.lb.setNomic(!v) } }
                Opt { label: "Video"; Toggle { height: parent.height; on: !!p.o.video; onToggled: v => p.lb.setOption("video", v) } }
            }
        }
    }

    Column {
        anchors { left: modes.left; right: goBtn.left; rightMargin: Theme.px(30); verticalCenter: goBtn.verticalCenter }
        spacing: Theme.px(12)
        Btn { visible: slots.n < (app.modes.find(m => m.id === app.modeName) || { max: 1 }).max; icon: 0xE710; text: "Sumar jugador"; size: 24; onActivated: p.lb.addSlot() }
        Repeater { model: p.lb.warnings; T { required property string modelData; text: modelData; size: 23; color: Theme.gold; width: parent.width; wrapMode: Text.Wrap } }
        Hints { items: p.hints; visible: p.lb.warnings.length < 2 }
    }
    Focusable {
        id: goBtn
        preferred: true
        anchors { right: parent.right; rightMargin: Theme.px(64); bottom: parent.bottom; bottomMargin: Theme.px(40) }
        width: Theme.px(470); height: Theme.px(116)
        onActivated: p.sing()
        Rectangle { id: gb; anchors.fill: parent; radius: height / 2; color: p.lb.isReady ? Theme.accent : "#553d2f4d"; border.width: goBtn.focused ? Theme.px(6) : 0; border.color: "white"; clip: true
            Rectangle { visible: !p.lb.isReady; height: parent.height; radius: parent.radius; width: parent.width * p.lb.progress; color: Qt.alpha(Theme.accent, 0.6) } }
        Column { anchors.centerIn: parent
            T { anchors.horizontalCenter: parent.horizontalCenter; text: p.lb.isReady ? "¡A cantar!" : "Cargando"; title: true; size: 46 }
            T { anchors.horizontalCenter: parent.horizontalCenter; visible: !p.lb.isReady; text: p.lb.message; size: 20 } }
        TapHandler { onTapped: goBtn.activate() }
        SequentialAnimation on scale { running: p.lb.isReady && !Theme.calm; loops: Animation.Infinite; NumberAnimation { to: 1.03; duration: 600; easing.type: Easing.InOutSine } NumberAnimation { to: 1; duration: 600; easing.type: Easing.InOutSine } }
    }
}
