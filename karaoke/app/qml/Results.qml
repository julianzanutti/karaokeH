import QtQuick
import QtQuick.Particles

Page {
    id: p
    readonly property var res: params.results || []
    readonly property string mode: params.mode || "solo"
    readonly property int best: { let b = 0; for (let i = 1; i < res.length; i++) if (res[i].score > res[b].score) b = i; return b }
    readonly property bool tie: res.length > 1 && res.filter(r => r.score === res[best].score).length > 1
    readonly property bool won: mode === "versus" && res.length > 1 && !tie
    readonly property int team: res.reduce((n, r) => n + r.score, 0)
    readonly property bool queued: app.roomMap.queue.length > 0
    property real grow: 0
    property int secs: 15
    function opened() {
        Nav.focus(first, true)
        growA.start()
        if (!params.counted) app.toast("No se guardó el puntaje: el tema terminó antes de tiempo")
    }
    function again() { app.send({ type: "play_now", song_id: params.song.id, players: params.setup.slots.map(s => s.player_id).filter(x => x), mode: mode, setup: params.setup }) }
    function input(a) { if (a === "back") { ui.go("Songs"); return true } return false }
    SequentialAnimation { id: growA; PauseAnimation { duration: 450 }
        NumberAnimation { target: p; property: "grow"; from: 0; to: 1; duration: 1900; easing.type: Easing.OutCubic }
        ScriptAction { script: { app.sfx(p.params.record ? "record" : "fanfare"); if (p.params.record || p.won || p.res.some(r => r.score >= 7000)) conf.burst(Theme.lite ? 30 : 160) } } }
    property int shownTick: Math.floor(grow * 34)
    onShownTickChanged: if (grow < 1) app.sfx("tick")
    Timer { interval: 1000; repeat: true; running: p.queued && !growA.running && !ui.onStage && !app.takeObj.isPlaying; onTriggered: if (--p.secs <= 0) { stop(); app.nextInQueue() } }

    Column {
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: Theme.px(6) }
        spacing: Theme.px(4)
        T { anchors.horizontalCenter: parent.horizontalCenter; width: Math.min(implicitWidth, p.width - Theme.px(160)); text: (p.params.song.track || p.params.song.title) + " · " + p.params.song.artist; size: 28; color: Theme.soft }
        T { anchors.horizontalCenter: parent.horizontalCenter; title: true; size: 88; color: p.won ? p.res[p.best].color : Theme.text
            text: p.won ? "¡Gana " + p.res[p.best].name + "!" : p.mode === "versus" && p.tie ? "¡Empate!" : p.mode === "duo" ? app.verdict(p.team / 2) : p.res.length ? p.res[p.best].verdict : "" }
        T { visible: p.mode === "duo"; anchors.horizontalCenter: parent.horizontalCenter; text: "Juntos: " + Math.round(p.team * p.grow).toLocaleString(Qt.locale("es_AR"), "f", 0); title: true; size: 40; color: Theme.gold }
    }
    Row {
        anchors.centerIn: parent
        anchors.verticalCenterOffset: Theme.px(p.mode === "duo" ? 18 : -14)
        spacing: Theme.px(26)
        Repeater {
            model: p.res
            Rectangle {
                id: c
                required property var modelData
                required property int index
                readonly property bool king: (p.won || p.res.length === 1 && p.params.record) && p.best === index
                width: Theme.px(p.res.length > 3 ? 420 : 500); height: Theme.px(540); radius: Theme.px(32); color: Theme.panel
                border.width: king ? Theme.px(6) : 0; border.color: Theme.gold
                Rectangle { visible: !!p.params.record && p.best === c.index; opacity: p.grow >= 1 ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 300 } } anchors { horizontalCenter: parent.horizontalCenter; verticalCenter: parent.top } width: rc.implicitWidth + Theme.px(44); height: Theme.px(56); radius: height / 2; color: Theme.gold; rotation: -3; T { id: rc; anchors.centerIn: parent; text: "¡Nuevo récord!"; title: true; size: 30; color: Theme.ink } }
                Column {
                    anchors { fill: parent; margins: Theme.px(30); topMargin: Theme.px(38) }
                    spacing: Theme.px(6)
                    T { width: parent.width; horizontalAlignment: Text.AlignHCenter; text: c.modelData.avatar + " " + c.modelData.name; title: true; size: 38; color: c.modelData.color }
                    T { anchors.horizontalCenter: parent.horizontalCenter; text: Math.round(c.modelData.score * p.grow).toLocaleString(Qt.locale("es_AR"), "f", 0); title: true; size: 104 }
                    Row { anchors.horizontalCenter: parent.horizontalCenter; spacing: Theme.px(8)
                        Repeater { model: 5; Item { id: s; required property int index; readonly property real fill: Math.max(0, Math.min(1, c.modelData.stars * p.grow - index)); width: Theme.px(58); height: width
                            Icon { anchors.fill: parent; code: 0xE735; size: 52; color: Theme.line } Item { width: parent.width * (s.fill >= 1 ? 1 : s.fill >= 0.5 ? 0.5 : 0); height: parent.height; clip: true; Icon { width: s.width; height: s.height; code: 0xE735; size: 52; color: Theme.gold } } } } }
                    T { anchors.horizontalCenter: parent.horizontalCenter; text: p.res.length > 1 ? c.modelData.verdict : " "; size: 26; color: Theme.soft }
                    Item { width: 1; height: Theme.px(4) }
                    Grid { columns: 2; width: parent.width; rowSpacing: Theme.px(12)
                        Repeater { model: [["Afinación", c.modelData.accuracy + " %"], ["Mejor combo", "x" + c.modelData.combo], ["Líneas perfectas", c.modelData.perfect + " de " + c.modelData.lines], ["Notas doradas", c.modelData.golden + " de " + c.modelData.goldenTotal]]
                            Column { required property var modelData; width: (c.width - Theme.px(60)) / 2; T { text: modelData[1]; title: true; size: 34 } T { text: modelData[0]; size: 21; color: Theme.soft } } } }
                }
            }
        }
    }
    Toma { sid: p.params.song.id; anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: Theme.px(126) } }
    function closed() { app.takeObj.stop_play() }
    Row {
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: Theme.px(34) }
        spacing: Theme.px(18)
        Btn { id: first; size: 30; primary: true; preferred: true; text: p.queued ? "Siguiente (" + p.secs + ")" : "Elegir otro tema"; onActivated: p.queued ? app.nextInQueue() : ui.go("Songs") }
        Btn { size: 30; text: "Otra vez"; icon: 0xE72C; onActivated: p.again() }
        Btn { size: 30; visible: p.queued; text: "Elegir otro tema"; onActivated: ui.go("Songs") }
    }
    ParticleSystem { id: ps }
    ItemParticle { system: ps; delegate: Rectangle { width: Theme.px(16); height: Theme.px(9); color: ["#ff3d7f", "#3dd6ff", "#ffd23d", "#5dff9b", "#b43dff"][Math.floor(Math.random() * 5)]; rotation: Math.random() * 360; RotationAnimation on rotation { from: 0; to: 360; duration: 900 + Math.random() * 900; loops: Animation.Infinite } } }
    Emitter { id: conf; system: ps; enabled: false; width: p.width; height: Theme.px(40); y: -Theme.px(140); lifeSpan: 5200; lifeSpanVariation: 1200; velocity: AngleDirection { angle: 90; angleVariation: 35; magnitude: Theme.px(230); magnitudeVariation: Theme.px(140) } acceleration: PointDirection { y: Theme.px(40) } }
}
